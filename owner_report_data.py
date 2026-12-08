"""Trusted, tenant-scoped read-only report adapters for conversational answers.

All queries use the existing request's institute engine and selected campus.
Neither the utterance nor database rows are sent to an external model.
"""
from collections import defaultdict
from sqlalchemy import case, func
from flask import url_for

from owner_report_questions import ATTENDANCE_URDU, detailed_report_url, localized
from whatsapp_reports import SUMMARIES, pkr

LIMIT = 25


def answer(app, db, Student, Employee, intent, urdu, campus, today, *, page=1):
    key, period, breakdown = intent.key, intent.period, intent.breakdown
    if key == 'salary-payments':
        ur,en,target = ('ادا کی گئی تنخواہیں','Salary payments','salary-report')
    elif key == 'expense-total':
        ur,en,target = ('اسکول کے اخراجات','School expenses','finance-daily-profit')
    else:
        ur,en,target = SUMMARIES[key]
    tr = lambda english, translation: localized(urdu, english, translation)
    money = lambda amount: pkr(amount, urdu)
    out = dict(urdu=urdu, title=tr(en, ur), context_used=intent.used_context)
    if not period:
        out['message'] = tr(
            'Try today, yesterday, this week, this month, or a date such as 2026-12-01. Use two dates for a range.',
            'آج، کل، اس ہفتے، اس مہینے یا 2026-12-01 جیسی تاریخ لکھیں۔ مدت کے لیے دو تاریخیں لکھیں۔',
        )
        return out
    start, end = period
    start_month, end_month = start.strftime('%Y-%m'), end.strftime('%Y-%m')
    out.update(period=str(start) if start == end else f'{start} {tr("to","تا")} {end}',
               campus=campus or tr('All campuses', 'تمام کیمپس'),class_name=intent.class_name)
    class_filter = {'class_name':intent.class_name} if intent.class_name else {}
    if key in ('fee-due','salary-due'):
        out['period'] = start_month if start_month == end_month else f'{start_month} {tr("to","تا")} {end_month}'
    out['url'] = (url_for('reports.fees' if key == 'fee-received' else 'reports.attendance',
                          view=target, **{'from':str(start),'to':str(end),'campus':campus,**class_filter})
                  if key in ('fee-received','student-attendance','staff-attendance')
                  else detailed_report_url(app,target,period,campus))
    offset = (page-1)*LIMIT
    ops = app.extensions['ops_models']
    details = app.extensions['record_models']

    def slice_table(headers, rows, count=None):
        out['headers'] = [tr(*pair) for pair in headers]
        out['table_rows'] = list(rows[:LIMIT])
        out['table_total'] = count if count is not None else len(rows)

    def scope(q, person_id, model, key_name):
        if not campus:
            return q
        profile = details[model]
        pid = getattr(profile, key_name)
        return q.filter(person_id.in_(db.session.query(pid).filter(profile.data['campus'].as_string() == campus)))

    def student_class(q, person_id):
        if not intent.class_name:
            return q
        return q.filter(person_id.in_(db.session.query(Student.id).filter(Student.class_name==intent.class_name)))

    def sumof(expr):
        return func.coalesce(func.sum(expr), 0)

    if key == 'fee-received':
        Receipt = ops['receipt']
        q = db.session.query(Receipt).filter(Receipt.day.between(start, end), Receipt.voided.is_(False))
        q = student_class(scope(q, Receipt.student_id, 'student', 'student_id'), Receipt.student_id)
        amount, discount, count, paid_students = q.with_entities(
            sumof(Receipt.amount), sumof(Receipt.discount), func.count(Receipt.id),
            func.count(func.distinct(case((Receipt.amount > 0, Receipt.student_id)))),
        ).one()
        out['rows'] = [(tr('Received', 'وصول شدہ رقم'), money(amount)),
                       (tr('Discounts', 'رعایت'), money(discount)),
                       (tr('Receipts', 'رسیدیں'), count),
                       (tr('Students who paid', 'فیس ادا کرنے والے طلبہ'), paid_students)]
        if not count:
            out['message'] = tr('No fee receipts were recorded in this period.',
                                'اس مدت میں فیس کی کوئی رسید درج نہیں ہوئی۔')
        if breakdown == 'students':
            grouped = q.join(Student, Student.id == Receipt.student_id)
            sample = grouped.with_entities(
                Student.name, Student.admission_no, Student.class_name,
                sumof(Receipt.amount), sumof(Receipt.discount), func.count(Receipt.id),
            ).group_by(Student.id,Student.name,Student.admission_no,Student.class_name).having(
                func.sum(Receipt.amount) > 0,
            ).order_by(Student.name,Student.id).offset(offset).limit(LIMIT).all()
            slice_table([('Student','طالب علم'),('Admission no.','داخلہ نمبر'),('Class','جماعت'),
                         ('Received','وصول شدہ رقم'),('Discounts','رعایت'),('Receipts','رسیدیں')],
                        [[name, no, group, money(a), money(d), n] for name,no,group,a,d,n in sample], paid_students)
            if count and not paid_students:
                out['message'] = tr('No student paid money in this period. Any recorded discounts are shown separately.',
                                    'اس مدت میں کسی طالب علم کی رقم وصول نہیں ہوئی۔ درج رعایت الگ دکھائی گئی ہے۔')
        elif breakdown in ('accounts','days'):
            pivot = Receipt.account if breakdown == 'accounts' else Receipt.day
            grouped = q.with_entities(pivot, sumof(Receipt.amount), sumof(Receipt.discount), func.count(Receipt.id)).group_by(pivot)
            sample = grouped.order_by(pivot).offset(offset).limit(LIMIT).all()
            slice_table([('Receiving account','وصولی اکاؤنٹ') if breakdown=='accounts' else ('Payment date','ادائیگی کی تاریخ'),
                         ('Received','وصول شدہ رقم'),('Discounts','رعایت'),('Receipts','رسیدیں')],
                        [[str(p), money(a), money(d), n] for p,a,d,n in sample], grouped.order_by(None).count())
            if breakdown == 'accounts':
                out['url'] = url_for('reports.fees', view='daily-fees', campus=campus,
                                     group_by='account', **{'from':str(start),'to':str(end),**class_filter})
        out['source'] = tr('Payment dates from saved, non-void receipts. Discounts are not money received.',
                           'ادائیگی کی تاریخ کے مطابق درست رسیدیں؛ منسوخ رسیدیں اور رعایت وصول شدہ رقم نہیں ہیں۔')
    elif key == 'admissions-count':
        profile = details['student']; admitted = profile.data['admission_date'].as_string()
        q = db.session.query(Student).join(profile, profile.student_id == Student.id).filter(
            admitted.between(str(start),str(end)),
            Student.status.in_(('Active','Inactive','Left','Withdrawn','Passed Out','Struck Off','Expelled','Suspended')),
        )
        if campus:
            q = q.filter(profile.data['campus'].as_string() == campus)
        q = student_class(q,Student.id)
        count = q.count()
        out['rows'] = [(tr('Total admissions','کل داخلے'),count)]
        out['source'] = tr('Uses saved admission dates of enrolled or previously enrolled students. Waiting, enquiry and refused applications are excluded.',
                           'گنتی محفوظ داخلہ تاریخ کے مطابق ہے۔ انتظار، پوچھ گچھ اور مسترد درخواستیں شامل نہیں ہیں۔')
        if not count:
            out['message']=tr('No new admissions were recorded in this period.',
                              'اس مدت میں کوئی نیا داخلہ درج نہیں ہوا۔')
        if not breakdown:
            out['url']=url_for('owner_app.ask_reports',report='admissions-count',summary=1,direct=1,
                               date_from=str(start),date_to=str(end),breakdown='students',
                               lang='ur' if urdu else 'en',campus=campus,**class_filter)
            out['url_label']=tr('Open matching admissions', 'انہی تاریخوں کے داخلے کھولیں')
        else:
            out['url']=None
        if breakdown:
            sample = q.with_entities(Student.name,Student.admission_no,Student.class_name,admitted).order_by(admitted,Student.id).offset(offset).limit(LIMIT).all()
            slice_table([('Student','طالب علم'),('Admission no.','داخلہ نمبر'),('Class','جماعت'),
                         ('Date admitted','داخلے کی تاریخ')],sample,count)
    elif key.endswith('-attendance'):
        kind = 'student' if key == 'student-attendance' else 'staff'
        person, model, pk = (Student,'student','student_id') if kind == 'student' else (Employee,'employee','employee_id')
        Daily = ops['daily']
        q = db.session.query(Daily).filter(Daily.kind == kind, Daily.day.between(start,end))
        q = scope(q, Daily.person_id, model, pk)
        if kind == 'student':
            q = student_class(q,Daily.person_id)
        totals = dict(q.with_entities(Daily.status,func.count(Daily.id)).group_by(Daily.status).all())
        if totals:
            counts = {s: totals.get(s,0) for s in ('Present','Absent','Late')}
            counts.update(totals)
            out['rows'] = [(tr(s,ATTENDANCE_URDU.get(s,s)), n) for s,n in counts.items()]
        else:
            out['message'] = tr('No attendance entries were saved for this period.',
                                'اس مدت کے لیے حاضری درج نہیں ہوئی۔')
        if breakdown:
            if intent.status:
                q = q.filter(Daily.status == intent.status)
            q = q.join(person,person.id == Daily.person_id)
            total = q.count()
            sample = q.with_entities(person.name,Daily.day,Daily.status).order_by(Daily.day,person.name,person.id).offset(offset).limit(LIMIT).all()
            slice_table([('Student','طالب علم') if kind=='student' else ('Employee','ملازم'),
                         ('Date','تاریخ'),('Attendance','حاضری')],
                        [[name,str(day),tr(status,ATTENDANCE_URDU.get(status,status))] for name,day,status in sample],total)
            if totals and not total:
                out['message'] = tr('No saved attendance matches that status.', 'اس حالت کی کوئی درج حاضری نہیں ملی۔')
        out['source'] = tr('Counts reflect saved attendance entries, not distinct people; unmarked is not absent.',
                           'گنتی درج شدہ حاضریوں کی ہے، الگ افراد کی نہیں؛ غیر درج حاضری کو غیر حاضر نہیں سمجھا گیا۔')
    elif key == 'fee-due':
        Bill = ops['bill']
        q = db.session.query(Bill,Student.name,Student.admission_no,Student.class_name).join(Student,Student.id==Bill.student_id)
        q = student_class(scope(q, Bill.student_id,'student','student_id'),Bill.student_id).filter(
            Bill.month.between(start_month,end_month))
        out['url'] = url_for('reports.fees',view=target,
                             **{'from':str(start),'to':str(end),'campus':campus,**class_filter})
        grouped = defaultdict(lambda:[0,0])
        names = {}
        for bill,name,no,group in q.yield_per(500):
            if bill.remaining > 0:
                key_ = bill.student_id
                grouped[key_][0] += bill.remaining
                grouped[key_][1] += 1
                names[key_] = (name,no,group)
        out['rows'] = [(tr('Current outstanding','موجودہ بقایا'),money(sum(v[0] for v in grouped.values()))),
                       (tr('Students with balance','بقایا والے طلبہ'),len(grouped)),
                       (tr('Outstanding challans','بقایا چالان'),sum(v[1] for v in grouped.values()))]
        if breakdown:
            ordered = sorted(grouped, key=lambda sid:(names[sid][0].casefold(),sid))
            slice_table([('Student','طالب علم'),('Admission no.','داخلہ نمبر'),('Class','جماعت'),
                         ('Outstanding','بقایا'),('Challans','چالان')],
                        [[*names[sid],money(grouped[sid][0]),grouped[sid][1]] for sid in ordered[offset:offset+LIMIT]], len(ordered))
        if not grouped:
            out['message'] = tr('No generated challans have a balance in these billing months.',
                                'ان بلنگ مہینوں میں کسی بنے ہوئے چالان پر بقایا نہیں۔')
        out['source'] = tr('Current balances on generated challans by billing month, not historical balances as of a date.',
                           'بلنگ مہینے کے حساب سے بنے ہوئے چالانوں کا موجودہ بقایا ہے، کسی پچھلی تاریخ کا نہیں۔')
    elif key == 'salary-payments':
        Salary=ops['salary']
        q=db.session.query(Salary).filter(Salary.paid_date.between(start,end),Salary.paid>0)
        q=scope(q,Salary.employee_id,'employee','employee_id')
        amount,count=q.with_entities(sumof(Salary.paid),func.count(Salary.id)).one()
        out['rows']=[(tr('Salary paid','ادا شدہ تنخواہ'),money(amount)),
                     (tr('Recorded salary payments','تنخواہ کی محفوظ ادائیگیاں'),count)]
        out['url']=None  # The existing register filters payroll month, not payment dates.
        if breakdown=='people':
            sample=q.join(Employee,Employee.id==Salary.employee_id).with_entities(
                Employee.name,Salary.paid_date,Salary.month,Salary.paid,
            ).order_by(Salary.paid_date,Employee.name,Employee.id).offset(offset).limit(LIMIT).all()
            slice_table([('Employee','ملازم'),('Payment date','ادائیگی کی تاریخ'),
                         ('Payroll month','تنخواہ کا مہینہ'),('Paid','ادا شدہ')],
                        [[name,str(day),month,money(paid)] for name,day,month,paid in sample],count)
        elif breakdown=='days':
            grouped=q.with_entities(Salary.paid_date,sumof(Salary.paid),func.count(Salary.id)).group_by(Salary.paid_date)
            sample=grouped.order_by(Salary.paid_date).offset(offset).limit(LIMIT).all()
            slice_table([('Payment date','ادائیگی کی تاریخ'),('Paid','ادا شدہ'),('Payments','ادائیگیاں')],
                        [[str(day),money(paid),n] for day,paid,n in sample],grouped.count())
        if not count:
            out['message']=tr('No salary payments were recorded on these dates.',
                              'ان تاریخوں پر تنخواہ کی کوئی ادائیگی درج نہیں ہوئی۔')
        out['source']=tr('Uses the saved salary payment date, even when the payroll belongs to a different month.',
                         'تنخواہ کے مہینے کے بجائے ادائیگی کی محفوظ تاریخ استعمال ہوئی ہے۔')
    elif key == 'salary-due':
        Salary = ops['salary']
        q = db.session.query(Salary).filter(Salary.month.between(start_month,end_month))
        q = scope(q,Salary.employee_id,'employee','employee_id')
        net,paid,due,count = q.with_entities(
            sumof(Salary.net),sumof(Salary.paid),
            sumof(case((Salary.net>Salary.paid,Salary.net-Salary.paid),else_=0)),func.count(Salary.id),
        ).one()
        out['rows'] = [(tr('Generated salary','تیار شدہ تنخواہ'),money(net)),
                       (tr('Paid','ادا شدہ'),money(paid)),(tr('Outstanding','بقایا'),money(due)),
                       (tr('Salary entries','تنخواہ کے اندراجات'),count)]
        if breakdown:
            sample = q.join(Employee,Employee.id==Salary.employee_id).with_entities(
                Employee.name,Salary.month,Salary.net,Salary.paid,
            ).order_by(Salary.month,Employee.name,Employee.id).offset(offset).limit(LIMIT).all()
            slice_table([('Employee','ملازم'),('Payroll month','تنخواہ کا مہینہ'),('Net','خالص تنخواہ'),
                         ('Paid','ادا شدہ'),('Outstanding','بقایا')],
                        [[name,month,money(n),money(p),money(max(0,n-p))] for name,month,n,p in sample],count)
        if not count:
            out['message'] = tr('No salary has been generated for these payroll months.',
                                'ان مہینوں کے لیے تنخواہ تیار نہیں کی گئی۔')
        out['source'] = tr('Uses generated payroll and current paid amounts for the payroll month, not payment dates.',
                           'تنخواہ کے مہینے کی محفوظ تنخواہیں اور ان کی موجودہ ادا شدہ رقم؛ ادائیگی کی تاریخ نہیں۔')
    elif key in ('income-expense','expense-total'):
        J = app.extensions['ledger_models']['journal']; L = app.extensions['ledger_models']['line']
        typ = L.snapshot['account_class'].as_string()
        income = sumof(case((typ=='Income',L.credit-L.debit),else_=0))
        expense = sumof(case((typ=='Expense',L.debit-L.credit),else_=0))
        q = db.session.query(J).join(L,L.journal_id==J.id).filter(J.day.between(start,end),typ.in_(('Income','Expense')))
        if campus:
            q = q.filter(J.campus==campus)
        if key == 'expense-total':
            expense_lines = q.filter(typ=='Expense')
            spent, entries = expense_lines.with_entities(expense,func.count(L.id)).one()
            out['rows'] = [(tr('Posted expenses','درج اخراجات'),money(spent))]
            if breakdown:
                grouped = expense_lines.with_entities(J.day,expense).group_by(J.day)
                sample = grouped.order_by(J.day).offset(offset).limit(LIMIT).all()
                slice_table([('Date','تاریخ'),('Expenses','اخراجات')],
                            [[str(day),money(amount)] for day,amount in sample], grouped.count())
            if not entries:
                out['message'] = tr('No expenses were posted for this period.',
                                    'اس مدت کے لیے کوئی خرچ درج نہیں ہوا۔')
            out['source'] = tr('Posted expense entries on the selected dates and campus, net of reversals.',
                              'منتخب تاریخوں اور کیمپس کے درج اخراجات؛ منسوخی کی رقم منہا ہے۔')
            return out
        received,spent,entries = q.with_entities(income,expense,func.count(L.id)).one()
        out['rows'] = [(tr('Posted income','درج آمدنی'),money(received)),
                       (tr('Posted expenses','درج اخراجات'),money(spent)),
                       (tr('Net','خالص رقم'),money(received-spent))]
        if breakdown:
            grouped = q.with_entities(J.day,income,expense).group_by(J.day)
            sample = grouped.order_by(J.day).offset(offset).limit(LIMIT).all()
            slice_table([('Date','تاریخ'),('Income','آمدنی'),('Expenses','اخراجات'),('Net','خالص رقم')],
                        [[str(day),money(a),money(b),money(a-b)] for day,a,b in sample],grouped.count())
        if not entries:
            out['message'] = tr('No income or expense was posted for this period.', 'اس مدت میں آمدنی یا خرچ درج نہیں ہوا۔')
        out['source'] = tr('Uses posted ledger entries and their saved account classification, not unposted receipts.',
                           'حساب میں درج کھاتے اور ان کی محفوظ مد شامل ہے؛ غیر درج رسیدیں شامل نہیں۔')
    return out
