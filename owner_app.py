"""Owner mobile workspace: summaries first, scoped to the signed-in institute."""
import calendar,hmac,secrets,time,hashlib,json,re
from collections import Counter,defaultdict
from datetime import date,datetime,timedelta,timezone
from flask import Blueprint,abort,flash,g,redirect,render_template,request,session,url_for
from sqlalchemy import or_
from urllib.parse import quote
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from school_clock import school_today
from zoneinfo import ZoneInfo
from widget_catalog import WIDGETS,KEYS
from widget_sources import build_widgets

# Curated destinations. The client cannot supply a redirect URL or a model name.
TOOLS={
 'compose':('New Message','/workspace/messages'),
 'assistant':('AI Assistant','/workspace/assistant'),
 'messages':('Live Chat & Messaging','/workspace/conversations'),
 'sent':('Sent Messages','/workspace/message-log'),
 'ptm':('Parent Teacher Meetings','/workspace/general/ptm/events'),
 'parents':('Parent Portal Activity','/workspace/general/parents'),
 'users':('Users & Privileges','/workspace/core/users'),
 'security':('Account Security','/workspace/core/users/my-password'),
 'apps':('School App Updates','/workspace/general/app-links'),
 'subscription':('InstituteAxis Subscription','/workspace/core/subscription'),
 'diary':('Class Diaries','/workspace/general/diary'),
 'admissions':('Admission Approvals','/workspace/admission-approvals'),
 'admission-queries':('Admission Queries','/workspace/register/queries'),
 'students':('Manage Students','/records/student'),
 'fee-plans':('Manage Fee Plans','/workspace/student-fee-plans'),
 'challans':('Fee Challans','/workspace/fees/challans'),
 'certificates':('Student Cards & Certificates','/workspace/certificates'),
 'fee-reminders':('Fee Reminders','/workspace/register/auto-reminders'),
 'fee-intimation':('Fee Intimation','/workspace/fee-intimation'),
 'sms-blaster':('SMS Blaster','/workspace/messages'),
 'sms-devices':('SMS App & Outbox','/workspace/general/sms'),
 'salary-plans':('Salary Plans','/workspace/salary-plans'),
 'increments':('Annual Increments','/workspace/register/increments'),
 'advances':('Advance Salary','/workspace/register/advances'),
 'leave-approvals':('Employee Leaves','/workspace/register/leave-approvals'),
 'payments':('Payment Approvals','/workspace/core/users/payment-requests'),
 'requisitions':('Lab & Campus Requisitions','/workspace/finance/requisitions/approvals'),
 'cash-bank':('Cash Flow & Bank Reconciliation','/workspace/finance/cash-report'),
 'payroll':('Monthly Payroll','/workspace/payroll'),
 'feedback':('Complaints & Suggestions','/workspace/general/?section=feedback'),
 'student-leaves':('Student Leave Approvals','/workspace/general/?section=leaves'),
 'verification':('User Verification','/workspace/general/parents/links'),
 'student360':('Student 360','/workspace/student-360'),
 'lecture':('Lecture Delivery','/workspace/hrm-reports/lecture-delivery'),
 'salary-report':('Salary Register','/workspace/hrm-reports/salary-report'),
 'staff-daily':('Daily Staff Attendance Register','/workspace/reports/attendance/staff-attendance-report'),
 'category-expenses':('Category-wise Expense Report','/workspace/finance/ledger/report/profit'),
 'quality':('System & Data Checks','/workspace/readiness'),
 'support':('InstituteAxis Support','/workspace/support'),
 'help':('InstituteAxis Help','/workspace/how-to'),
}
EXTRA_REPORTS=[
 ('expense-breakdown','Finance','Category-wise Expense Report','category-expenses','Posted income and expense accounts for the selected period.'),
 ('cash-bank-report','Finance','Cash Flow & Bank Reconcile','cash-bank','Cash and bank accounts, with reconciliation tools.'),
 ('student-overview','Exam & Attendance','Student 360','student360','One child: attendance, academics, fees and conduct.'),
 ('lecture-delivery','HRM','Lecture Delivery','lecture','Scheduled lessons and payroll status.'),
 ('salary-register','HRM','Monthly Payroll Register','salary-report','Salary register, allowances and advances.'),
 ('daily-staff','HRM','Daily Staff Attendance Register','staff-daily','Attendance and on-duty status by employee.'),
 ('parent-meetings','Parents & Communication','Parent–Teacher Meetings','ptm','Events, meeting attendance and parent feedback.'),
 ('parent-adoption','Parents & Communication','Parent Portal Activity','parents','Family sign-in activity and parent access.'),
 ('owner-messages','Parents & Communication','Live Chat & Messaging','messages','Your authorised parent and staff conversations.'),
 ('message-history','Parents & Communication','Sent Messages','sent','School notification and SMS request history.'),
 ('class-diaries','HRM','Class Diaries','diary','Saved subject diaries and attachments.'),
]
REPORT_KEYS=set(KEYS)|{r[0] for r in EXTRA_REPORTS}
OWNER_REPORT_LABELS = {
    'attendance-donut': 'Student Attendance',
    'staff-attendance': 'Staff Attendance',
    'paid-amount': 'Fees Collected This Month',
    'unpaid-amount': 'Outstanding Fee Amount',
    'daily-profit': 'Daily Profit & Loss',
}
REPORT_CATALOG = [
    *((key, group, label) for key, group, label, _ in WIDGETS),
    *((key, group, label) for key, group, label, _, _ in EXTRA_REPORTS),
]
REPORT_GROUPS = list(dict.fromkeys(group for _, group, _ in REPORT_CATALOG))
APP_VERSION=4
EXPENSE_PAYMENT_TERMS = (
    'cash','bank','banking','card','cheque','check payment','by check','via check',
    'online payment','online transfer','digital payment','easypaisa','easy paisa','jazzcash','jazz cash',
    'naqad','naqd','naqdi','نقد','نقدا','نقدی','کیش','بینک','بنک','کارڈ','چیک سے','آن لائن ادائیگی',
    'آن لائن ٹرانسفر','ایزی پیسہ','جاز کیش',
)

def configure_owner_app(app,db,Student,Employee):
    bp=Blueprint('owner_app',__name__,url_prefix='/owner-app')
    rm=app.extensions['record_models'];ops=app.extensions['ops_models'];D=rm['student'];E=rm['employee']
    class Preference(db.Model):
        __tablename__='owner_app_preference'
        actor=db.Column(db.String(80),primary_key=True)
        data=db.Column(db.JSON,nullable=False,default=dict)
        version=db.Column(db.Integer,nullable=False,default=1)
        __mapper_args__={'version_id_col':version}
    app.extensions['owner_app_models']=dict(preference=Preference)
    @app.context_processor
    def client_context():
        binding=app.extensions.get('mobile_client_helpers',{}).get('binding',lambda:None)()
        report_preview = (request.args.get('report_preview') == '1' and session.get('owner_id')
                          and not session.get('staff_id') and not session.get('demo'))
        return dict(is_owner_client=bool(binding and binding.get('kind')=='owner'),
                    is_owner_report_preview=bool(report_preview))
    def preference():
        row=db.session.get(Preference,'owner:'+str(session['owner_id']))
        value=dict(widgets=list(KEYS),pinned=['daily-profit','fee-defaulters','attendance-donut'],favourites=[],reminders=[])
        if row:value.update(row.data)
        return value,row
    def link(endpoint='owner_app.home',**values):
        values.setdefault('campus',g.owner_campus);values.setdefault('month',g.owner_month)
        return url_for(endpoint,**values)
    def cents(value):return 'Rs '+f'{int(value)/100:,.2f}' if value is not None else 'Not available'
    def csrf(*, write):
        if not session.get('record_csrf') or not hmac.compare_digest(request.form.get('_csrf',''),session['record_csrf']):abort(400,'Reload before saving.')
        if write:app.extensions['admission_capacity']['lock']()
    @bp.before_request
    def protect():
        if not session.get('owner_id') or session.get('staff_id') or session.get('demo') or not getattr(g,'school_identity',None):abort(403)
        g.owner_campuses=app.extensions['staff_access_helpers']['campuses']()
        g.owner_campus=request.form.get('campus','') if request.method=='POST' and request.form.get('action')=='campus' else request.values.get('campus',session.get('owner_app_campus',''))
        if g.owner_campus and g.owner_campus not in g.owner_campuses:abort(404,'Campus not found in this school.')
        g.owner_month=request.values.get('month',school_today().strftime('%Y-%m'))
        try:
            if len(g.owner_month)!=7:raise ValueError()
            g.owner_start=date.fromisoformat(g.owner_month+'-01')
            g.owner_end=min(date(g.owner_start.year,g.owner_start.month,calendar.monthrange(g.owner_start.year,g.owner_start.month)[1]),school_today())
            if g.owner_end<g.owner_start:g.owner_end=g.owner_start
        except ValueError:abort(422,'Choose a valid report month.')
        if request.method=='POST':csrf(write=request.endpoint!='owner_app.ask_reports')
    @bp.after_request
    def no_cache(response):response.headers['Cache-Control']='no-store';return response
    @bp.errorhandler(IntegrityError)
    @bp.errorhandler(StaleDataError)
    def conflict(error):
        db.session.rollback();return 'Your dashboard changed in another window. Reload before saving.',409
    @bp.context_processor
    def context():
        pref,row=preference()
        return dict(owner_link=link,owner_campus=g.owner_campus,owner_campuses=g.owner_campuses,owner_month=g.owner_month,owner_month_label=g.owner_start.strftime('%B %Y'),owner_pref=pref,owner_revision=row.version if row else 0,money=cents,tools=TOOLS,app_version=APP_VERSION,owner_now=datetime.now(ZoneInfo('Asia/Karachi')).isoformat(),owner_today=school_today(),previous_month=(g.owner_start-timedelta(days=1)).strftime('%Y-%m'),next_month=(g.owner_start+timedelta(days=32)).replace(day=1).strftime('%Y-%m'),owner_name=(g.school_identity or {}).get('name','Your school'))
    def people(active=False):
        q=db.session.query(Student,D).outerjoin(D,D.student_id==Student.id)
        if active:q=q.filter(Student.status=='Active')
        if g.owner_campus:q=q.filter(D.data['campus'].as_string()==g.owner_campus)
        return q.all()
    def employees():
        q=db.session.query(Employee,E).outerjoin(E,E.employee_id==Employee.id)
        if g.owner_campus:q=q.filter(E.data['campus'].as_string()==g.owner_campus)
        return q.all()
    def workflows():
        ids={str(s.id) for s,_ in people()};eids={str(e.id) for e,_ in employees()}
        rows=ops['workflow'].query.filter(ops['workflow'].kind.in_(['queries','salary-plans','increments','advances','leave-approvals','staff-payment-approval','complaints','suggestions','complaints-suggestions'])).order_by(ops['workflow'].id.desc()).all()
        if g.owner_campus:rows=[w for w in rows if w.data.get('campus')==g.owner_campus or g.owner_campus in w.data.get('campuses',[]) or str(w.data.get('employee_id','')) in eids or str(w.data.get('student_id','')) in ids]
        return rows
    def summaries(keys=None, *, schedule_period=None, schedule_class=''):
        selected=set(keys or KEYS)
        config=db.session.get(app.extensions['general_tools_models']['policy'],1)
        result=build_widgets(app,db,Student,Employee,selected,g.owner_start,g.owner_end,school_today(),app.extensions['general_tools_helpers']['releases'](),config.data.get('tuition_head','') if config else '',campus=g.owner_campus,
                             schedule_period=schedule_period,schedule_class=schedule_class)
        if selected & {'complaints','complaints-chart'}:
            F=app.extensions['general_feedback_model'];q=F.query.filter_by(institute_scope=g.school_identity['scope'])
            if g.owner_campus:q=q.filter_by(campus=g.owner_campus)
            feedback=q.all()
            if 'complaints' in result:
                s=result['complaints'];s['value']+=sum(r.status=='Open' for r in feedback);s['rows'] += [['F-'+str(r.id),r.kind,r.status,r.message] for r in feedback]
                s['unit']='open feedback records';s['note']='Saved school feedback submissions and legacy complaint workflows. F- IDs identify feedback submissions.'
            if 'complaints-chart' in result:
                s=result['complaints-chart'];months=dict(s['chart'])
                for r in feedback:
                    month=r.created_at.strftime('%Y-%m')
                    if month in months and r.created_at.date()<=school_today():months[month]+=1
                s.update(value=sum(months.values()),rows=[[k,v] for k,v in months.items()],chart=list(months.items()),note='Actual creation months of school feedback submissions and legacy workflows.')
        for key,s in result.items():
            _, group, label = next(row for row in REPORT_CATALOG if row[0] == key)
            s.update(key=key,label=OWNER_REPORT_LABELS.get(key,label),group=group,chips=[])
            s['display']=cents(s['value']) if s['unit']=='money' else (str(s['value'])+'%' if s['unit']=='percent' and s['value'] is not None else f"{s['value']:,}" if isinstance(s['value'],(int,float)) else 'Not available')
            s['preview_chart']=s['chart'][:12]
        # Explicit denominators: unmarked records are never counted as absent.
        if 'attendance-donut' in result:
            s=result['attendance-donut'];counts=dict(s['chart']);marked=sum(v for k,v in counts.items() if k not in ('Unmarked','Off Day'));present=counts.get('Present',0)+counts.get('Late',0)
            percent=round(100*present/marked,1) if marked else None
            s.update(percent=percent,display=str(percent)+'%' if percent is not None else 'Not marked',unit='present + late / marked',chips=[(k,v) for k,v in counts.items()],marked=marked)
        if 'fee-collection' in result:
            rows=result['fee-collection']['rows'];due=sum(round(float(r[4].replace(',',''))*100)-round(float(r[6].replace(',',''))*100) for r in rows);remaining=sum(round(float(r[7].replace(',',''))*100) for r in rows)
            s=result['fee-collection'];s.update(percent=round(100*s['value']/due,1) if due else None,chips=[('Net payable',cents(due)),('Outstanding',cents(remaining)),('Challans',len(rows))])
        for key in ('new-admissions','inactive-students'):
            if key in result:result[key]['chips']=[('This month',dict(result[key]['chart']).get(school_today().strftime('%Y-%m'),0)),('12 months',result[key]['value'])]
        if 'admission-queries' in result:
            s=result['admission-queries'];open_rows=[r for r in s['rows'] if r[3] not in ('Voided','Converted','Closed')];s.update(value=len(open_rows),display=str(len(open_rows)),rows=open_rows,unit='open enquiries',note='Open enquiries exclude archived, converted and closed records.')
        for key in ('class-fees','strength-chart','class-results','month-results','performance-bands','staff-attendance','employee-status'):
            if key in result:result[key]['chips']=[(str(k),v) for k,v in result[key]['preview_chart'][:4]]
        if 'unpaid-challans' in result:
            rows=result['unpaid-challans']['rows'];result['unpaid-challans']['chips']=[('Partly paid',sum(float(r[5].replace(',',''))>0 for r in rows)),('Overdue',sum(r[3]<school_today().isoformat() for r in rows))]
        if 'sms' in result:
            jobs=app.extensions['sms_models']['job'];q=jobs.query
            if g.owner_campus:q=q.join(app.extensions['sms_models']['device'],jobs.device_id==app.extensions['sms_models']['device'].id).filter(app.extensions['sms_models']['device'].campus==g.owner_campus)
            counts=Counter(j.state for j in q.all());result['sms'].update(display=str(counts.get('sent',0)),unit='phone-submission results',chips=list(counts.items()),note='Sent means the school phone reported network submission. SIM balance and recipient delivery are not measured.')
        for key,group,label,tool,note in EXTRA_REPORTS:
            if keys is None or key in keys:result[key]=dict(key=key,group=group,label=label,display='',unit=note,chips=[],note=note)
        return result
    def finance():
        J=app.extensions['ledger_models']['journal'];L=app.extensions['ledger_models']['line'];month=g.owner_start
        previous=(month-timedelta(days=1)).replace(day=1);q=db.session.query(J.day,L.snapshot,L.debit,L.credit).join(L,L.journal_id==J.id).filter(or_((J.day>=previous)&(J.day<=g.owner_end),J.day==school_today()))
        if g.owner_campus:q=q.filter(J.campus==g.owner_campus)
        income=expense=prior=today_in=today_out=0;days=defaultdict(lambda:[0,0])
        for day,snapshot,debit,credit in q.all():
            typ=snapshot.get('account_class');amount=credit-debit if typ=='Income' else debit-credit if typ=='Expense' else 0
            if day==school_today():
                today_in+=amount if typ=='Income' else 0;today_out+=amount if typ=='Expense' else 0
            if previous<=day<month:prior+=amount if typ=='Income' else -amount if typ=='Expense' else 0
            if not month<=day<=g.owner_end:continue
            if typ=='Income':income+=amount;days[day][0]+=amount
            elif typ=='Expense':expense+=amount;days[day][1]+=amount
        def line(index):
            values=[days[month+timedelta(days=i)][index] for i in range((g.owner_end-month).days+1)];low=min(values+[0]);high=max(values+[1]);return ' '.join(f'{i*260/max(len(values)-1,1):.1f},{65-(v-low)*55/max(high-low,1):.1f}' for i,v in enumerate(values))
        return dict(income=income,expense=expense,net=income-expense,today_income=today_in,today_expense=today_out,previous=prior,change=round((income-expense-prior)/abs(prior)*100,1) if prior else None,income_line=line(0),expense_line=line(1))
    def approvals():
        rows=[]
        students=people();decisions={}
        for event in rm['event'].query.filter_by(owner_kind='student').filter(rm['event'].owner_id.in_([s.id for s,_ in students]),rm['event'].action.in_(['Admission allowed','Admission refused'])).order_by(rm['event'].id.desc()).all():decisions.setdefault(event.owner_id,event)
        for s,d in students:
            decision=decisions.get(s.id)
            state='Pending' if s.status=='Waiting' else 'Declined' if s.status in ('Refused','Rejected') else 'Approved' if decision and decision.action=='Admission allowed' else None
            if state:rows.append(dict(id='student:'+str(s.id),group='Students',kind='Admission Approval',label=s.name,state=state,url=link('owner_app.open_tool',key='admissions')))
        student_names={s.id:s.name for s,_ in students}
        for leave in app.extensions['general_leave_model'].query.filter_by(institute_scope=g.school_identity['scope']).all():
            if leave.student_id in student_names:rows.append(dict(id='student-leave:'+str(leave.id),group='Students',kind='Leaves',label=student_names[leave.student_id],state='Declined' if leave.status=='Rejected' else leave.status,url=link('owner_app.review_student_leave',leave_id=leave.id),leave=leave))
        names={str(e.id):e.name for e,_ in employees()}
        kinds={'salary-plans':'Salary Plan','increments':'Annual Increment','advances':'Advance Salary','leave-approvals':'Leaves','staff-payment-approval':'Fee Payment'}
        for row in workflows():
            if row.kind not in kinds:continue
            state='Declined' if row.status in ('Rejected','Declined') else row.status
            if state not in ('Pending','Approved','Declined'):continue
            rows.append(dict(id='workflow:'+str(row.id),group='Finance' if row.kind=='staff-payment-approval' else 'Employees',kind=kinds[row.kind],label=names.get(str(row.data.get('employee_id','')),'Request #'+str(row.id)),state=state,url=link('owner_app.open_tool',key='payments' if row.kind=='staff-payment-approval' else row.kind)))
        R=app.extensions['requisition_models']['request'];q=R.query
        if g.owner_campus:q=q.filter(R.campus==g.owner_campus)
        for row in q.order_by(R.id.desc()).all():
            if row.status in ('Awaiting approval','Approved','Rejected'):rows.append(dict(id='requisition:'+str(row.id),group='Finance',kind='Lab & Campus Requisitions',label=row.number,state={'Awaiting approval':'Pending','Rejected':'Declined'}.get(row.status,row.status),url=link('owner_app.open_tool',key='requisitions')))
        return rows
    def engagement():
        people_rows=people(True);families={d.family_id for _,d in people_rows if d and d.family_id};A=app.extensions['parent_models']['account'];accounts=A.query.filter(A.family_id.in_(families)).all() if families else []
        recent=sum(a.last_used>=time.time()-30*86400 for a in accounts);ever=sum(a.last_used>0 for a in accounts)
        C=app.extensions['message_models']['conversation'];M=app.extensions['message_models']['message'];Seen=app.extensions['message_models']['seen'];who='owner:'+str(session['owner_id']);q=C.query.filter(or_(C.first_actor==who,C.second_actor==who))
        if g.owner_campus:q=q.filter(C.campus==g.owner_campus)
        active_ids={s.id for s,_ in people_rows}
        conversations=[c for c in q.all() if not c.student_id or c.student_id in active_ids];seen={s.conversation_id:s.last_id for s in Seen.query.filter_by(actor=who).all()};unread=sum(m.actor!=who and not m.blocked and m.id>seen.get(m.conversation_id,0) for m in M.query.filter(M.conversation_id.in_([c.id for c in conversations])).all()) if conversations else 0
        P=app.extensions['ptm_models']['event'];events=P.query.filter(*([P.campus==g.owner_campus] if g.owner_campus else [])).count()
        return dict(families=len(families),recent=recent,ever=ever,never=len(families)-ever,percent=round(recent/len(families)*100) if families else None,chats=sum(c.status=='Open' for c in conversations),unread=unread,ptm=events)
    def render(view,**data):return render_template('owner_app.html',view=view,title='Owner App',**data)
    @bp.get('')
    def home():
        pref,_=preference();data=summaries();pending=sum(r['state']=='Pending' for r in approvals());finance_data=finance()
        today_staff=[e.id for e,_ in employees() if e.status=='Active'];marks=ops['daily'].query.filter_by(kind='staff',day=school_today()).filter(ops['daily'].person_id.in_(today_staff)).all();staff=Counter(r.status for r in marks)
        inv=app.extensions['client_subscription_models']['invoice'].query.filter_by(institute_id=session['institute_id']).order_by(app.extensions['client_subscription_models']['invoice'].month.desc()).first()
        return render('home',summaries=data,financial=finance_data,engagement=engagement(),pending=pending,staff=staff,staff_marked=len(marks),staff_unmarked=len(today_staff)-len(marks),invoice=inv)
    @bp.get('/reports')
    def reports():
        query = request.args.get('q', '').strip()[:120]
        category = request.args.get('category', '')
        category = category if category in REPORT_GROUPS else ''
        report_sections = defaultdict(list)
        for key, group, label in REPORT_CATALOG:
            titles = (label, OWNER_REPORT_LABELS.get(key, label))
            if (not category or category == group) and any(query.casefold() in title.casefold() for title in titles):
                report_sections[group].append(key)
        selected = [key for keys in report_sections.values() for key in keys]
        return render(
            'reports', summaries=summaries(selected) if selected else {},
            report_sections=report_sections, groups=REPORT_GROUPS, report_group=category, query=query,
        )
    def report_classes(campus, source=''):
        # Keep historical pupils in scope and recognize empty configured classes.
        q = db.session.query(Student.class_name).filter(Student.class_name!='')
        M = app.extensions['institute_setup_models']['mapping']
        configured = db.session.query(M.class_name).filter(M.active.is_(True))
        if campus:
            q = q.join(D,D.student_id==Student.id).filter(D.data['campus'].as_string()==campus)
            configured = configured.filter(M.campus==campus)
        labels = {row[0] for row in q.distinct()} | {row[0] for row in configured.distinct()}
        if source=='upcoming-exams':
            W=ops['workflow']
            saved=db.session.query(W.data['class_name'].as_string()).filter(W.kind=='date-sheets',W.status=='Active')
            if campus:
                saved=saved.filter(W.data['campus'].as_string()==campus)
            labels.update(label for label, in saved.distinct() if label)
        return labels

    @bp.route('/reports/ask', methods=['GET', 'POST'])
    def ask_reports():
        from owner_report_questions import (
            GUIDE_QUESTIONS, QUICK_QUESTIONS, REPORT_LINKS, SUMMARY_KEYS, answer_report, guide_answer,
            ambiguous_report_names, report_matches, report_name, report_selection, requested_report_period,
            spoken_report, detailed_report_url,
        )
        from whatsapp_reports import SUMMARIES, WEB_REPORTS, prefers_urdu
        from owner_report_questions import GUIDE_MARKERS
        from owner_report_intents import (
            ALIASES, BREAKDOWNS, CLASS_MARKERS, STATUS_WORDS, EXPENSE_TERMS, INCOME_TERMS,
            FEE_TERMS, Intent, has, mentioned_class, mentioned_label, resolve_intent,
            speech_is_roman_urdu, words, period_in, continuation, dataset_candidates,
            spoken_today_conflict, previous_topic_follow_up,
        )
        from owner_report_data import answer as data_answer
        from owner_report_periods import source_period, valid_report_period
        from owner_assistant import compound, clauses, guide_card, built_in_guides, semantic_dataset, library_actions, time_comparison
        from owner_student_fees import answer_student_fees, person_fee_question

        def existing_answer(key, summary, period, urdu, class_name=''):
            target = SUMMARIES[key][2] if summary else key
            if target=='upcoming-exams':
                widget=summaries([target],schedule_period=period,schedule_class=class_name)[target]
                heading='امتحانی شیڈول' if urdu else 'Exam schedule'
                dates=((str(period[0]) if period[0]==period[1] else
                        f'{period[0]} {"تا" if urdu else "to"} {period[1]}') if period else
                       ('آج سے آگے' if urdu else 'Today onward'))
                label=g.owner_campus or ('تمام کیمپس' if urdu else 'All campuses')
                widget['context']=' · '.join(x for x in (dates,label,class_name) if x)
                params=dict(class_name=class_name) if class_name else {}
                if period:
                    params.update(date_from=str(period[0]),date_to=str(period[1]))
                message=None
                if not widget['rows']:
                    message=('اس تاریخ اور انتخاب کے لیے کوئی پیپر ڈیٹ شیٹ میں درج نہیں ہے۔' if urdu else
                             'No papers are saved for these dates and filters.')
                if urdu:
                    widget.update(unit='طے شدہ پیپر',headers=['ڈیٹ شیٹ','کیمپس','جماعت','مضمون','تاریخ','وقت'],
                                  note='محفوظ ڈیٹ شیٹ کے مطابق؛ اس سے یہ تصدیق نہیں ہوتی کہ پیپر لیا گیا۔')
                return dict(urdu=urdu,title=heading,widget=widget,message=message,
                            url=link('owner_app.report',key=target,**params))
            widget = None
            month = g.owner_month
            if (not summary or key not in SUMMARY_KEYS) and target in KEYS and target not in WEB_REPORTS:
                period_widgets = {'income-expenses','daily-profit','class-results','month-results',
                                  'performance-bands','staff-attendance','sms'}
                old = (g.owner_month,g.owner_start,g.owner_end)
                try:
                    if period and target in period_widgets:
                        g.owner_start, g.owner_end = period
                    elif period:
                        g.owner_month = period[1].strftime('%Y-%m')
                        g.owner_start = period[1].replace(day=1)
                        month_end = calendar.monthrange(period[1].year, period[1].month)[1]
                        g.owner_end = min(date(period[1].year, period[1].month, month_end), today)
                    month=g.owner_month
                    widget = summaries([target])[target]
                    context_label = (f'{g.owner_start} to {g.owner_end}' if period and target in period_widgets
                                     else f'{g.owner_start:%B %Y}')
                    widget.update(context=f'{context_label} · {g.owner_campus or "All campuses"}')
                finally:
                    g.owner_month,g.owner_start,g.owner_end=old
            return answer_report(app,key,summary,period,urdu,g.owner_campus,widget_summary=widget,month=month)

        def selection_url(key, summary, period, urdu, **options):
            filters = dict(report=key, summary=int(summary), lang='ur' if urdu else 'en')
            if period:
                filters.update(date_from=period[0].isoformat(), date_to=period[1].isoformat())
            return link('owner_app.ask_reports', **filters, **options)

        # Cookie contains only allowlisted filters, never raw questions, names,
        # balances or rows. Signed-in school, user and campus form the boundary.
        scope = [g.school_identity['scope'], str(session['owner_id']), g.owner_campus]
        context_key = 'owner_report_context'
        saved = session.get(context_key) or {}
        previous = None
        today = school_today()
        if saved.get('scope') == scope and saved.get('key') in ALIASES.keys() | REPORT_LINKS.keys():
            bounds = None
            try:
                if saved.get('period'):
                    start, end = map(date.fromisoformat, saved['period'])
                    if not valid_report_period(saved['key'],(start,end),today):
                        raise ValueError()
                    bounds = (start,end)
                previous = Intent(saved['key'],bounds,saved.get('breakdown',''),saved.get('status',''),
                                  class_name=saved.get('class_name',''))
            except (KeyError, TypeError, ValueError):
                pass

        def remember(key, dates, campus, *, breakdown='', status='', class_name=''):
            session[context_key] = {
                'scope': [*scope[:2],campus], 'key':key,
                'period':[str(part) for part in dates] if dates else [],
                'breakdown':breakdown, 'status':status, 'class_name':class_name,
            }

        def start_again():
            session.pop(context_key, None)
            return redirect(link('owner_app.ask_reports'), code=303)

        def catalogue_answer(urdu):
            return dict(urdu=urdu, title='دستیاب رپورٹس' if urdu else 'Available reports',
                        catalogue=True, choices=[(report_name(key, urdu), selection_url(key, False, None, urdu))
                                                 for key in sorted(REPORT_LINKS, key=REPORT_LINKS.get)])

        question = ''
        answer = None
        if request.method == 'POST':
            if request.form.get('reset_report') == '1':
                return start_again()
            question = (request.form.get('example') or request.form.get('question', '')).strip()
            if not 1 <= len(question) <= 240:
                abort(422, 'Enter a report question of up to 240 characters.')
            urdu = prefers_urdu(question) or speech_is_roman_urdu(question)
            # Typed questions and dictated text use the same POST. Intercept
            # attempts to name an individual before generic report selection
            # can discard the name and show someone else's financial details.
            subject = person_fee_question(question,g.owner_campuses,clarify_reference=previous is None)
            if subject is not None:
                session.pop(context_key, None)
                answer = answer_student_fees(app, db, Student, subject, question, urdu, g.owner_campus,
                                             g.owner_campuses, report_classes, today, (g.owner_start, g.owner_end))
                return render('ask-reports',question=question,answer=answer,examples=QUICK_QUESTIONS,
                              guide_examples=GUIDE_QUESTIONS,has_report_context=False)
            key, summary, period = report_selection(question, today)
            # Keep English labels for mixed-language attendance measure words.
            if not prefers_urdu(question) and has(words(question), ('present', 'absent', 'late')):
                urdu = False
            question_words = words(question)
            topics=dataset_candidates(question)
            payment_scope=has(question_words,EXPENSE_PAYMENT_TERMS)
            finance_payment_scope = payment_scope and (
                key in ('expense-total','income-expense','fee-received')
                or has(question_words,EXPENSE_TERMS+INCOME_TERMS+FEE_TERMS)
            )
            safe_multi=not finance_payment_scope and not has(question_words,('campus','کیمپس',*CLASS_MARKERS,
                         'section','سیکشن','account','اکاؤنٹ','only','صرف','cash','نقد'))
            actions=[]
            if key!='catalogue' and safe_multi:
                actions=time_comparison(question,today=today) or compound(
                    app,question,today=today,selected_month=g.owner_start)
            if (not actions and not key and not topics and safe_multi and len(clauses(question))==1
                    and not spoken_report(question)):
                # Preserve curated help matches and known ambiguous report
                # names while using the full library for new phrasing.
                guide_query=has(question_words, GUIDE_MARKERS)
                if not guide_query and not ambiguous_report_names(question):
                    actions=library_actions(app,question,today=today)
            if actions:
                cards=[]
                report_actions=[a for a in actions if a.kind in ('dataset','report')]
                for action in actions:
                    if action.kind == 'dataset':
                        intent=Intent(action.key,action.period,action.breakdown,action.status)
                        cards.append(data_answer(app,db,Student,Employee,intent,urdu,g.owner_campus,today))
                    elif action.kind == 'report':
                        cards.append(existing_answer(action.key,False,action.period,urdu))
                    else:
                        card=guide_card(app,action.key,urdu)
                        if card:
                            cards.append(card)
                if len(report_actions)==1:
                    action=report_actions[0]
                    remember(action.key,action.period,g.owner_campus,breakdown=action.breakdown,status=action.status)
                elif len(report_actions)>1:
                    session.pop(context_key,None)
                if cards:
                    answer=cards[0] if len(cards)==1 else dict(
                        urdu=urdu,cards=cards,title='آپ کے سوال کی رپورٹس اور رہنمائی' if urdu else 'Answers from InstituteAxis')
                    if len(report_actions)>1:
                        answer['message']=(
                            'اگلے سوال میں بتائیں کہ ان میں سے کون سی رپورٹ مراد ہے۔' if urdu else
                            'For a follow-up, say which of these reports you mean.'
                        )
                    return render('ask-reports',question=question,answer=answer,examples=QUICK_QUESTIONS,
                                  guide_examples=GUIDE_QUESTIONS,has_report_context=(
                                      len(report_actions)==1 or bool(previous and not report_actions)))
            if len(clauses(question))>1 and key!='catalogue':
                if finance_payment_scope:
                    session.pop(context_key,None)
                    previous = None
                answer=dict(urdu=urdu,message=(
                    'اس سوال کے تمام حصوں کو قابلِ اعتماد رپورٹ سے نہیں ملا سکا۔ براہِ کرم حصے الگ الگ پوچھیں۔' if urdu else
                    'I could not match every part to a reliable report. Please ask the parts separately.'
                ))
                return render('ask-reports',question=question,answer=answer,examples=QUICK_QUESTIONS,
                              guide_examples=GUIDE_QUESTIONS,has_report_context=bool(previous))
            if not has(question_words, GUIDE_MARKERS) and not key and len(topics)>1:
                session.pop(context_key,None)
                answer=dict(urdu=urdu,message=(
                    'سوال میں ایک سے زیادہ رپورٹیں بنتی ہیں۔ بتائیں کون سی رقم یا رپورٹ چاہیے، یا سوال الگ الگ پوچھیں۔' if urdu else
                    'This could mean more than one report. Name the figure you want, or ask for the reports separately.'
                ))
                return render('ask-reports',question=question,answer=answer,examples=QUICK_QUESTIONS,
                              guide_examples=GUIDE_QUESTIONS,has_report_context=False)
            if not has(question_words, GUIDE_MARKERS) and key != 'catalogue':
                effective_campus = g.owner_campus
                scoped, typed_campus = mentioned_label(question, ('campus','کیمپس'), g.owner_campuses)
                if has(question_words, ('all campuses','تمام کیمپس','sab campus','saare campus')):
                    effective_campus = ''
                elif typed_campus is not None:
                    effective_campus = typed_campus
                if effective_campus != g.owner_campus:
                    previous = None  # Never carry filters from another campus.
                if payment_scope and typed_campus:
                    # A validated campus name is not a payment method (e.g.
                    # "River Bank campus"), but keep any separate qualifier.
                    qualifier_text = question_words
                    for marker in ('campus','کیمپس'):
                        for phrase in (f'{typed_campus} {marker}',f'{marker} {typed_campus}'):
                            qualifier_text = re.sub(r'(?<!\S)'+re.escape(words(phrase))+r'(?!\S)',
                                                    ' ',qualifier_text)
                    payment_scope = has(words(qualifier_text),EXPENSE_PAYMENT_TERMS)
                known = spoken_report(question)
                if known and not summary:
                    key = known
                intent = None if known and not summary else resolve_intent(
                    question,today,previous,semantic_dataset(question) or key,g.owner_start)
                if intent and scoped and typed_campus is None and not has(
                    question_words, ('all campuses','تمام کیمپس','sab campus','saare campus')
                ):
                    answer = dict(urdu=urdu,message=(
                        'اوپر سے درست کیمپس منتخب کریں، یا کیمپس کا پورا محفوظ نام لکھیں۔' if urdu else
                        'Select a campus above or use its exact registered name.'
                    ))
                class_capable = intent and intent.key in ('fee-received','fee-due','admissions-count','student-attendance')
                class_name = ''
                if class_capable and answer is None:
                    typed_class = has(question_words, CLASS_MARKERS)
                    if typed_class and not has(question_words, ('by class','class wise','کلاس وار','جماعت وار')):
                        class_name = mentioned_class(question,report_classes(effective_campus))
                        if not class_name:
                            answer = dict(urdu=urdu,message=(
                                'کلاس کا پورا محفوظ نام لکھیں۔' if urdu else 'Use the class name as saved in InstituteAxis.'
                            ))
                    elif previous and previous.key==intent.key and continuation(
                        question,period_in(question,today)[0],intent.breakdown
                    ):
                        class_name = previous.class_name
                # Do not display a wider monetary result for a narrower
                # request we cannot interpret reliably.
                if intent and answer is None and intent.key in ('expense-total','income-expense') and payment_scope:
                    session.pop(context_key,None)
                    previous = None  # A follow-up must not revive an unfiltered total.
                    answer = dict(urdu=urdu,message=(
                        'ادائیگی کے طریقے کے حساب سے اخراجات کی الگ رقم نہیں نکال سکتا۔ کل خرچ کے لیے ادائیگی کا طریقہ بتائے بغیر پوچھیں۔' if urdu else
                        'I can’t separate expenses by payment method. For total expenses, ask without specifying a payment method.'
                    ))
                if intent and answer is None and (
                    re.search(r'\b(?:section|سیکشن)\s+[\w]+',question_words)
                    or intent.key == 'fee-received' and payment_scope
                    or intent.key in ('expense-total','income-expense') and (
                        has(question_words, CLASS_MARKERS+('account','اکاؤنٹ','category','مد','قسم','account wise'))
                    )
                ):
                    session.pop(context_key,None)
                    previous = None
                    answer = dict(urdu=urdu,message=(
                        'یہ اضافی فلٹر اسی وقت قابلِ اعتماد ہے جب اسے تفصیلی رپورٹ میں منتخب کیا جائے۔' if urdu else
                        'Choose that section or receiving account in the detailed report so the numbers are not widened.'
                    ))
                    if intent.period and (intent.key in SUMMARIES or intent.key == 'expense-total'):
                        target='finance-daily-profit' if intent.key == 'expense-total' else SUMMARIES[intent.key][2]
                        answer['url'] = detailed_report_url(app,target,intent.period,effective_campus)
                if intent and answer is None:
                    if intent.period:
                        remember(intent.key,intent.period,effective_campus,breakdown=intent.breakdown,
                                 status=intent.status,class_name=class_name or '')
                        return redirect(selection_url(
                            intent.key, True, intent.period, urdu, direct=1, breakdown=intent.breakdown,
                            attendance_status=intent.status, following=int(intent.used_context),
                            campus=effective_campus, **({'class_name':class_name} if class_name else {}),
                        ),code=303)
                    answer = data_answer(app,db,Student,Employee,intent,urdu,g.owner_campus,today)
                    if spoken_today_conflict(question,today):
                        answer['message']=(
                            f'بولے ہوئے سوال میں آج اور ایک مختلف تاریخ دونوں آئی ہیں۔ آخری تاریخ واضح کریں؛ آج {today} ہے۔'
                            if urdu else f'The question mentions today and a different date. Which end date did you mean? Today is {today}.'
                        )
                supplied, when = period_in(question,today)
                named_report = known if known and not summary else ''
                if (not named_report and not key and previous and previous.key not in ALIASES
                    and supplied and previous_topic_follow_up(question,supplied,'')):
                    named_report = previous.key
                if answer is None and named_report:
                    supplied, when=source_period(named_report,question,today)
                    named_class=''
                    if named_report=='upcoming-exams':
                        if has(question_words,('section','سیکشن','academic session','تعلیمی سیشن')):
                            answer=dict(urdu=urdu,message=(
                                'اس جواب میں سیکشن یا سیشن الگ نہیں کر سکتا۔ صحیح حد کے لیے متعلقہ ڈیٹ شیٹ دیکھیں۔' if urdu else
                                'This answer cannot narrow by section or session. Check the relevant Date Sheet.'
                            ))
                        elif has(question_words,CLASS_MARKERS):
                            named_class=mentioned_class(question,report_classes(effective_campus,named_report))
                            if not named_class:
                                answer=dict(urdu=urdu,message=(
                                    'جماعت کا وہی نام بتائیں جو اس کیمپس میں محفوظ ہے۔' if urdu else
                                    'Use the class name saved for this campus.'
                                ))
                        elif previous and previous.key==named_report and known!=named_report:
                            named_class=previous.class_name
                    if answer is None:
                        if scoped and typed_campus is None and not has(
                            question_words, ('all campuses','تمام کیمپس','sab campus','saare campus')
                        ):
                            answer = dict(urdu=urdu,message=(
                                'درست کیمپس منتخب کریں۔' if urdu else 'Select an exact campus before running this report.'
                            ))
                        elif supplied and when is None:
                            answer = dict(urdu=urdu,message=(
                                'درست تاریخ یا تاریخوں کی واضح مدت لکھیں۔' if urdu else 'Enter a valid date or explicit date range.'
                            ))
                        else:
                            remember(named_report,when,effective_campus,class_name=named_class)
                            return redirect(selection_url(named_report,False,when,urdu,campus=effective_campus,
                                                          **({'class_name':named_class} if named_class else {})),code=303)
            matches = ambiguous_report_names(question) if not summary else []
            if answer is None and (matches or not key or key == 'catalogue'):
                matches = matches or report_matches(question)
                if matches:
                    # A single fuzzy result is still not confirmation that the
                    # user meant that report. Present it as a choice.
                    period = requested_report_period(question, today)
                    answer = dict(urdu=urdu, title='رپورٹ منتخب کریں' if urdu else 'Choose a matching report',
                                  choices=[(report_name(item, urdu), selection_url(item, False, period, urdu))
                                           for item in matches])
            if answer is None:
                if key and key != 'catalogue' and (period or not summary or key not in SUMMARY_KEYS):
                    if not period and (not summary or key not in SUMMARY_KEYS):
                        period = requested_report_period(question, today)
                    remember(SUMMARIES[key][2] if summary and key not in ALIASES else key,period,g.owner_campus)
                    return redirect(selection_url(key, summary, period, urdu), code=303)
                if key == 'catalogue':
                    answer = catalogue_answer(urdu)
                elif key:
                    answer = answer_report(app, key, summary, period, urdu, g.owner_campus)
                elif not has(question_words, GUIDE_MARKERS) and (period_in(question,today)[0] or has(
                    question_words,('report','reports','رپورٹ','رپورٹس','how much','how many','کتنا','کتنی','کتنے')
                )):
                    session.pop(context_key,None)
                    previous = None
                    answer = dict(urdu=urdu, message=(
                        'اس سوال کو کسی تصدیق شدہ رپورٹ سے نہیں ملا سکا۔ رپورٹ کا نام یا مطلوبہ رقم، جماعت یا کیمپس واضح کریں۔'
                        if urdu else
                        'I could not match this to a reliable report. Name the report or clarify the figure, class or campus you need.'
                    ))
                else:
                    answer = built_in_guides(app,question,urdu) or guide_answer(app,question,urdu)
        elif (key := request.args.get('report')):
            summary = request.args.get('summary') == '1'
            if key not in (SUMMARIES.keys() | ALIASES.keys() if summary else REPORT_LINKS):
                abort(404)
            period = report_period(today,source=key if not summary else '')
            if request.args.get('direct') == '1' or (summary and key in ALIASES and key not in SUMMARIES):
                if not summary or key not in ALIASES:
                    abort(404)
                breakdown = request.args.get('breakdown','')
                status = request.args.get('attendance_status','')
                if (breakdown and breakdown not in BREAKDOWNS[key]) or (
                    status and (status not in STATUS_WORDS or not key.endswith('-attendance'))
                ):
                    abort(422, 'Choose a valid report breakdown.')
                class_name = request.args.get('class_name','')
                if class_name and (len(class_name)>160 or key not in (
                    'fee-received','fee-due','admissions-count','student-attendance',
                )):
                    abort(422, 'Choose a valid report class.')
                if class_name and class_name not in report_classes(g.owner_campus):
                    abort(404,'Class not found in this school and campus.')
                intent = Intent(key,period,breakdown,status,request.args.get('following')=='1',class_name)
                page = request.args.get('page','1')
                if not re.fullmatch(r'[1-9][0-9]{0,3}',page):
                    abort(422,'Choose a valid report page.')
                page = int(page)
                urdu = request.args.get('lang')=='ur'
                answer = data_answer(app,db,Student,Employee,intent,urdu,g.owner_campus,today,page=page)
                if answer.get('table_total',0):
                    from owner_report_data import LIMIT
                    paging = dict(direct=1,breakdown=breakdown,attendance_status=status,
                                  following=int(intent.used_context),**({'class_name':class_name} if class_name else {}))
                    if (page-1)*LIMIT >= answer['table_total']:
                        abort(404,'No report rows on this page.')
                    answer['offset']=(page-1)*LIMIT
                    if page>1:
                        answer['previous_page']=selection_url(key,True,period,urdu,page=page-1,**paging)
                    if page*LIMIT<answer['table_total']:
                        answer['next_page']=selection_url(key,True,period,urdu,page=page+1,**paging)
                return render('ask-reports',question='',answer=answer,examples=QUICK_QUESTIONS,
                              guide_examples=GUIDE_QUESTIONS, has_report_context=bool(previous))
            report_class=request.args.get('class_name','') if key=='upcoming-exams' else ''
            if report_class and (len(report_class)>160 or report_class not in report_classes(g.owner_campus,key)):
                abort(404,'Class not found in this school and campus.')
            answer = existing_answer(key,summary,period,request.args.get('lang')=='ur',class_name=report_class)
        elif request.args.get('catalogue') == '1':
            answer = catalogue_answer(request.args.get('lang') == 'ur')
        return render('ask-reports', question=question, answer=answer, examples=QUICK_QUESTIONS,
                      guide_examples=GUIDE_QUESTIONS, has_report_context=bool(previous))

    def report_period(today,source=''):
        from owner_report_periods import valid_report_period
        values = [request.args.get(name, '') for name in ('date_from', 'date_to')]
        if not any(values):
            return None
        try:
            if not all(re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value) for value in values):
                raise ValueError()
            start, end = map(date.fromisoformat, values)
            if not valid_report_period(source,(start,end),today):
                raise ValueError()
            return start, end
        except ValueError:
            abort(422, 'Choose a valid report period.')

    @bp.get('/whatsapp-report/<key>')
    def whatsapp_report(key):
        from whatsapp_reports import report_target
        period=report_period(school_today())
        target=report_target(app,key,period)
        if not target:
            abort(404)
        return redirect(target)

    @bp.get('/report/<key>')
    def report(key):
        if key not in REPORT_KEYS:abort(404)
        extra=next((r for r in EXTRA_REPORTS if r[0]==key),None)
        if extra:return redirect(link('owner_app.open_tool',key=extra[3]))
        filters={}
        if key=='upcoming-exams':
            selected=report_period(school_today(),source=key)
            class_name=request.args.get('class_name','')
            if class_name and (len(class_name)>160 or class_name not in report_classes(g.owner_campus,key)):
                abort(404,'Class not found in this school and campus.')
            if class_name:
                filters['class_name']=class_name
            if selected:
                filters.update(date_from=str(selected[0]),date_to=str(selected[1]))
            summary=summaries([key],schedule_period=selected,schedule_class=class_name)[key]
            label=' to '.join(dict.fromkeys(map(str,selected))) if selected else 'Today onward'
            summary['context']=' · '.join(x for x in (label,g.owner_campus or 'All campuses',class_name) if x)
            summary['label']='Exam schedule'
        else:
            summary=summaries([key])[key]
        try:page=max(1,int(request.args.get('page','1')))
        except ValueError:abort(422)
        total=len(summary['rows']);page=min(page,max(1,(total+24)//25));rows=summary['rows'][(page-1)*25:page*25]
        return render('report',summary=summary,rows=rows,page=page,total=total,report_filters=filters)
    @bp.get('/approvals')
    def approval_list():
        group=request.args.get('group','All');state=request.args.get('state','Pending')
        if group not in ('All','Students','Employees','Finance') or state not in ('Pending','Approved','Declined'):abort(422)
        all_rows=approvals();rows=[r for r in all_rows if (group=='All' or r['group']==group) and r['state']==state]
        return render('approvals',rows=rows,all_rows=all_rows,group=group,state=state)
    @bp.route('/approvals/student-leave/<int:leave_id>',methods=['GET','POST'])
    def review_student_leave(leave_id):
        Leave=app.extensions['general_leave_model']
        row=Leave.query.filter_by(id=leave_id,institute_scope=g.school_identity['scope']).populate_existing().first_or_404()
        student=db.get_or_404(Student,row.student_id)
        detail=D.query.filter_by(student_id=student.id).first()
        data=detail.data if detail else {}
        if g.owner_campus and data.get('campus')!=g.owner_campus:abort(404)
        if request.method=='POST':
            decision=request.form.get('decision','')
            comment=request.form.get('comment','').strip()
            if decision not in ('Approved','Rejected') or len(comment)>2000:abort(422,'Choose a valid decision and comment.')
            # POST protection already holds the tenant write gate.
            if row.status!='Pending':abort(409,'This leave request has already been decided.')
            row.status=decision;row.comment=comment
            db.session.add(ops['audit'](action='Decide student leave',data=dict(leave_id=row.id,student_id=student.id,campus=data.get('campus',''),decision=decision)))
            db.session.commit()
            return redirect(link('owner_app.review_student_leave',leave_id=row.id,saved=1))
        return render('leave-review',leave=row,student=student,student_data=data,saved=request.args.get('saved')=='1')
    def feedback_counts():
        F=app.extensions['general_feedback_model'];q=F.query.filter_by(institute_scope=g.school_identity['scope'])
        if g.owner_campus:q=q.filter_by(campus=g.owner_campus)
        rows=q.all()
        return {kind:dict(total=sum(r.kind==kind for r in rows),open=sum(r.kind==kind and r.status=='Open' for r in rows),done=sum(r.kind==kind and r.status!='Open' for r in rows)) for kind in ('complaint','suggestion')}
    @bp.get('/connect')
    def connect():return render('connect',engagement=engagement(),feedback=feedback_counts(),summaries=summaries(['complaints','complaints-chart','sms']))
    def notification_events():
        events=[dict(e) for e in app.extensions['notice_events']()]
        for event in events:
            tool=next((tool for prefix,tool in [('message:','messages'),('support:','support'),('payment:','payments')] if event['key'].startswith(prefix)),None)
            if tool=='support':
                event['url']=link('owner_app.open_tool',key=tool,ticket=event['key'].split(':',1)[1])
            elif tool:
                event['url']=link('owner_app.open_tool',key=tool)
        for row in approvals():
            if row['id'].startswith('student-leave:') and row['state']=='Pending':
                events.insert(0,dict(key=row['id'],revision='pending',title='Student leave request',detail=row['label']+' · Awaiting approval',url=row['url']))
        holidays=app.extensions['holiday_calendar_helpers']['rows']();sh=app.extensions['school_settings_helpers'];settings=sh['config']('attendance-alerts')
        for kind,rows in [('student',people(True)),('staff',[(e,d) for e,d in employees() if e.status=='Active'])]:
            if settings.get(kind+'_enabled') is False:continue
            rows=[(r,d) for r,d in rows if not sh['shift'](kind,r,d.data if d else {},school_today()).get('off') and not any(h.scope in ('',(d.data if d else {}).get('campus','')) and (h.data['date'][5:]==school_today().strftime('%m-%d') if h.data.get('repeats') else h.data['date']==school_today().isoformat()) for h in holidays)]
            ids={r.id for r,_ in rows};marked={r.person_id for r in ops['daily'].query.filter_by(kind=kind,day=school_today()).filter(ops['daily'].person_id.in_(ids)).all()};missing=sorted(ids-marked)
            if missing:
                key='owner-attendance:'+kind+':'+hashlib.sha256(g.owner_campus.encode()).hexdigest()[:12]
                revision=hashlib.sha256((str(school_today())+':'+','.join(map(str,missing))).encode()).hexdigest()
                events.insert(0,dict(key=key,revision=revision,title=('Student' if kind=='student' else 'Employee')+' attendance not marked',detail=str(len(missing))+' active records have no saved attendance for '+str(school_today())+' · '+(g.owner_campus or 'All campuses'),url=link('owner_app.report',key='attendance-donut' if kind=='student' else 'staff-attendance')))
        I=app.extensions['client_subscription_models']['invoice'];invoice=I.query.filter_by(institute_id=session['institute_id']).order_by(I.month.desc()).first()
        if invoice:
            events.insert(0,dict(key='owner-subscription:'+invoice.month,revision=str(invoice.paid)+':'+str(invoice.discount)+':'+str(invoice.amount),title='InstituteAxis Subscription',detail=invoice.month+' · '+('Invoice paid' if invoice.remaining==0 else cents(invoice.remaining)+' outstanding'),url=link('owner_app.open_tool',key='subscription')))
        events=events[:40];State=app.extensions['notice_model'];who='owner:'+str(session['owner_id']);states={r.source:r.revision for r in State.query.filter_by(actor=who).filter(State.source.in_([e['key'] for e in events])).all()}
        for event in events:event['read']=states.get(event['key'])==event['revision']
        return events
    @bp.post('/notifications/read')
    def read_notifications():
        try:items=json.loads(request.form.get('items','[]'))
        except ValueError:abort(422)
        if not isinstance(items,list) or len(items)>40 or any(not isinstance(i,dict) for i in items):abort(422)
        State=app.extensions['notice_model'];who='owner:'+str(session['owner_id'])
        for event in notification_events():
            if not any(i.get('key')==event['key'] and i.get('revision')==event['revision'] for i in items):continue
            row=db.session.get(State,(who,event['key']))
            if row:row.revision=event['revision'];row.read_at=time.time()
            else:db.session.add(State(actor=who,source=event['key'],revision=event['revision']))
        db.session.commit();return '',204
    @bp.get('/notification-feed')
    def native_notification_feed():
        from mobile_notices import feed
        # Native owner notices use the whole authorised institute, not the last
        # viewed campus, and retain the existing report and approval policies.
        g.owner_campus=''
        events=notification_events()
        reports=[e for e in app.extensions['notice_events']() if e['key'].startswith('auto-report:')]
        others=[e for e in events if not e['key'].startswith('auto-report:')]
        return feed('owner',g.school_identity['scope'],session['owner_id'],reports+others)
    @bp.get('/notifications')
    def notifications():return render('notifications',events=notification_events(),reminders=[r for r in preference()[0]['reminders'] if not r.get('done') and r['due']<=school_today().isoformat()])
    @bp.get('/activity')
    def activity():
        A=ops['audit'];q=A.query
        if g.owner_campus:q=q.filter(A.data['campus'].as_string()==g.owner_campus)
        try:page=max(1,int(request.args.get('page',1)))
        except ValueError:abort(422)
        return render('activity',rows=q.order_by(A.id.desc()).limit(50).offset((page-1)*50).all(),page=page)
    @bp.get('/profile')
    def profile():return render('profile')
    @bp.get('/widgets')
    def widgets():return render('widgets',catalog=WIDGETS)
    @bp.get('/reminders')
    def reminders():return render('reminders')
    @bp.post('/preferences')
    def save_preferences():
        value,row=preference()
        if request.form.get('version')!=str(row.version if row else 0):abort(409,'Your dashboard changed. Reload first.')
        action=request.form.get('action');key=request.form.get('key','')
        if action in ('pin','favourite'):
            if key not in REPORT_KEYS:abort(422)
            field='pinned' if action=='pin' else 'favourites';items=list(value[field]);items.remove(key) if key in items else items.append(key);value[field]=items
        elif action=='widgets':
            items=request.form.getlist('widgets')
            if len(items)!=len(set(items)) or any(k not in KEYS for k in items):abort(422)
            value['widgets']=items
        elif action=='campus':
            session['owner_app_campus']=g.owner_campus;return redirect(link())
        elif action=='reminder':
            text=request.form.get('text','').strip();due=request.form.get('due','')
            try:date.fromisoformat(due)
            except ValueError:abort(422)
            if not 1<=len(text)<=300 or len(value['reminders'])>=100:abort(422)
            value['reminders']=[*value['reminders'],dict(id=secrets.token_urlsafe(12),text=text,due=due,done=False)]
        elif action=='done':
            items=[dict(r) for r in value['reminders']]
            item=next((r for r in items if r['id']==key),None)
            if not item:abort(404)
            item['done']=not item['done'];value['reminders']=items
        else:abort(422)
        if row:row.data=value
        else:db.session.add(Preference(actor='owner:'+str(session['owner_id']),data=value))
        db.session.add(ops['audit'](action='Update owner app preferences',data=dict(owner_id=session['owner_id'],action=action,key=key)));db.session.commit()
        target={'pin':'owner_app.reports','favourite':'owner_app.reports','widgets':'owner_app.home','reminder':'owner_app.reminders','done':'owner_app.reminders'}[action]
        if action in ('pin', 'favourite'):
            category = request.form.get('report_category', '')
            return redirect(link(target, category=category if category in REPORT_GROUPS else None,
                                 q=request.form.get('report_query', '').strip()[:120] or None))
        return redirect(link(target))
    @bp.get('/open/<key>')
    def open_tool(key):
        if key not in TOOLS:abort(404)
        title,path=TOOLS[key]
        ticket=request.args.get('ticket')
        if key=='support' and ticket:
            if not re.fullmatch(r'[A-Za-z0-9_-]{43}',ticket):
                abort(404)
            path=url_for('support.thread',tid=ticket)
        if key=='admission-queries' and (sid:=request.args.get('sid')):
            if not re.fullmatch(r'[1-9][0-9]{0,9}',sid):
                abort(404)
            path=url_for('ops.register',kind='queries',sid=sid)
        separator='&' if '?' in path else '?'
        target=path+separator+'owner_embed=1&from='+g.owner_start.isoformat()+'&to='+g.owner_end.isoformat()+'&month='+g.owner_month+('&campus='+quote(g.owner_campus,safe='') if g.owner_campus else '')
        return render('tool',tool_title=title,tool_url=target)
    app.extensions['owner_app_helpers']=dict(home=lambda:url_for('owner_app.home'),summaries=summaries)
    app.register_blueprint(bp)
