"""Database-backed pre-test reports. Unknown allocations are never fabricated."""
import calendar,csv,io,secrets
from urllib.parse import urlencode
from collections import Counter,defaultdict
from datetime import date,timedelta
from school_clock import school_today,attendance_clock
from decimal import Decimal,InvalidOperation
from flask import Blueprint,abort,redirect,render_template,request,url_for,session,g
from module_catalog import TITLES
from report_exports import report_xlsx
from receipt_particulars import saved_allocation
from record_schema import FORMER_STUDENT_STATUSES, HRM_CATALOG_CATEGORIES, hrm_catalog_values

FEE_REPORTS={'fee-sheet','fee-report','daily-fees','class-fees','student-fees','defaulters','family-defaulters','monthly-defaulters','fee-reminder'}
STUDENT_LOOKUP_REPORTS = {'fee-report', 'daily-fees', 'fee-sheet', 'student-fees', 'defaulters', 'monthly-defaulters', 'fee-reminder'}
ATTENDANCE_REPORTS={'combined-attendance','daily-attendance','individual-attendance','attendance-summary','absentees','attendance-sheet','staff-attendance-report','staff-attendance-sheet'}

def configure_reports(app,db,Student,Employee):
    bp=Blueprint('reports',__name__,url_prefix='/workspace/reports')
    models=app.extensions['ops_models'];rm=app.extensions['record_models'];Bill=models['bill'];Receipt=models['receipt'];Daily=models['daily'];Workflow=models['workflow'];Score=models['score']
    details=app.extensions['operation_helpers']['details']
    def fail(message):abort(422,description=message)
    def parsedate(value):
        try:return date.fromisoformat(value)
        except (ValueError,TypeError):fail('Enter a valid date.')
    def bounds():
        start=request.args.get('from',school_today().replace(day=1).isoformat());end=request.args.get('to',school_today().isoformat())
        if len(start)==7:start+='-01'
        if len(end)==7:
            try:end+='-'+str(calendar.monthrange(int(end[:4]),int(end[5:7]))[1])
            except (ValueError,calendar.IllegalMonthError):fail('Enter a valid month.')
        a,b=parsedate(start),parsedate(end)
        if a>b:fail('From must precede To.')
        if (b-a).days>3660:fail('Choose a range of at most ten years.')
        return a,b
    def options(category):
        values=[r.value for r in rm['settings'].query.filter_by(category=category).order_by(rm['settings'].value).all()]
        return hrm_catalog_values(category,values) if category in HRM_CATALOG_CATEGORIES else values
    def match(person,kind='student',data=None):
        d=details(person,kind) if data is None else data
        filter_keys=('campus','department','designation','gender') if kind=='employee' else ('campus','class_name','section','academic_session','gender','group_name')
        for key in filter_keys:
            values=[v for v in request.args.getlist(key) if v]
            actual=person.class_name if key=='class_name' and kind=='student' else person.role if key=='designation' and kind=='employee' else d.get(key,'')
            if values and actual not in values:return False
        if request.args.get('enrolled')=='1' and person.status!='Active':return False
        if request.args.get('status') and person.status!=request.args['status']:return False
        if request.args.get('person_id') and str(person.id)!=request.args['person_id']:return False
        return True

    def student_matches_lookup(student, lookup):
        if not lookup:
            return True
        sid = lookup.removeprefix('#').strip()
        if sid.isdecimal():
            return sid.lstrip('0') == str(student.id)
        return lookup.casefold() in ' '.join((student.name or '').split()).casefold()

    def export(headers,rows,name):
        stream=io.StringIO();writer=csv.writer(stream);writer.writerow(headers)
        for row in rows:writer.writerow(["'"+str(x) if str(x).lstrip().startswith(('=','+','-','@')) else str(x) for x in row])
        response=app.response_class('\ufeff'+stream.getvalue(),mimetype='text/csv');response.headers['Content-Disposition']=f'attachment; filename="instituteaxis-{name}.csv"';return response
    def response(view,headers,rows,totals=None,**kw):
        export_kind = request.args.get('export')
        if export_kind in ('csv', 'xlsx') and kw.get('total_row'):
            rows = [*rows, kw['total_row']]
        if export_kind=='csv':return export(headers,rows,view)
        if export_kind=='xlsx':
            try:return report_xlsx(headers,rows,view)
            except ValueError as error:fail(str(error))
        student_lookup = view in STUDENT_LOOKUP_REPORTS
        return render_template('reports.html',title='Staff Attendance Sheet' if view=='staff-attendance-sheet' else TITLES.get(view,view),view=view,headers=headers,rows=rows,totals=totals or {},report_branding=getattr(request,'report_branding_context',{}),options=options,today=school_today().isoformat(),period_type='month' if view in FEE_REPORTS and view!='daily-fees' else 'date',student_lookup=student_lookup,**kw)
    def cash(value):return f'{value/100:,.2f}'.rstrip('0').rstrip('.')

    def months_in_period(start, end):
        first = start.year * 12 + start.month - 1
        last = end.year * 12 + end.month - 1
        return [f'{index // 12:04d}-{index % 12 + 1:02d}' for index in range(first, last + 1)]

    def monthly_fee_summary(start, end, billing, included_students):
        months = {key: Counter() for key in months_in_period(start, end)}
        columns = ('payable', 'discount', 'paid', 'remaining', 'received')
        for bill in billing:
            if bill.student_id in included_students:
                months[bill.month].update(payable=bill.total, discount=bill.discount,
                                         paid=bill.paid, remaining=bill.remaining)
        receipts = db.session.query(Receipt.day, db.func.sum(Receipt.amount)).filter(
            Receipt.student_id.in_(included_students), Receipt.voided.is_(False),
            Receipt.day.between(start, end)).group_by(Receipt.day)
        for day, amount in receipts:
            months[day.strftime('%Y-%m')].update(received=amount)
        return {
            'rows': [(month, date.fromisoformat(month + '-01').strftime('%B %Y'),
                      [cash(amounts[column]) for column in columns])
                     for month, amounts in months.items()],
            'totals': [cash(sum(amounts[column] for amounts in months.values())) for column in columns],
        }

    def single_student_receipts(student, profile, receipts, start, end):
        monthly = {key: Counter() for key in months_in_period(start, end)}
        totals = Counter()
        rows = []
        for receipt, month, lines in receipts.add_columns(Bill.lines).order_by(Receipt.day, Receipt.id):
            allocation = saved_allocation(receipt, lines)
            if allocation is None and len(lines) == 1:
                allocation = [(receipt.amount, receipt.discount)]
            heads = 'Fee head not recorded'
            if allocation is not None:
                parts = []
                for line, (amount, discount) in zip(lines, allocation):
                    if amount or discount:
                        label = line.get('particular') or 'Unnamed fee head'
                        parts.append(f'{label}: Rs. {cash(amount)} received'
                                     + (f', Rs. {cash(discount)} discount' if discount else ''))
                heads = ' · '.join(parts) or '—'
            values = dict(receipts=1, received=receipt.amount, discount=receipt.discount)
            monthly[receipt.day.strftime('%Y-%m')].update(values)
            totals.update(values)
            rows.append([receipt.day.isoformat(), student.id, student.admission_no, student.name,
                         receipt.id, receipt.bill_id, profile.get('campus', ''), month, receipt.account,
                         heads, 1, cash(receipt.amount), cash(receipt.discount)])
        columns = ['Payment Date', 'SID', 'Admission No.', 'Student', 'Receipt No.', 'Challan No.',
                   'Campus', 'Challan Month', 'Receiving Account', 'Fee Heads', 'Receipts', 'Collected', 'Discount']
        # Identify the selected student in exported totals even when the period has no receipts.
        total_row = ['Total', student.id, student.admission_no, student.name, '', '',
                     profile.get('campus', ''), '', '', '', totals['receipts'], cash(totals['received']), cash(totals['discount'])]
        monthly_rows = [(date.fromisoformat(key + '-01').strftime('%B %Y'), values['receipts'],
                         cash(values['received']), cash(values['discount'])) for key, values in monthly.items()]
        return response('daily-fees', columns, rows,
                        {'Total Fee Collected (Rs.)': total_row[-2], 'Total Discount (Rs.)': total_row[-1]},
                        total_row=total_row, receipt_student=student, receipt_profile=profile, receipt_months=monthly_rows)

    def daily_fee_collection(start,end,lookup):
        grouping = request.args.get('group_by', 'student')
        if grouping not in ('student', 'account'):
            fail('Choose a valid collection report view.')

        candidates = Student.query.all()
        profiles = app.extensions['record_helpers']['raw_many']('student', candidates)
        students = {student.id: student for student in candidates
                    if student_matches_lookup(student, lookup) and match(student, data=profiles[student.id])}
        # Both the receipt and its linked challan must belong to the same selected student.
        # This also matches the Owner App's person-specific receipt query.
        receipts = db.session.query(Receipt, Bill.month).join(Bill, Bill.id == Receipt.bill_id).filter(
            Receipt.student_id.in_(students), Bill.student_id==Receipt.student_id,
            Receipt.voided.is_(False), Receipt.day.between(start, end))
        account = request.args.get('account', '')
        if account:
            receipts = receipts.filter(Receipt.account == account)

        if grouping == 'student' and len(students) == 1 and (lookup or request.args.get('person_id')):
            student=next(iter(students.values()))
            return single_student_receipts(student, profiles[student.id], receipts, start, end)

        amounts = defaultdict(Counter)
        accounts = defaultdict(set)
        months = defaultdict(set)
        for receipt, month in receipts:
            if grouping == 'account':
                key = (receipt.day, receipt.account)
            else:
                key = (receipt.day, receipt.student_id)
                accounts[key].add(receipt.account)
                months[key].add(month)
            amounts[key].update(receipts=1, collected=receipt.amount, discount=receipt.discount)

        totals = Counter()
        rows = []
        headers = ['Payment Date', 'Receiving Account', 'Receipts', 'Collected', 'Discount']
        if grouping == 'student':
            headers = ['Payment Date', 'SID', 'Admission No.', 'Student', 'Father / Guardian', 'Family No.',
                       'Campus', 'Class', 'Section', 'Roll No.', 'Challan Months', 'Receiving Account',
                       'Receipts', 'Collected', 'Discount']
        for key, amount in sorted(amounts.items()):
            paid_on, identity = key
            totals.update(amount)
            if grouping == 'account':
                row = [paid_on.isoformat(), identity]
            else:
                student = students[identity]
                info = profiles[identity]
                row = [paid_on.isoformat(), student.id, student.admission_no, student.name,
                       info.get('father') or student.father or '', info.get('family_no', ''),
                       info.get('campus', ''), student.class_name or '', info.get('section', ''),
                       info.get('roll_no', ''), ', '.join(sorted(months[key])), ', '.join(sorted(accounts[key]))]
            rows.append([*row, amount['receipts'], cash(amount['collected']), cash(amount['discount'])])

        total_row = ['Total', *([''] * (len(headers)-4)), totals['receipts'],
                     cash(totals['collected']), cash(totals['discount'])]
        return response('daily-fees', headers, rows,
                        {'Total Fee Collected (Rs.)': total_row[-2], 'Total Discount (Rs.)': total_row[-1]},
                        total_row=total_row,
                        note='Collection is based on payment date. Discounts are shown separately from money received.')

    @bp.route('/fees/<view>', methods=['GET','POST'])
    def fees(view):
        if view not in FEE_REPORTS:abort(404)
        # Compatibility with clients that resubmit the filter form as POST.
        # This route never changes fee records; the canonical GET rechecks
        # normal report and export permissions.
        if request.method == 'POST':
            if view != 'class-fees':abort(405)
            allowed = ('from','to','campus','class_name','section','academic_session',
                       'gender','group_name','person_id','particular','period_basis',
                       'sort','enrolled','defaulters','export')
            criteria=[]
            for key in allowed:
                values=request.form.getlist(key) if key in request.form else request.args.getlist(key)
                criteria.extend((key,value) for value in values)
            target=url_for('reports.fees',view=view)
            return redirect(target+('?' + urlencode(criteria) if criteria else ''),code=303)
        start,end=bounds()
        lookup = ' '.join(request.args.get('student_name', '')[:120].split()) if view in STUDENT_LOOKUP_REPORTS else ''
        if view=='daily-fees':
            return daily_fee_collection(start,end,lookup)
        period_basis = request.args.get('period_basis', 'challan' if request.args else 'payment') if view == 'class-fees' else 'challan'
        if period_basis not in ('challan', 'payment'):fail('Choose a valid fee report period.')
        historical_metric = (view == 'class-fees' and period_basis == 'payment') or (view == 'fee-sheet' and request.args.get('metric', 'remaining') != 'remaining'
                             and not request.args.get('defaulters'))
        students = {}
        family_numbers = {}
        family_guardians = {}
        candidates = Student.query.all() if view in ('class-fees','defaulters','fee-reminder') else Student.query
        class_profiles = (app.extensions['record_helpers']['raw_many']('student', candidates)
                          if view in ('class-fees','defaulters','fee-reminder') else None)
        for student in candidates:
            if not student_matches_lookup(student, lookup):
                continue
            if not historical_metric and student.status in FORMER_STUDENT_STATUSES:
                continue
            profile = class_profiles[student.id] if class_profiles is not None else details(student)
            if not match(student, data=profile):
                continue
            students[student.id] = student
            if view == 'family-defaulters':
                family_numbers[student.id] = profile.get('family_no') or f'Individual {student.id}'
                family_guardians[student.id] = profile.get('father') or student.father or ''
        if view == 'family-defaulters':
            family_query = ' '.join(request.args.get('family_q', '')[:120].split()).casefold()
            if family_query:
                matching_families = {
                    family_numbers[sid] for sid, student in students.items()
                    if family_query in family_numbers[sid].casefold()
                    or family_query in ' '.join(family_guardians[sid].split()).casefold()
                    or student_matches_lookup(student, family_query)
                }
                students = {sid: student for sid, student in students.items()
                            if family_numbers[sid] in matching_families}
        all_bills=Bill.query.filter(Bill.student_id.in_(students)).order_by(Bill.month,Bill.id).all()
        billing=[b for b in all_bills if start.strftime('%Y-%m')<=b.month<=end.strftime('%Y-%m')]
        if view=='fee-sheet':
            distance=(end.year-start.year)*12+end.month-start.month
            if distance>11:fail('Student Fee Sheet supports up to twelve months per sheet.')
            metric=request.args.get('metric','remaining')
            if metric not in ('payable','paid','discount','remaining'):fail('Choose a fee sheet amount type.')
            months=[f'{(start.year*12+start.month-1+i)//12:04d}-{(start.year*12+start.month-1+i)%12+1:02d}' for i in range(distance+1)]
            grid={};totals={k:0 for k in ('payable','paid','discount','remaining')}
            for bill in billing:
                cell=grid.setdefault((bill.student_id,bill.month),dict(payable=0,paid=0,discount=0,remaining=0))
                for key,value in dict(payable=bill.total,paid=bill.paid,discount=bill.discount,remaining=bill.remaining).items():cell[key]+=value;totals[key]+=value
            rows=[]
            for sid,student in students.items():
                cells=[grid.get((sid,m)) for m in months]
                if request.args.get('defaulters')=='1' and not any(c and c['remaining']>0 for c in cells):continue
                d=details(student)
                rows.append([sid,d.get('roll_no',''),student.name,d.get('campus',''),student.class_name or '',d.get('section',''),*[cash(c[metric]) if c else '—' for c in cells],cash(sum(c[metric] for c in cells if c))])
            natural=lambda value:(0,int(value)) if str(value).isdigit() else (1,str(value).casefold())
            sort=request.args.get('sort','sid')
            rows.sort(key=(lambda r:(natural(r[1]),r[0])) if sort=='roll' else (lambda r:(str(r[4]).casefold(),natural(r[1]),r[0])) if sort=='class' else (lambda r:r[0]))
            included={r[0] for r in rows}
            if request.args.get('defaulters')=='1':
                totals={k:sum(c[k] for (sid,m),c in grid.items() if sid in included) for k in totals}
            monthly_totals=Counter()
            for (sid,month),cell in grid.items():
                if sid in included:monthly_totals[month]+=cell[metric]
            total_row=['Grand Total',*(['']*5),*[cash(monthly_totals[m]) for m in months],cash(sum(monthly_totals.values()))]
            return response(view,['SID','Roll No','Student','Campus','Class','Section',*[date.fromisoformat(m+'-01').strftime('%b %Y') for m in months],'Total '+metric.title()],rows,{k.title():cash(v) for k,v in totals.items()},total_row=total_row,total_footer_start=6,note='One row per student, grouped by challan month. Choose Payable, Paid, Discount or Remaining. Payments are lifetime totals against those challans; a dash means no challan. Amounts include all fee heads without guessing line allocations.')
        if view=='class-fees':
            helpers=app.extensions['fee_setup_helpers']
            requested=helpers['resolve'](' '.join(request.args.get('particular', '')[:120].split()))
            def head_name(value):
                # Normalize labels for reporting only; do not modify saved fee heads or bills.
                return ' '.join(str(helpers['label'](value or '')).split())
            selected=head_name(requested).casefold() if requested else ''
            groups=defaultdict(lambda:[0,0,0,0,False])
            labels={}
            # Choices come from configured heads and saved challans in this school.
            choices = {head_name(head['key']).casefold(): head_name(head['key'])
                       for head in helpers['heads']()}
            for bill in all_bills:
                for line in bill.lines:
                    name = head_name(line.get('particular',''))
                    if name:choices.setdefault(name.casefold(),name)
            particular_choices = sorted(choices.values(), key=str.casefold)
            if requested and selected not in choices:
                particular_choices.append(request.args.get('particular','')[:120])
            # Load receipts once for the scoped bill set, rather than one
            # database round trip per challan (especially costly on remote DBs).
            receipt_query = Receipt.query.join(Bill, Bill.id == Receipt.bill_id).filter(
                Bill.student_id.in_(students), Receipt.voided.is_(False))
            if period_basis == 'payment':
                receipt_query = receipt_query.filter(Receipt.day.between(start,end))
            else:
                receipt_query = receipt_query.filter(Bill.month.between(start.strftime('%Y-%m'),end.strftime('%Y-%m')))
            receipts_by_bill=defaultdict(list)
            for receipt in receipt_query.order_by(Receipt.id):
                receipts_by_bill[receipt.bill_id].append(receipt)
            if period_basis == 'payment':
                # Payment period includes earlier challans and former pupils unless explicitly filtered.
                # Never allocate an unidentified mixed-head receipt to any one head.
                for bill in all_bills:
                    receipts=receipts_by_bill.get(bill.id)
                    if not receipts:continue
                    if request.args.get('defaulters') and bill.remaining<=0:continue
                    positions=defaultdict(list)
                    for index,line in enumerate(bill.lines):
                        name=head_name(line.get('particular',''))
                        if not name:continue
                        normalized=name.casefold()
                        positions[normalized].append(index)
                        labels.setdefault(normalized,name)
                    for receipt in receipts:
                        allocation=saved_allocation(receipt,bill.lines)
                        if allocation is None and len(positions)==1 and sum(map(len,positions.values()))==len(bill.lines):
                            fallback=True
                        else:
                            fallback=False
                        for normalized,indexes in positions.items():
                            key=(students[bill.student_id].class_name or 'Unassigned',normalized)
                            if allocation is None and not fallback:
                                if receipt.amount or receipt.discount:groups[key][4]=True
                                continue
                            paid=receipt.amount if fallback else sum(allocation[i][0] for i in indexes)
                            discount=receipt.discount if fallback else sum(allocation[i][1] for i in indexes)
                            if paid or discount:
                                group=groups[key];group[1]+=paid;group[2]+=discount;group[3]+=1
                matching = {selected} if selected in choices else {head for head in labels if selected in head}
                entries=[(cls,part,values) for (cls,part),values in sorted(groups.items())
                         if not selected or part in matching]
                rows=[[cls,labels[part],count,cash(paid) if not unknown else 'Allocation unavailable',
                       cash(discount) if not unknown else 'Allocation unavailable']
                      for cls,part,(_,paid,discount,count,unknown) in entries]
                incomplete=any(v[4] for _,_,v in entries)
                total_paid=sum(v[1] for _,_,v in entries)
                total_discount=sum(v[2] for _,_,v in entries)
                totals={'Verified Fee Received (Rs.)':cash(total_paid),
                        'Verified Discount (Rs.)':cash(total_discount)}
                if incomplete:totals['Collection completeness']='Incomplete — unallocated receipts'
                total_row=['Verified total (incomplete)' if incomplete else 'Verified total','','',cash(total_paid),cash(total_discount)]
                return response(view,['Class','Particular','Receipts per Head','Received','Discount'],rows,totals,
                                total_row=total_row,particular_choices=particular_choices,
                                selected_particular=choices.get(selected,request.args.get('particular','')),
                                period_basis=period_basis,
                                note='Payment Month uses actual receipt dates, including payments against older challans. Verified totals exclude unallocated portions of historic mixed-head receipts; discounts are not money received.')

            for bill in billing:
                if request.args.get('defaulters') and bill.remaining<=0:continue
                # Group repeated/case-variant particulars on each challan.
                bill_heads=defaultdict(int)
                positions=defaultdict(list)
                for index,line in enumerate(bill.lines):
                    name=head_name(line.get('particular',''))
                    if not name:continue
                    normalized=name.casefold()
                    bill_heads[normalized]+=int(line.get('amount',0))
                    positions[normalized].append(index)
                    labels.setdefault(normalized,name)
                # Only explicit, validated receipt allocations may be attributed
                # to individual heads. Historic mixed-head payments remain unknown.
                head_paid=defaultdict(int);head_discount=defaultdict(int)
                unknown=False
                for receipt in receipts_by_bill.get(bill.id,()):
                    allocations=saved_allocation(receipt,bill.lines)
                    if allocations is not None:
                        for name,indexes in positions.items():
                            head_paid[name]+=sum(allocations[i][0] for i in indexes)
                            head_discount[name]+=sum(allocations[i][1] for i in indexes)
                    elif len(bill_heads)==1:
                        name=next(iter(bill_heads))
                        head_paid[name]+=receipt.amount
                        head_discount[name]+=receipt.discount
                    else:
                        unknown=True
                # A discrepancy between receipt totals and challan totals also
                # makes allocation unsafe (e.g. older imported transactions).
                if sum(head_paid.values())!=bill.paid or sum(head_discount.values())!=bill.discount:
                    unknown=True
                for normalized,amount in bill_heads.items():
                    key=(students[bill.student_id].class_name or 'Unassigned',normalized)
                    group=groups[key]
                    group[0]+=amount;group[1]+=head_paid[normalized]
                    group[2]+=head_discount[normalized];group[3]+=1
                    group[4]=group[4] or unknown
            matching_heads = labels.keys()
            if selected:
                matching_heads = {selected} if selected in choices else {head for head in labels if selected in head}
            rows=[[cls,labels[part],count,cash(billed),
                   cash(paid) if not unknown else 'Allocation unavailable',
                   cash(discount) if not unknown else 'Allocation unavailable',
                   cash(billed-paid-discount) if not unknown else 'Allocation unavailable']
                  for (cls,part),(billed,paid,discount,count,unknown) in sorted(groups.items())
                  if part in matching_heads]
            entries=[values for (_,part),values in groups.items() if part in matching_heads]
            unknown=any(v[4] for v in entries)
            totals={'Payable (Rs.)':cash(sum(v[0] for v in entries)),
                    'Paid (Rs.)':'Allocation unavailable' if unknown else cash(sum(v[1] for v in entries)),
                    'Discount (Rs.)':'Allocation unavailable' if unknown else cash(sum(v[2] for v in entries)),
                    'Remaining (Rs.)':'Allocation unavailable' if unknown else cash(sum(v[0]-v[1]-v[2] for v in entries))}
            return response(view,['Class','Particular','Challans','Payable','Paid','Discount','Remaining'],rows,totals,
                            total_row=['Total','',sum(v[3] for v in entries),*totals.values()],
                            particular_choices=particular_choices,selected_particular=choices.get(selected,request.args.get('particular','')),
                            period_basis=period_basis,note='Fee-head totals use verified saved payment allocations. Historic multi-head receipts without allocations remain unavailable until reconciled; no estimated amounts are reported.')
        pending_months = request.args.get('pending_months') or '0'
        if not pending_months.isdecimal() or len(pending_months) > 10:
            fail('Pending-month count must be a non-negative integer.')
        minmonths = int(pending_months)
        if view=='monthly-defaulters':
            groups=defaultdict(lambda:[0,0,0,0])
            for b in billing:
                if b.remaining<=0:continue
                key=(b.month,b.student_id);g=groups[key]
                for i,value in enumerate([b.total,b.discount,b.paid,b.remaining]):g[i]+=value
            pending_counts = Counter(sid for _, sid in groups)
            included=[(m,sid,values) for (m,sid),values in sorted(groups.items())
                      if pending_counts[sid] >= minmonths]
            rows=[[m,sid,students[sid].name,students[sid].class_name,*map(cash,values)]
                  for m,sid,values in included]
            totals={key:cash(sum(values[i] for _,_,values in included))
                    for i,key in enumerate(('Payable','Discount','Paid','Remaining'))}
            count=len({sid for _,sid,_ in included})
            return response(view,['Month','SID','Student','Class','Payable','Discount','Paid','Remaining'],rows,totals,
                            total_row=[f'Grand Total ({count} students)','','','',*totals.values()],
                            defaulter_totals=dict(footer_start=4,caption=f'{count} students · {len(included)} pending student-months'))
        summary={sid:dict(payable=0,discount=0,paid=0,remaining=0,months=set(),bills=0,states=Counter()) for sid in students}
        for b in billing:
            g=summary[b.student_id];g['bills']+=1;g['payable']+=b.total;g['paid']+=b.paid;g['discount']+=b.discount;g['remaining']+=b.remaining;g['states'][b.state]+=1
            if b.remaining>0:g['months'].add(b.month)
        if view in ('defaulters','family-defaulters','fee-reminder') or request.args.get('defaulters'):summary={sid:g for sid,g in summary.items() if g['remaining']>0}
        summary={sid:g for sid,g in summary.items() if len(g['months'])>=minmonths}
        totals={key.title():cash(sum(g[key] for g in summary.values())) for key in ('payable','discount','paid','remaining')}
        if view=='family-defaulters':
            families={}
            for sid,g in summary.items():
                number = family_numbers[sid]
                f=families.setdefault(number,dict(father=family_guardians[sid],students=[],payable=0,discount=0,paid=0,remaining=0))
                f['students'].append(students[sid].name)
                for key in ('payable','discount','paid','remaining'):f[key]+=g[key]
            rows=[[number,f['father'],', '.join(f['students']),*[cash(f[k]) for k in ('payable','discount','paid','remaining')]] for number,f in sorted(families.items())]
            count=len(families)
            family_label=f'{count} '+('family' if count==1 else 'families')
            challans=sum(item['bills'] for item in summary.values())
            return response(view,['Family No','Father','Students','Payable','Discount','Paid','Remaining'],rows,totals,
                            total_row=[f'Grand Total ({family_label})','','',*totals.values()],
                            defaulter_totals=dict(footer_start=3,caption=f'{family_label} · {len(summary)} students · {challans} challans'))
        if view=='fee-reminder':
            # Only offer students from the current school's filtered, outstanding records.
            # The selected print preview uses a separate, explicit GET request.
            keys=('from','to','student_name','campus','class_name','section','academic_session',
                  'gender','group_name','pending_months','person_id','enrolled','status')
            filters=[(key,value) for key in keys for value in request.args.getlist(key) if value]
            for key,value in (('from',start.strftime('%Y-%m')),('to',end.strftime('%Y-%m'))):
                if not any(k==key for k,_ in filters):filters.append((key,value))
            report_url=url_for('reports.fees',view=view)
            selection_url=report_url+'?'+urlencode(filters)
            print_mode=request.args.get('print_selected')=='1'
            selected={}
            if print_mode:
                raw=request.args.getlist('student_ids')
                if not raw or len(raw)>100:fail('Select 1 to 100 students per print batch.')
                if any(not value.isdecimal() or len(value)>18 for value in raw):fail('Invalid student selection.')
                selected_ids=set(map(int,raw))
                if not selected_ids<=summary.keys():
                    fail('Some selected students no longer match this outstanding report. Fetch the current report and select again.')
                selected={sid:amounts for sid,amounts in summary.items() if sid in selected_ids}
            filter_fields=(('campus','Campus'),('class_name','Class'),('section','Section'),
                           ('academic_session','Session'),('gender','Gender'),('group_name','Group / Discipline'))
            reminder_options={}
            if not print_mode:
                for key,label in filter_fields:
                    observed={str(student.class_name or '') if key=='class_name' else
                              str(class_profiles[student.id].get(key) or '') for student in candidates}
                    reminder_options[key]=sorted(({str(value) for value in options(key)}|observed)-{''},key=str.casefold)
            return render_template('fee_reminders.html',title='Print Fee Reminder',students=students,
                                   summary=summary,selected=selected,start=start,end=end,
                                   profiles=class_profiles,filter_fields=filter_fields,options=reminder_options,
                                   filters=filters,selection_url=selection_url,report_url=report_url,
                                   print_mode=print_mode)
        headers=['SID','Roll No','Student','Father','Campus','Class','Section','Session','Status','Challans','Payable','Discount','Paid','Remaining','Pending Months']
        if view=='student-fees':headers+=['Fully Paid','Partially Paid','Unpaid','No Challan']
        rows=[]
        for sid,g in summary.items():
            s=students[sid];d=class_profiles[sid] if class_profiles is not None else details(s);row=[sid,d.get('roll_no',''),s.name,s.father or '',d.get('campus',''),s.class_name or '',d.get('section',''),d.get('academic_session',''),s.status,g['bills'],*[cash(g[k]) for k in ('payable','discount','paid','remaining')],len(g['months'])]
            if view=='student-fees':row+=[g['states']['Fully Paid'],g['states']['Partially Paid'],g['states']['Unpaid'],int(not g['bills'])]
            rows.append(row)
        sort=request.args.get('sort','sid');index={'sid':0,'roll':1,'class':5}.get(sort,0);rows.sort(key=lambda row:str(row[index]).casefold() if index else row[0])
        monthly_summary = monthly_fee_summary(start, end, billing, list(summary)) if view == 'fee-report' else None
        receipt_report_url = None
        if view == 'student-fees' and len(summary) == 1 and (lookup or request.args.get('person_id')):
            today = school_today()
            receipt_end = min(end, today) if start <= today else end
            receipt_report_url = url_for('reports.fees', view='daily-fees', student_name=next(iter(summary)),
                                         **{'from': start.isoformat(), 'to': receipt_end.isoformat()})
        total_row=None
        defaulter_totals=None
        if view in ('fee-report','student-fees'):
            total_row=['Grand Total',*(['']*8),sum(item['bills'] for item in summary.values()),
                       totals['Payable'],totals['Discount'],totals['Paid'],totals['Remaining'],
                       sum(len(item['months']) for item in summary.values())]
            if view=='student-fees':
                total_row += [sum(item['states'][state] for item in summary.values())
                              for state in ('Fully Paid','Partially Paid','Unpaid')]
                total_row += [sum(not item['bills'] for item in summary.values())]
        if view=='defaulters':
            count=len(summary)
            challans=sum(item['bills'] for item in summary.values())
            pending_months_total=sum(len(item['months']) for item in summary.values())
            # Grand total is computed from the same filtered student summaries,
            # not the visible page, client-side selection or SMS queue.
            total_row=[f'Grand Total ({count} students)',*(['']*8),challans,
                       totals['Payable'],totals['Discount'],totals['Paid'],totals['Remaining'],
                       pending_months_total]
            defaulter_totals=dict(footer_start=9,caption=f'{count} students · {challans} challans · {pending_months_total} pending student-months')
        sms_context=None
        if (view=='defaulters' and session.get('owner_id') and not session.get('demo')
                and getattr(g,'staff_principal',None) is None and not request.args.get('export')):
            devices=app.extensions['sms_models']['device'].query.filter_by(active=True).all()
            sms_context=dict(token=secrets.token_urlsafe(24),devices=devices)
        return response(view,headers,rows,totals,monthly_summary=monthly_summary,sms_context=sms_context,
                        total_row=total_row,defaulter_totals=defaulter_totals,total_footer_start=9,
                        receipt_report_url=receipt_report_url,
                        note='Amounts are lifetime payments/discounts against challans in the selected bill-month range. Day Wise Paid Challans instead filters by actual receipt date.')

    @bp.route('/attendance/<view>')
    def attendance(view):
        if view not in ATTENDANCE_REPORTS:abort(404)
        start,end=bounds();kind='staff' if view in ('staff-attendance-report','staff-attendance-sheet') else 'student';cls=Employee if kind=='staff' else Student;person_kind='employee' if kind=='staff' else 'student'
        persons={p.id:p for p in cls.query.all() if match(p,person_kind)}
        if kind=='staff':
            sort=request.args.get('sort','employee_no')
            key={'employee_no':lambda p:((p.employee_no or '').casefold(),p.id),'name':lambda p:((p.name or '').casefold(),p.id),'designation':lambda p:((p.role or '').casefold(),(p.name or '').casefold(),p.id)}.get(sort,lambda p:(p.id,))
            persons={p.id:p for p in sorted(persons.values(),key=key)}
        records=Daily.query.filter(Daily.kind==kind,Daily.day>=start,Daily.day<=end,Daily.person_id.in_(persons)).order_by(Daily.day,Daily.person_id).all()
        statuses=['Present','Absent','Late','Leave','Short Leave','Off Day','Death Leave','Paper Leave','Sandwich Leave']
        focus=next(iter(persons.values())) if request.args.get('person_id') and len(persons)==1 else None
        values={};campus=request.args.get('campus','')
        if focus:
            raw=app.extensions['record_helpers']['raw_many'](person_kind,[focus]).get(focus.id,{})
            campus=raw.get('campus','');values=app.extensions['branding_values'][person_kind](focus,raw)
            summary=Counter(r.status for r in records)
            values.update(attendance='; '.join(f'{status}: {summary[status]}' for status in statuses if summary[status]))
            if len(records)==1:values.update(time=attendance_clock(records[0].time_in),qr_att_status=records[0].status,qr_in_status=attendance_clock(records[0].time_in),qr_status=records[0].status)
        values.update(date=start.isoformat() if start==end else f'{start.isoformat()} – {end.isoformat()}',salary_month=start.strftime('%Y-%m') if start.strftime('%Y-%m')==end.strftime('%Y-%m') else f'{start:%Y-%m} – {end:%Y-%m}')
        request.report_branding_context=dict(values=values,campus=campus,person=focus)
        counts={id:Counter() for id in persons};byday=defaultdict(Counter);lookup={}
        for r in records:counts[r.person_id][r.status]+=1;byday[r.day][r.status]+=1;lookup[(r.person_id,r.day)]=r.status
        if view=='daily-attendance':
            rows=[[str(d),*[c[s] for s in statuses],sum(c.values()),max(0,len(persons)-sum(c.values()))] for d,c in sorted(byday.items())]
            return response(view,['Date',*statuses,'Marked','Unmarked'],rows)
        if view in ('attendance-sheet','staff-attendance-sheet'):
            if (end-start).days>92:fail('Printable attendance sheet supports up to 93 days per sheet.')
            dates=[start+timedelta(days=i) for i in range((end-start).days+1)]
            if not request.args.get('saturday','1')=='1':dates=[d for d in dates if d.weekday()!=5]
            if not request.args.get('sunday','1')=='1':dates=[d for d in dates if d.weekday()!=6]
            abbreviations=dict(zip(statuses,['P','A','L','LV','SL','OD','DL','PL','SdL']))
            rows=[[id,p.employee_no if kind=='staff' else details(p,person_kind).get('roll_no',''),p.name,*[abbreviations.get(lookup.get((id,d)),'—') for d in dates]] for id,p in persons.items()]
            return response(view,['ID','Code' if kind=='staff' else 'Roll No','Name',*[d.strftime('%d-%b') for d in dates]],rows,note='Saved attendance only. P = Present, A = Absent, L = Late, LV = Leave, SL = Short Leave, OD = Off Day, DL = Death Leave, PL = Paper Leave; — = Unmarked.' if kind=='staff' else None)
        if view=='absentees':
            minimum=request.args.get('absence_count','1')
            if not minimum.isdigit() or int(minimum)<1:fail('Absence count must be a positive integer.')
            rows=[]
            for id,p in persons.items():
                dates=sorted(r.day for r in records if r.person_id==id and r.status=='Absent');longest=run=0;previous=None
                for d in dates:
                    run=run+1 if previous and (d-previous).days==1 else 1;longest=max(longest,run);previous=d
                count=longest if request.args.get('consecutive')=='1' else len(dates)
                if count>=int(minimum):rows.append([id,p.name,p.class_name if kind=='student' else p.role,len(dates),longest,', '.join(map(str,dates))])
            return response(view,['ID','Name','Class / Role','Absent Days','Longest Consecutive Calendar Days','Dates'],rows,note='Consecutive days means adjacent calendar dates. Holidays are not inferred without a configured school calendar.')
        if view=='attendance-summary':
            groups=defaultdict(Counter);strength=Counter(p.class_name or 'Unassigned' for p in persons.values())
            for r in records:groups[persons[r.person_id].class_name or 'Unassigned'][r.status]+=1
            rows=[];days=(end-start).days+1
            for group,n in strength.items():
                c=groups[group];marked=sum(c.values());rows.append([group,n,*[c[s] for s in statuses],marked,max(0,n*days-marked),f'{c["Present"]/marked*100:.1f}%' if marked else '—'])
            return response(view,['Class','Students',*statuses,'Marked Person-days','Unmarked Calendar Person-days','Present / Marked %'],rows,note='Summary covers saved records. Unmarked person-days use the selected calendar range; no working-day calendar is assumed.')
        if view=='individual-attendance':
            rows=[[str(r.day),r.person_id,persons[r.person_id].name,r.status] for r in records]
            return response(view,['Date','ID','Name','Status'],rows)
        if kind=='staff':
            summary=Counter(r.status for r in records)
            # Keep historical Sandwich Leave visible only where it was actually recorded.
            staff_statuses=[s for s in statuses if s!='Sandwich Leave' or summary[s]]
            rows=[[id,p.name,p.role,*[counts[id][s] for s in staff_statuses],sum(counts[id].values())] for id,p in persons.items()]
            totals={'Employees':len(persons),'Marked days':len(records),'Present':summary['Present'],'Absent':summary['Absent'],'Late':summary['Late'],'Leave days':sum(summary[s] for s in ('Leave','Short Leave','Death Leave','Paper Leave','Sandwich Leave')),'Off days':summary['Off Day']}
            return response(view,['ID','Name','Designation',*staff_statuses,'Marked'],rows,totals=totals,note='Counts are based on saved day-wise attendance in the selected range. Unmarked days are not counted as absences. For undated payroll totals, use Monthly Attendance.')
        rows=[[id,p.name,p.class_name,*[counts[id][s] for s in statuses],sum(counts[id].values())] for id,p in persons.items()]
        return response(view,['ID','Name','Class / Designation',*statuses,'Marked'],rows)

    @bp.route('/teacher-performance')
    def teacher_performance():
        start,end=bounds()
        try:passmark=Decimal(request.args.get('pass_mark','40'))
        except InvalidOperation:fail('Pass mark must be numeric.')
        if not passmark.is_finite() or not 0<=passmark<=100:fail('Pass mark must be 0 to 100.')
        teachers={e.id:e for e in Employee.query.all() if 'teacher' in (e.role or '').lower()};groups=defaultdict(lambda:dict(appeared=0,absent=0,leave=0,passed=0,percentages=[],papers=set()))
        for award in Workflow.query.filter_by(kind='awards').all():
            if any(request.args.getlist('class_name')) and award.data.get('class_name') not in request.args.getlist('class_name'):continue
            if any(request.args.getlist('campus')) and award.data.get('campus') not in request.args.getlist('campus'):continue
            for score in Score.query.filter_by(award_id=award.id).all():
                if score.paper>=len(award.data['papers']):continue
                paper=award.data['papers'][score.paper];teacher=paper.get('teacher','')
                if paper.get('grading','Marks')!='Marks' or paper.get('total',0)<=0:continue
                if not str(teacher).isdigit() or int(teacher) not in teachers:continue
                if not start<=parsedate(paper['date'])<=end:continue
                if request.args.get('subject') and paper['subject']!=request.args['subject']:continue
                if request.args.get('test_type') and paper['type']!=request.args['test_type']:continue
                if request.args.get('person_id') and teacher!=request.args['person_id']:continue
                g=groups[int(teacher)];g['papers'].add((award.id,score.paper))
                if score.state=='A':g['absent']+=1
                elif score.state=='L':g['leave']+=1
                elif score.obtained is not None:
                    percent=score.obtained/paper['total']*100;g['percentages'].append(percent);g['appeared']+=1;g['passed']+=percent>=float(passmark)
        ordered=sorted(groups.items(),key=lambda item:-(sum(item[1]['percentages'])/len(item[1]['percentages']) if item[1]['percentages'] else 0))
        rows=[];rank=0;previous=None
        for teacher,g in ordered:
            average=round(sum(g['percentages'])/len(g['percentages']),2) if g['percentages'] else 0
            if previous!=average:rank+=1;previous=average
            rows.append([rank,teachers[teacher].name,len(g['papers']),g['appeared'],g['absent'],g['leave'],g['passed'],g['appeared']-g['passed'],f'{average:.2f}%',f'{g["passed"]/g["appeared"]*100:.2f}%' if g['appeared'] else '—'])
        return response('teacher-performance',['Rank','Teacher','Papers','Appeared','Absent','Leave','Passed','Failed','Average','Pass Rate'],rows,note='Average is the mean percentage of saved numeric student-paper marks. A/L excluded; equal rounded averages share a dense rank. Improvement comparisons require a separately selected baseline and are not included here.')

    app.register_blueprint(bp)








