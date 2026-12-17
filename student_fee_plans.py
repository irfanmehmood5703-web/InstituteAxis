"""Student-specific fee plans with server-side money validation and dated snapshots."""
import hmac, re
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import String,cast,and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from operations import money
from challan_carryover import prior_challan_totals
from school_clock import school_today
from special_fees import (MAX_INTEGER_PAISA, OPENING_DUES_ONLY, SPECIAL_ONLY,
                          is_special_only, merge_monthly, normal_bill_filter)

PARTICULARS = ('Admission Fee','Tuition Fee','Annual Charges','Tie and Badge Amount','File Charges','Books Payment','Badge Amount','Registration Fee')

def fee_percentage(raw):
    try: pct=Decimal(raw)
    except InvalidOperation: raise ValueError('Enter a valid percentage.')
    if not pct.is_finite() or pct<0 or pct>Decimal('999999999'):raise ValueError('Enter a non-negative percentage up to 999,999,999.')
    return pct


def increment_lines(lines,pct,same_period):
    result=[]
    for source in lines:
        line=dict(source)
        base_actual=line.get('base_actual',line['actual']) if same_period else line['actual']
        bounds=line.get('fee_rules',{})
        if (bounds.get('minimum') is not None and base_actual<bounds['minimum']) or (bounds.get('maximum') is not None and base_actual>bounds['maximum']):raise ValueError('Actual fee is outside the saved minimum/maximum: '+line['particular'])
        if line['discount']>base_actual:raise ValueError('Discount cannot exceed the fee before increment: '+line['particular'])
        base_net=base_actual-line['discount']
        increment=int((Decimal(base_net)*pct/100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
        if base_actual+increment>99999999900:raise ValueError('Fee after increment exceeds the supported amount.')
        line.update(base_actual=base_actual,base_net=base_net,increment=increment,actual=base_actual+increment,net=base_net+increment)
        result.append(line)
    return result

def configure_student_fee_plans(app, db, Student):
    bp = Blueprint('student_plans', __name__, url_prefix='/workspace/student-fee-plans')
    models=app.extensions['ops_models']; Workflow=models['workflow']; Bill=models['bill']; Audit=models['audit']
    details=app.extensions['operation_helpers']['details']; rm=app.extensions['record_models']

    class StudentFeePlan(db.Model):
        id=db.Column(db.Integer,primary_key=True)
        student_id=db.Column(db.Integer,db.ForeignKey('student.id'),nullable=False,index=True)
        effective=db.Column(db.String(7),nullable=False)
        data=db.Column(db.JSON,nullable=False)
        version=db.Column(db.Integer,nullable=False,default=1)
        __table_args__=(db.UniqueConstraint('student_id','effective'),)
        __mapper_args__={'version_id_col':version}
    class FeeArrearsClaim(db.Model):
        id=db.Column(db.Integer,primary_key=True)
        student_id=db.Column(db.Integer,db.ForeignKey('student.id'),nullable=False)
        particular=db.Column(db.String(200),nullable=False)
        bill_id=db.Column(db.Integer,db.ForeignKey('bill.id'),nullable=False)
        bill=db.relationship(Bill,backref=db.backref('assigned_arrears_claims',cascade='all, delete-orphan'))
        __table_args__=(db.UniqueConstraint('student_id','particular'),)
    app.extensions['student_fee_plan_model']=StudentFeePlan
    app.extensions['fee_arrears_claim_model']=FeeArrearsClaim

    def current(sid, at=None):
        q=StudentFeePlan.query.filter_by(student_id=sid)
        if at: q=q.filter(StudentFeePlan.effective<=at)
        return q.order_by(StudentFeePlan.effective.desc()).first()
    def month(v):
        if not re.fullmatch(r'\d{4}-\d{2}',v or ''): raise ValueError('Enter a valid month.')
        try: date.fromisoformat(v+'-01')
        except ValueError: raise ValueError('Enter a valid month.')
        return v
    def templates(s):
        d=details(s); result={}
        for w in Workflow.query.filter_by(kind='fee-plans',status='Active').order_by(Workflow.id).all():
            data=w.data
            if data.get('campus') and data['campus']!=d.get('campus'): continue
            if data.get('class_name') and data['class_name']!=s.class_name: continue
            result.setdefault(data['name'],[]).append(w)
        helper=app.extensions.get('fee_setup_helpers')
        if helper:
            for row in helper['for_student'](s,d):result.setdefault(row.name,[])
        return result
    def rows_for(s,name):
        helper=app.extensions.get('fee_setup_helpers');configured=helper['scoped_schedule'](s,name) if helper else None
        if configured:return helper['assigned_rows'](configured)
        group=templates(s).get(name)
        if not group: raise ValueError('Choose a configured fee schedule for this campus and class.')
        amounts={}
        for w in group:
            key=w.data['particular'].strip()
            if key in amounts: raise ValueError('This schedule has duplicate fee particulars. Correct the fee schedule first.')
            amounts[key]=money(w.data['amount'])
        keys=list(PARTICULARS)+[k for k in amounts if k not in PARTICULARS]
        return [dict(particular=k,actual=amounts.get(k,0),discount=0,arrears=0) for k in keys]
    def totals(lines): return {k:sum(x[k] for x in lines) for k in ('actual','discount','arrears','net')}
    def render(template,**kw): return render_template(template,**kw)
    def queue_generated_sms(challans):
        if request.form.get('sms_action') != 'send' or not challans:
            return []
        db.session.flush()
        queue = app.extensions['challan_generated_sms']
        return [queue(student, bill) for student, bill in challans]

    def commit():
        try: db.session.commit()
        except (IntegrityError,StaleDataError):
            db.session.rollback();raise ValueError('This plan changed while you were editing. Reload before saving again.')
    @bp.before_request
    def csrf():
        if request.method=='POST':
            token=request.form.get('_csrf',''); expected=session.get('record_csrf','')
            if not token or not expected or not hmac.compare_digest(token,expected): abort(400)
            app.extensions['admission_capacity']['lock']()
    @bp.errorhandler(ValueError)
    def error(exc):
        db.session.rollback();return render('operation_error.html',title='Check fee plan',error=str(exc)),422

    @bp.get('')
    def index():
        mode=request.args.get('mode','create')
        if mode not in ('create','update'):raise ValueError('Choose Create or Update fee plans.')
        try:page=max(1,int(request.args.get('page','1')));size=int(request.args.get('size','25'))
        except ValueError:raise ValueError('Choose valid fee-plan pagination.')
        if size not in (25,50,100):raise ValueError('Choose 25, 50 or 100 rows.')
        q=request.args.get('q','').strip()[:160].lower()
        Details=rm['student']
        filters=app.extensions['record_helpers']['filter_students'](include_search=False).with_entities(Student.id)
        latest=db.session.query(StudentFeePlan.student_id,db.func.max(StudentFeePlan.effective).label('effective')).group_by(StudentFeePlan.student_id).subquery()
        scoped=Student.query.outerjoin(latest,latest.c.student_id==Student.id).filter(Student.status=='Active', Student.id.in_(filters))
        count=scoped.count();with_plan=scoped.filter(latest.c.student_id!=None).count()
        matching=scoped.filter(latest.c.student_id!=None if mode=='update' else latest.c.student_id==None)
        if q:
            text=db.func.lower(db.func.coalesce(Student.name,'')+' '+db.func.coalesce(Student.father,'')+' '+Student.admission_no+' '+cast(Student.id,String)+' '+db.func.coalesce(Student.phone,''))
            matching=matching.filter(text.contains(q,autoescape=True))
        total=matching.count();pages=max(1,(total+size-1)//size);page=min(page,pages)
        students=matching.order_by(Student.id).offset((page-1)*size).limit(size).all()
        raw=app.extensions['record_helpers']['raw_many']('student',students)
        plans={plan.student_id:plan for plan in StudentFeePlan.query.join(latest,and_(StudentFeePlan.student_id==latest.c.student_id,StudentFeePlan.effective==latest.c.effective)).filter(StudentFeePlan.student_id.in_([s.id for s in students])).all()} if students else {}
        rows=[(s,raw[s.id],plans.get(s.id)) for s in students]
        cohort_options=db.session.query(
            Details.data['campus'].as_string(), Student.class_name
        ).select_from(Student).outerjoin(Details, Student.id==Details.student_id).filter(Student.status=='Active').distinct().all()
        campuses=sorted({campus for campus, _ in cohort_options if campus},key=str.casefold)
        classes=sorted({class_name for _, class_name in cohort_options if class_name},key=str.casefold)
        return render('student_fee_plan_list.html',title='Manage Fee Plans',rows=rows,mode=mode,with_plan=with_plan,without_plan=count-with_plan,campuses=campuses,classes=classes,filter_choices=app.extensions['record_helpers']['choices'](),page=page,pages=pages,total=total,size=size)

    @bp.route('/<int:sid>/edit',methods=['GET','POST'])
    def edit(sid):
        s=db.get_or_404(Student,sid); latest=current(sid); names=templates(s)
        name=request.values.get('schedule') or (latest.data.get('schedule') if latest else details(s).get('fee_plan')) or next(iter(names),'')
        refresh=request.values.get('refresh_schedule')=='1';helper=app.extensions['fee_setup_helpers'];configured=helper['scoped_schedule'](s,name)
        fresh=not latest or name!=latest.data.get('schedule') or refresh
        if request.method=='POST':
            if fresh and configured and request.form.get('schedule_revision')!=f'{configured.id}:{configured.version}':raise ValueError('The schedule changed. Reload before assigning its amounts.')
            if s.status!='Active': raise ValueError('Fee plans can only be assigned to active students.')
            origin=f'{latest.id}:{latest.version}' if latest else 'new'
            if request.form.get('origin')!=origin: raise ValueError('The student plan changed. Reload before saving.')
            effective=month(request.form.get('effective'))
            if latest and effective<latest.effective: raise ValueError('Choose the latest effective month or a later month. Historical plans are read-only.')
            pct=fee_percentage(request.form.get('percentage','0'))
            year=request.form.get('year','').strip()
            if year and (not year.isdigit() or not 1900<=int(year)<=9999): raise ValueError('Enter a valid fee plan year.')
            target=StudentFeePlan.query.filter_by(student_id=sid,effective=effective).first()
            # Reuse a saved snapshot only if its schedule is unchanged; a changed schedule loads configured amounts.
            lines=[dict(x) for x in latest.data['lines']] if latest and name==latest.data['schedule'] and not refresh else rows_for(s,name)
            for i,line in enumerate(lines):
                if f'discount_{i}' not in request.form or f'arrears_{i}' not in request.form: raise ValueError('The fee rows are incomplete. Reload the form.')
                # Override only this student's snapshot, never the shared schedule.
                # Same-month updates use the unincremented base to avoid compounding.
                # Older saved/mobile forms omit actual fee. Preserve the authoritative
                # snapshot (including the carry-forward amount for a later month).
                if f'actual_{i}' in request.form:
                    line['actual']=money(request.form.get(f'actual_{i}'))
                    line['base_actual']=line['actual']
                line['discount']=money(request.form.get(f'discount_{i}'))
                line['arrears']=money(request.form.get(f'arrears_{i}'))
            # Exclusions apply to this student's snapshot, never to the shared schedule.
            excluded=request.form.getlist('exclude_fee_head')
            valid_keys={str(i) for i in range(len(lines))}
            if any(key not in valid_keys for key in excluded):raise ValueError('Invalid fee head selection. Reload the plan.')
            lines=[line for i,line in enumerate(lines) if str(i) not in excluded]
            # Student-only fee heads are kept on this student's plan snapshot.
            # Never mutate the class schedule or other students' plans.
            custom_count=request.form.get('custom_count','0')
            if not custom_count.isdigit() or int(custom_count)>20:raise ValueError('Too many additional fee heads.')
            existing={x['particular'].casefold() for x in lines}
            for i in range(int(custom_count)):
                label=request.form.get(f'custom_name_{i}','').strip()
                if not label:continue
                if len(label)>120 or not any(ch.isalnum() for ch in label) or any(ord(ch)<32 or ord(ch)==127 for ch in label):raise ValueError('Enter a valid additional fee head name.')
                if label.casefold() in existing:raise ValueError('Fee head already exists on this plan: '+label)
                timing=request.form.get(f'custom_timing_{i}','first')
                if timing not in ('first','monthly'):raise ValueError('Choose One Time or Monthly for the additional head.')
                amount=money(request.form.get(f'custom_amount_{i}','0'))
                discount=money(request.form.get(f'custom_discount_{i}','0'))
                arrears=money(request.form.get(f'custom_arrears_{i}','0'))
                if amount<=0 or discount>amount:raise ValueError('Enter a positive amount and a valid discount for '+label)
                lines.append(dict(particular=label,actual=amount,discount=discount,arrears=arrears,student_custom=True,fee_rules=dict(timing=timing)))
                existing.add(label.casefold())
            # Same-period saves recalculate the original base; later months carry forward.
            same_period=latest and effective==latest.effective and name==latest.data['schedule'] and not refresh
            lines=increment_lines(lines,pct,same_period)
            reason=request.form.get('reason','').strip(); notes=request.form.get('notes','').strip()
            if len(reason)>200 or len(notes)>5000: raise ValueError('Discount reason or notes are too long.')
            prior=latest.data if latest else {}
            old_type=str(prior.get('discount_type_id',''))
            selected_type=request.form.get('discount_type',old_type)
            discount_type={}
            if selected_type:
                if not selected_type.isdigit():raise ValueError('Choose a configured discount type.')
                category=next((r for r in helper['discount_choices']() if str(r.id)==selected_type),None)
                if not category or (not category.data.get('active',True) and selected_type!=old_type):raise ValueError('Choose an active discount type.')
                discount_type=dict(discount_type_id=category.id,discount_type_name=prior.get('discount_type_name',category.name) if selected_type==old_type else category.name)
            metadata=helper['snapshot'](configured) if fresh and configured else ({key:latest.data[key] for key in ('schedule_id','schedule_version','due_day') if key in latest.data} if latest else {})
            data=dict(schedule=name,lines=lines,percentage=str(pct),year=year,reason=reason,notes=notes,**metadata,**discount_type)
            old=dict(target.data) if target else None
            if target: target.data=data
            else: target=StudentFeePlan(student_id=sid,effective=effective,data=data);db.session.add(target)
            db.session.add(Audit(action='Save student fee plan',data=dict(student_id=sid,effective=effective,before=old,after=data)))
            commit();flash('Student fee plan saved. Existing challans retain their saved amounts.','success')
            return redirect(url_for('student_plans.view',sid=sid,plan_id=target.id))
        if latest and name==latest.data['schedule'] and not refresh: lines=latest.data['lines']
        else: lines=rows_for(s,name) if name in names else []
        if refresh and latest and name==latest.data['schedule']:
            previous={x['particular']:x for x in latest.data['lines']}
            for line in lines:
                old=previous.get(line['particular'],{})
                line.update(discount=old.get('discount',0),arrears=old.get('arrears',0))
        return render('student_fee_plan_edit.html',discount_types=helper['discount_choices'](),refresh=refresh,schedule_revision=f'{configured.id}:{configured.version}' if configured else '',title='Update Fee Plan' if latest else 'Create Fee Plan',s=s,d=details(s),plan=latest,lines=lines,names=names,name=name,origin=f'{latest.id}:{latest.version}' if latest else 'new',today=date.today().isoformat(),total=totals([dict(x,net=x['actual']-x['discount']) for x in lines]))

    @bp.get('/<int:sid>')
    def view(sid):
        s=db.get_or_404(Student,sid); p=current(sid)
        if request.args.get('plan_id'):
            try: pid=int(request.args['plan_id'])
            except ValueError: abort(404)
            p=db.get_or_404(StudentFeePlan,pid)
            if p.student_id!=sid: abort(404)
        if not p: return redirect(url_for('student_plans.edit',sid=sid))
        photo=rm['file'].query.filter_by(owner_kind='student',owner_id=sid,photo=True).first()
        return render('student_fee_plan_view.html',title='Student Fee Plan',s=s,d=details(s),plan=p,photo=photo,total=totals(p.data['lines']),history=StudentFeePlan.query.filter_by(student_id=sid).order_by(StudentFeePlan.effective.desc()).all())

    def generate_opening_dues():
        at = month(request.form.get('month') if request.method == 'POST' else
                   request.args.get('month') or school_today().strftime('%Y-%m'))
        event = rm['event']
        imported = db.session.query(event.owner_id).filter(
            event.owner_kind == 'student', event.action == 'Imported')
        students = app.extensions['record_helpers']['filter_students']().filter(
            Student.status == 'Active', Student.id.in_(imported))
        selected = []
        if request.method == 'POST':
            try:
                selected = list(dict.fromkeys(int(value) for value in request.form.getlist('student_ids')))
                due = date.fromisoformat(request.form.get('due', ''))
            except ValueError:
                raise ValueError('Select students and enter a valid due date.')
            if not selected:
                raise ValueError('Select students with imported opening dues.')
            students = students.filter(Student.id.in_(selected))
        students = students.order_by(Student.name).all()
        student_ids = [student.id for student in students]
        if request.method == 'POST' and set(student_ids) != set(selected):
            raise ValueError('Choose active students from the imported opening dues list.')

        details_by_student = app.extensions['record_helpers']['raw_many']('student', students)
        plans = {}
        for plan in StudentFeePlan.query.filter(
            StudentFeePlan.student_id.in_(student_ids),
            StudentFeePlan.data['notes'].as_string() == 'Imported student fee plan',
        ).order_by(StudentFeePlan.id):
            plans.setdefault(plan.student_id, plan)

        claimed = {(claim.student_id, claim.particular) for claim in FeeArrearsClaim.query.filter(
            FeeArrearsClaim.student_id.in_(student_ids))}
        billed_keys = set()
        occupied = set()
        for bill in Bill.query.filter(Bill.student_id.in_(student_ids)):
            billed_keys.update(line['arrears_key'] for line in bill.lines if line.get('arrears_key'))
            if bill.month == at:
                occupied.add(bill.student_id)

        labels = {head['key']: head['label'] for head in app.extensions['fee_setup_helpers']['heads']()}
        rows = []
        for student in students:
            plan = plans.get(student.id)
            if plan:
                balances = {line['particular']: line['arrears'] for line in plan.data['lines']}
            else:
                balances = (details_by_student.get(student.id) or {}).get('migration_pending_arrears') or {}

            lines = []
            for head, amount in balances.items():
                key = f'student:{student.id}:particular:{head}'
                if amount <= 0 or (student.id, head) in claimed or key in billed_keys:
                    continue
                label = labels.get(head, head)
                line = dict(particular=f'{head} — First Time Arrears',
                            display_name=f'{label} — First Time Arrears', amount=amount, arrears_key=key)
                if plan:
                    line['plan_id'] = plan.id
                lines.append((head, line))
            if not lines:
                continue
            if student.id in occupied:
                if request.method == 'POST':
                    raise ValueError('A selected student already has a challan in this month. Choose another month.')
                continue
            rows.append((student, lines, sum(line['amount'] for _, line in lines)))

        if request.method == 'POST':
            generated = []
            for student, lines, total in rows:
                if total > MAX_INTEGER_PAISA:
                    raise ValueError('Imported opening dues exceed the challan amount limit.')
                bill = Bill(student_id=student.id, month=at, due=due,
                            lines=[line for _, line in lines],
                            source=f'{OPENING_DUES_ONLY}student:{student.id}:month:{at}')
                db.session.add(bill)
                generated.append((student, bill))
                for head, _ in lines:
                    db.session.add(FeeArrearsClaim(student_id=student.id, particular=head, bill=bill))
            sms_results = queue_generated_sms(generated)
            if rows:
                db.session.add(Audit(action='Generate imported opening dues challans',
                                     data=dict(month=at, count=len(rows), amount=sum(total for _, _, total in rows))))
                commit()
            flash(f'{len(rows)} opening dues challans generated.', 'success' if rows else 'warning')
            app.extensions['flash_notice_sms']('challan', sms_results)
            return redirect(url_for('student_plans.generate', **request.args.to_dict(flat=False)))

        return render('student_opening_dues_generate.html', title='Imported Opening Dues Only',
                      rows=rows, selected_month=at,
                      filter_choices=app.extensions['record_helpers']['choices']())

    def billed_fee_heads(lines):
        return {line['particular'] for line in lines if line.get('amount', 0) > 0
                and not (line.get('arrears_key') or line.get('special_fee_charge_id')
                         or line.get('fine_charge_id'))}

    def saved_fee_due(helper, rule, at, first, billed):
        # A manual fee saved on the plan is a one-time charge in this flow.
        if rule['timing'] == 'manual':
            return not billed and helper['eligible'](rule, at, first, True)
        return helper['eligible'](rule, at, first, False)

    @bp.route('/generate',methods=['GET','POST'])
    def generate():
        if request.args.get('billing') == 'opening-dues':
            return generate_opening_dues()
        if request.method=='POST':
            at=month(request.form.get('month'))
            override=request.form.get('due','');due=None
            if override:
                try:due=date.fromisoformat(override)
                except ValueError:raise ValueError('Choose a valid due date.')
            try: ids=list(dict.fromkeys(int(x) for x in request.form.getlist('student_ids')))
            except ValueError: raise ValueError('Invalid student selection.')
            heads=set(request.form.getlist('particular'))
            include_arrears=request.form.get('include_arrears')=='on'
            mode=request.form.get('timing_mode','selected')
            if mode not in ('selected','auto','plan'):raise ValueError('Choose a valid billing mode.')
            from_plan = mode == 'plan'
            if not ids:
                raise ValueError('Select students to generate challans.')
            if from_plan and heads:
                raise ValueError('Reload the page to generate from the saved fee plans.')
            if not from_plan:
                all_heads = {x['particular'] for p in StudentFeePlan.query.all()
                             for x in p.data['lines'] if x['net'] or x['arrears']}
                if (mode=='selected' and not heads) or not heads<=all_heads:
                    raise ValueError('Select the fee particulars to charge for this run.')
            fine_helper=app.extensions.get('fine_queue_helpers');fine_review=fine_helper['load_generation'](request.form.get('fine_review_token','')) if fine_helper and request.form.get('include_pending_fines')=='1' else None
            generated=[];skipped=0;helper=app.extensions['fee_setup_helpers']
            specials=app.extensions['special_fee_helpers']
            pending_specials={}
            for charge in specials['pending'](ids,at):
                pending_specials.setdefault(charge.student_id,[]).append(charge)
            for sid in ids:
                s=db.get_or_404(Student,sid);p=current(sid,at)
                if s.status!='Active' or not p: raise ValueError('Each selected student must be active with a plan effective by the challan month.')
                source=f'assigned:student:{sid}:month:{at}'
                if Bill.query.filter_by(source=source).first(): continue
                # A special-only voucher is the same bill later topped up by
                # the ordinary plan. Never create a duplicate regular challan.
                existing=Bill.query.filter_by(student_id=sid,month=at).with_for_update().populate_existing().all()
                if existing and (len(existing)!=1 or not is_special_only(existing[0])):
                    raise ValueError('A challan already exists for a selected student in this month. Review it before generating another.')
                early=existing[0] if existing else None
                history = Bill.query.filter_by(student_id=sid).all()
                regular_bills = [bill for bill in history if not is_special_only(bill)]
                first = not regular_bills
                billed = {head for bill in regular_bills for head in billed_fee_heads(bill.lines)} if from_plan else set()
                used = {line.get('arrears_key') for bill in history for line in bill.lines}
                lines=[]; claim_heads=[]
                for x in p.data['lines']:
                    head = x['particular']
                    rule = helper['effective_rule'](head, x)
                    selected = head in heads
                    if from_plan:
                        due_now = saved_fee_due(helper, rule, at, first, head in billed)
                    else:
                        if not selected and (mode=='selected' or rule['timing'] in ('manual','fine')):continue
                        due_now = helper['eligible'](rule, at, first, selected) if x['net'] else False
                    if x['net'] and due_now:
                        lines.append(dict(particular=head, display_name=rule['label'], amount=x['net'],
                                          actual=x['actual'], plan_discount=x['discount'], plan_id=p.id, billing_rule=rule))
                    key=f"student:{sid}:particular:{x['particular']}"
                    # Ticked heads narrow arrears without changing automatic regular fees.
                    # An unticked automatic run retains the explicit all-auto arrears choice.
                    if include_arrears and (selected or not heads) and x['arrears'] and key not in used and not FeeArrearsClaim.query.filter_by(student_id=sid,particular=x['particular']).first():
                        lines.append(dict(particular=x['particular']+' — First Time Arrears',display_name=rule['label']+' — First Time Arrears',amount=x['arrears'],arrears_key=key,plan_id=p.id));claim_heads.append(x['particular'])
                pending_fines=fine_helper['for_generation'](s,at,fine_review) if fine_review else []
                queued_specials=pending_specials.get(sid,[])
                if not lines and not pending_fines and not queued_specials:
                    if 'timing_mode' not in request.form:raise ValueError('The selected particulars have no amount to charge for a student.')
                    skipped+=1;continue
                if due is None and not p.data.get('due_day'):raise ValueError('Enter a due-date override for student plans without a saved due day.')
                bill_due=due or helper['due'](at,p.data['due_day'])
                if early:
                    bill=early
                    merge_monthly(bill,lines,source,bill_due)
                else:
                    bill=Bill(student_id=sid,month=at,due=bill_due,lines=lines,source=source);db.session.add(bill)
                if queued_specials:
                    specials['attach'](bill,queued_specials)
                if pending_fines:
                    db.session.flush()
                    for charge in pending_fines:fine_helper['post'](charge,bill)
                for head in claim_heads: db.session.add(FeeArrearsClaim(student_id=sid,particular=head,bill=bill))
                generated.append((s,bill))
            count=len(generated)
            db.session.add(Audit(action='Generate assigned fee challans',data=dict(month=at,count=count,skipped=skipped,mode=mode,particulars=sorted(heads))))
            sms_results = queue_generated_sms(generated)
            commit();flash(f'{count} challans generated; {skipped} students had no due charges. Existing student/month combinations skipped.','success')
            app.extensions['flash_notice_sms']('challan', sms_results)
            filters=request.args.to_dict(flat=False)
            filters['month']=[at]
            return redirect(url_for('student_plans.generate',**filters))
        # Show only students who still need a challan for the selected month.
        school_date=school_today()
        selected_month=month(request.args.get('month') or school_date.strftime('%Y-%m'))
        already_billed={sid for (sid,) in db.session.query(Bill.student_id).filter(Bill.month==selected_month,normal_bill_filter(Bill)).distinct().all()}
        filtered=app.extensions['record_helpers']['filter_students']().filter(Student.status=='Active').order_by(Student.name).all()
        eligible_students=[s for s in filtered if s.id not in already_billed and current(s.id,selected_month)]
        helper=app.extensions['fee_setup_helpers']
        existing_students=set();used_arrears=set();billed_heads={}
        for sid,lines,source in db.session.query(Bill.student_id,Bill.lines,Bill.source).all():
            if not (source or '').startswith(SPECIAL_ONLY):
                existing_students.add(sid)
                billed_heads.setdefault(sid, set()).update(billed_fee_heads(lines))
            used_arrears.update(x['arrears_key'] for x in lines if x.get('arrears_key'))
        claimed={(sid,head) for sid,head in db.session.query(FeeArrearsClaim.student_id,FeeArrearsClaim.particular).all()}
        previews={}
        for s in eligible_students:
            p=current(s.id,selected_month)
            rows=[]
            for x in p.data['lines']:
                head=x['particular'];rule=helper['effective_rule'](head,x);first=s.id not in existing_students
                rows.append(dict(label=rule['label'], actual=x['actual'], discount=x['discount'], net=x['net'],
                                 due=saved_fee_due(helper, rule, selected_month, first, head in billed_heads.get(s.id, ())),
                                 arrears=x['arrears'] if (s.id,head) not in claimed and f"student:{s.id}:particular:{head}" not in used_arrears else 0))
            previews[s.id]=rows
        special_due=Counter()
        eligible_ids=[s.id for s in eligible_students]
        previous_dues = prior_challan_totals(Bill, dict.fromkeys(eligible_ids, selected_month))
        specials=app.extensions['special_fee_helpers']
        for charge in specials['pending'](eligible_ids,selected_month):
            special_due[charge.student_id]+=specials['amount'](charge.campaign)
        if eligible_ids:
            for bill in Bill.query.filter(Bill.student_id.in_(eligible_ids),Bill.month==selected_month).all():
                if is_special_only(bill):
                    special_due[bill.student_id]+=bill.remaining
        fine_helper=app.extensions.get('fine_queue_helpers');pending_fines=fine_helper['rows']() if fine_helper else []
        return render('student_fee_plan_generate.html',special_due=special_due,previous_dues=previous_dues,pending_fines=pending_fines,fine_review_token=fine_helper['token'](pending_fines) if fine_helper else '',title='Generate from Student Fee Plans',students=eligible_students,previews=previews,filter_choices=app.extensions['record_helpers']['choices'](),today=school_date.isoformat(),selected_month=selected_month)
    app.register_blueprint(bp)
