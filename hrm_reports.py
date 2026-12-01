"""Saved salary and lecture-pay reports. Reports never recalculate posted payroll."""
import csv,io,re,hmac
from datetime import date, timezone
from flask import Blueprint,abort,render_template,request,g,session,flash,redirect,url_for
from school_clock import school_today, SCHOOL_TIMEZONE


def configure_hrm_reports(app,db,Employee):
    bp=Blueprint('hrm_reports',__name__,url_prefix='/workspace/hrm-reports')
    models=app.extensions['ops_models'];Salary=models['salary']
    details=app.extensions['operation_helpers']['details']

    def month(value):
        if not re.fullmatch(r'\d{4}-\d{2}',value or ''): abort(422,description='Enter a valid month.')
        try: date.fromisoformat(value+'-01')
        except ValueError: abort(422,description='Enter a valid month.')
        return value
    def state(row):return 'Paid' if row.paid>=row.net else ('Partially Paid' if row.paid else 'Unpaid')
    def cash(value):return f'{value/100:.2f}'
    def csv_response(headers,rows,name):
        stream=io.StringIO();writer=csv.writer(stream);writer.writerow(headers)
        for row in rows:writer.writerow(["'"+str(x) if str(x).lstrip().startswith(('=','+','-','@')) else str(x) for x in row])
        response=app.response_class('\ufeff'+stream.getvalue(),mimetype='text/csv')
        response.headers['Content-Disposition']=f'attachment; filename="instituteaxis-{name}.csv"'
        return response
    def delivery_owner():
        return bool(session.get('owner_id') and not session.get('demo') and not getattr(g,'staff_principal',None))

    def delivery_policy():
        row=models['workflow'].query.filter_by(kind='lecture-delivery-policy',status='Active').order_by(models['workflow'].id.desc()).first()
        if not row:
            return dict(minutes=45,approval='manual',saved=False,saved_at='',revision=None)
        stamp=row.created
        if stamp:
            if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=timezone.utc)
            saved_at=stamp.astimezone(SCHOOL_TIMEZONE).strftime('%d %b %Y, %I:%M %p PKT')
        else:saved_at=''
        return dict(row.data,saved=True,saved_at=saved_at,revision=row.id)

    @bp.post('/lecture-delivery-policy')
    def save_delivery_policy():
        if not delivery_owner():abort(403)
        token=session.get('record_csrf','')
        if not token or not hmac.compare_digest(token,request.form.get('_csrf','')):abort(400)
        app.extensions['admission_capacity']['lock']()
        minutes=request.form.get('minutes',type=int)
        approval=request.form.get('approval','')
        if minutes is None or not 5<=minutes<=180 or approval not in ('manual','automatic'):abort(422,'Choose 5–180 minutes and a valid approval mode.')
        if approval=='automatic' and request.form.get('accept_risk')!='yes':abort(422,'Acknowledge that schedule and attendance do not prove teaching.')
        W=models['workflow']
        current=delivery_policy()
        if current['saved'] and current['minutes']==minutes and current['approval']==approval:
            flash('No changes needed. The existing lecture policy is already active.','info')
            return redirect(url_for('hrm_reports.lecture_delivery'))
        for row in W.query.filter_by(kind='lecture-delivery-policy',status='Active').all():row.status='Inactive'
        data=dict(minutes=minutes,approval=approval)
        db.session.add(W(kind='lecture-delivery-policy',status='Active',data=data))
        db.session.add(models['audit'](action='Update lecture delivery policy',data=dict(owner_id=session['owner_id'],**data)))
        db.session.commit()
        flash('Lecture delivery policy saved. Applies to new confirmations only.','success')
        return redirect(url_for('hrm_reports.lecture_delivery'))

    @bp.get('/lecture-delivery')
    def lecture_delivery():
        try:
            start=date.fromisoformat(request.args.get('from',school_today().replace(day=1).isoformat()));end=date.fromisoformat(request.args.get('to',school_today().isoformat()))
        except ValueError:abort(422,'Choose valid lecture dates.')
        if start>end or (end-start).days>366:abort(422,'Choose an ordered lecture range of up to 367 days.')
        state=request.args.get('status','')
        if state not in ('','Pending','Approved','Rejected'):abort(422,'Choose a lecture approval status.')
        employees={e.id:e for e in Employee.query.order_by(Employee.name).all()}
        eid=request.args.get('employee_id','');campus=request.args.get('campus','')
        if eid and (not eid.isdigit() or int(eid) not in employees):abort(422,'Choose an employee from this scope.')
        W=models['workflow'];rows=W.query.filter(W.kind=='lecture-register',W.status!='Voided',W.data['date'].as_string()>=start.isoformat(),W.data['date'].as_string()<=end.isoformat()).order_by(W.id.desc()).all()
        rows=[r for r in rows if int(r.data['employee_id']) in employees and (not eid or str(r.data['employee_id'])==eid) and (not campus or (r.data.get('campus') or details(employees[int(r.data['employee_id'])],'employee').get('campus',''))==campus) and (not state or r.status==state) and all(not request.args.get(k) or r.data.get(k,'')==request.args[k] for k in ('class_name','section','subject'))]
        captured={line['id']:salary.id for salary in Salary.query.all() for line in salary.detail.get('lecture_details',[])}
        totals={s:sum(int(r.data['lectures']) for r in rows if r.status==s) for s in ('Pending','Approved','Rejected')}
        if request.args.get('export')=='csv':
            return csv_response(['ID','Date','Employee','Campus','Class','Section','Subject','Lectures','Minutes','Status','Captured salary'],[[r.id,r.data['date'],employees[int(r.data['employee_id'])].name,details(employees[int(r.data['employee_id'])],'employee').get('campus',''),*[r.data.get(k,'') for k in ('class_name','section','subject','lectures','minutes')],r.status,captured.get(r.id,'')] for r in rows],'lecture-delivery')
        return render_template('lecture_delivery.html',title='Lecture Delivery',policy=delivery_policy(),policy_owner=delivery_owner(),rows=rows,employees=employees,details=details,start=start,end=end,campuses=sorted({details(e,'employee').get('campus','') for e in employees.values()}-{''}),totals=totals,captured=captured,employee_options=[(e.id,e.name) for e in employees.values()])

    @bp.get('/<view>')
    def report(view):
        if view not in ('salary-report','lecture-report'):abort(404)
        previous=date.fromordinal(date.today().replace(day=1).toordinal()-1).strftime('%Y-%m')
        start=month(request.args.get('from',previous));end=month(request.args.get('to',previous))
        if start>end or (int(end[:4])-int(start[:4]))*12+int(end[5:])-int(start[5:])>120:abort(422,description='Choose an ordered month range of at most ten years.')
        employees={e.id:e for e in Employee.query.order_by(Employee.name).all()}
        campus=request.args.get('campus','');employee_id=request.args.get('employee_id','');status=request.args.get('status','')
        if employee_id and (not employee_id.isdigit() or int(employee_id) not in employees):abort(422,description='Choose a valid employee.')
        if status not in ('','Paid','Unpaid','Partially Paid'):abort(422,description='Choose a valid payment status.')
        rows=Salary.query.filter(Salary.month>=start,Salary.month<=end).order_by(Salary.month.desc(),Salary.employee_id).all()
        rows=[r for r in rows if r.employee_id in employees and (not employee_id or str(r.employee_id)==employee_id) and (not campus or details(employees[r.employee_id],'employee').get('campus')==campus) and (not status or state(r)==status)]
        if view=='lecture-report':rows=[r for r in rows if r.detail.get('plan',{}).get('lecture_wise') or r.detail.get('lecture_pay')]
        groups={}
        for row in rows:
            g=groups.setdefault(row.employee_id,dict(employee=employees[row.employee_id],campus=details(employees[row.employee_id],'employee').get('campus',''),rows=[],net=0,paid=0,earnings=0,deductions=0))
            g['rows'].append(row)
            for key in ('net','paid','earnings','deductions'):g[key]+=getattr(row,key)
        groups=sorted(groups.values(),key=lambda g:(g['employee'].name,g['employee'].id))
        totals={key:sum(getattr(r,key) for r in rows) for key in ('net','paid','earnings','deductions')}
        def lecture_count(row):
            saved=row.detail.get('lecture_details')
            if saved is None:return None
            return sum(item['lectures'] for item in saved)
        # Uncaptured approved lectures are estimates only, not saved salary or payment obligations.
        pending_earnings=[]; preview_total=0; preview_count=0; missing_rates=0
        if view=='lecture-report':
            W=models['workflow']
            captured={str(line['id']) for salary in Salary.query.filter(Salary.month>=start,Salary.month<=end).all() for line in salary.detail.get('lecture_details',[])}
            saved_months={(s.employee_id,s.month) for s in Salary.query.filter(Salary.month>=start,Salary.month<=end).all()}
            grouped={}
            for entry in W.query.filter(W.kind=='lecture-register',W.status=='Approved',W.data['date'].as_string()>=start+'-01',W.data['date'].as_string()<=end+'-31').order_by(W.id).all():
                d=entry.data;eid=int(d['employee_id']);employee=employees.get(eid)
                if not employee or (employee_id and str(eid)!=employee_id) or str(entry.id) in captured:continue
                location=d.get('campus') or details(employee,'employee').get('campus','')
                if campus and location!=campus:continue
                period=d['date'][:7]
                row=grouped.setdefault((eid,period,location),dict(name=employee.name,month=period,campus=location,count=0,amount=0,missing=0,salary_exists=(eid,period) in saved_months))
                n=int(d['lectures']);row['count']+=n;preview_count+=n
                try:amount=app.extensions['operation_helpers']['lecture_amount'](entry,period)
                except ValueError:row['missing']+=n;missing_rates+=n
                else:row['amount']+=amount;preview_total+=amount
            pending_earnings=sorted(grouped.values(),key=lambda x:(x['month'],x['name'],x['campus']))
            if request.args.get('export')=='lecture-preview':
                return csv_response(['Month','Teacher','Campus','Approved uncaptured lectures','Estimated amount PKR','Lectures without rates','Salary already generated'],[[x['month'],x['name'],x['campus'],x['count'],cash(x['amount']),x['missing'],'Yes' if x['salary_exists'] else 'No'] for x in pending_earnings],'current-lecture-earnings')
        if request.args.get('export')=='csv':
            if view=='salary-report':
                headers=['Code','Employee','Campus','Salary Months','Earnings','Deductions','Net','Paid','Remaining']
                data=[[g['employee'].employee_no,g['employee'].name,g['campus'],len(g['rows']),cash(g['earnings']),cash(g['deductions']),cash(g['net']),cash(g['paid']),cash(g['net']-g['paid'])] for g in groups]
            else:
                headers=['Month','Code','Teacher','Campus','Lectures','Lecture Amount','Net Salary','Paid','Remaining','Status']
                data=[[r.month,employees[r.employee_id].employee_no,employees[r.employee_id].name,details(employees[r.employee_id],'employee').get('campus',''),lecture_count(r) if lecture_count(r) is not None else 'Not captured',cash(r.detail.get('lecture_pay',0)),cash(r.net),cash(r.paid),cash(r.net-r.paid),state(r)] for r in rows]
            return csv_response(headers,data,view)
        return render_template('hrm_salary_reports.html',title='Employee Salary Report' if view=='salary-report' else 'Lecture-wise Salary Report',view=view,start=start,end=end,rows=rows,groups=groups,totals=totals,employees=employees,campuses=sorted({details(e,'employee').get('campus','') for e in employees.values()}-{''}),details=details,state=state,lecture_count=lecture_count,pending_earnings=pending_earnings,preview_total=preview_total,preview_count=preview_count,missing_rates=missing_rates)

    @bp.get('/salary/<int:sid>')
    def salary_detail(sid):
        row=db.get_or_404(Salary,sid);employee=db.get_or_404(Employee,row.employee_id)
        return render_template('hrm_salary_detail.html',title='Salary Details',row=row,employee=employee,state=state(row))
    app.register_blueprint(bp)
