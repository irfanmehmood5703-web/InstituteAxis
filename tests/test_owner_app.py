"""Real private-school Owner app: campus totals, permissions and saved preferences."""
import os,tempfile,unittest,secrets,json
from datetime import date
from contextlib import contextmanager
from decimal import Decimal
from flask import g,template_rendered
from werkzeug.datastructures import MultiDict
os.environ['DATABASE_URL']='sqlite:///:memory:'
from app import app,db,Student,Employee
from owner_app import TOOLS,REPORT_KEYS
from school_clock import school_today

PASSWORD='Fictional-owner-2026-password'

class ReportMoneyTests(unittest.TestCase):
    def test_formats_postgres_paisa_exactly(self):
        from whatsapp_reports import pkr
        self.assertEqual(pkr(Decimal('0'), False),'PKR 0.00')
        self.assertEqual(pkr(Decimal('-105.0'), True),'-1.05 روپے')
        self.assertEqual(pkr(Decimal('9007199254740993'), False),'PKR 90,071,992,547,409.93')
        with self.assertRaises(ValueError):
            pkr(Decimal('100.5'), False)

class OwnerAppTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old={k:app.config.get(k) for k in ('TESTING','SECRET_KEY','IDENTITY_ENFORCE_IN_TESTS','INSTITUTE_DATABASE_DIR')}
        app.config.update(TESTING=True,SECRET_KEY='owner-app-fictional',IDENTITY_ENFORCE_IN_TESTS=True,INSTITUTE_DATABASE_DIR=self.tmp.name)
        self.ctx=app.app_context();self.ctx.push();db.drop_all();db.create_all();self.rm=app.extensions['record_models'];self.ops=app.extensions['ops_models'];self.today=school_today()
        self.schools=[]
        for code in ('OWNER-A','OWNER-B'):
            row=app.extensions['identity_helpers']['provision'](code,'Fictional '+code,'owner@example.invalid',PASSWORD);self.schools.append((row.id,row.storage_key,code));self.seed(row.id,code)
        self.c=self.login()
    def tearDown(self):db.session.remove();db.drop_all();self.ctx.pop();app.config.update(self.old);self.tmp.cleanup()
    @contextmanager
    def tenant(self,i=0):
        with app.test_request_context('/'):
            g.institute_engine=app.extensions['identity_helpers']['engine'](self.schools[i][0])
            yield
            db.session.remove()
    def seed(self,i,code):
        with app.test_request_context('/'):
            g.institute_engine=app.extensions['identity_helpers']['engine'](i)
            for campus in ('North','South'):db.session.add(self.rm['settings'](category='campus',value=campus,class_name=''))
            for n,(campus,status) in enumerate([('North','Active'),('North','Active'),('North','Waiting'),('South','Active')],1):
                s=Student(admission_no='QA-'+str(n),name=code+' pupil '+str(n),class_name='One',status=status);db.session.add(s);db.session.flush();db.session.add(self.rm['student'](student_id=s.id,data=dict(campus=campus,admission_date=str(self.today))))
            for i,campus in enumerate(('North','South'),1):
                e=Employee(employee_no='QA-'+str(i),name=code+' employee '+str(i),role='Teaching',status='Active');db.session.add(e);db.session.flush();db.session.add(self.rm['employee'](employee_id=e.id,data=dict(campus=campus)))
            db.session.flush()
            db.session.add(self.ops['daily'](kind='student',person_id=1,day=self.today,status='Present'));db.session.add(self.ops['daily'](kind='student',person_id=4,day=self.today,status='Absent'))
            db.session.add(self.ops['daily'](kind='staff',person_id=1,day=self.today,status='Present'))
            for sid,amount,paid in [(1,350000,100025),(4,500000,200000)]:
                bill=self.ops['bill'](student_id=sid,month=self.today.strftime('%Y-%m'),due=self.today,lines=[dict(particular='Tuition',amount=amount)],paid=paid);db.session.add(bill);db.session.flush()
                db.session.add(self.ops['receipt'](token=secrets.token_urlsafe(20),bill_id=bill.id,student_id=sid,day=self.today,amount=paid,discount=0,account='Cash'))
                db.session.add(self.ops['receipt'](token=secrets.token_urlsafe(20),bill_id=bill.id,student_id=sid,day=self.today,amount=999999,discount=0,account='Cash',voided=True))
            W=self.ops['workflow'];db.session.add(W(kind='salary-plans',status='Pending',data=dict(employee_id='1')));db.session.add(W(kind='salary-plans',status='Approved',data=dict(employee_id='2')))
            F=app.extensions['general_feedback_model'];db.session.add(F(institute_scope=self.schools[-1][1],kind='complaint',category='Academic',submitted_by='Fictional parent',campus='North',message=code+' feedback'))
            db.session.commit();db.session.remove()
    def login(self,index=0,bound=True):
        c=app.test_client();iid,scope,code=self.schools[index]
        c.get('/mobile/owner?school='+code+'&scope='+scope if bound else '/auth/institute')
        with c.session_transaction() as s:csrf=s['record_csrf']
        if not bound:c.post('/auth/institute',data=dict(_csrf=csrf,code=code))
        with c.session_transaction() as s:csrf=s['record_csrf']
        r=c.post('/auth/login',data=dict(_csrf=csrf,email='owner@example.invalid',password=PASSWORD));self.assertEqual(r.status_code,302)
        self.assertEqual(r.location,'/owner-app' if bound else '/workspace/dashboard');return c
    def page(self,path='/owner-app',client=None):
        captured=[]
        def receive(sender,template,context,**kw):captured.append(context)
        template_rendered.connect(receive,app)
        try:r=(client or self.c).get(path);self.assertEqual(r.status_code,200,(path,r.status_code,r.data[:200]));return r,captured[-1]
        finally:template_rendered.disconnect(receive,app)
    def post(self,**data):
        with self.c.session_transaction() as s:csrf=s['record_csrf']
        return self.c.post('/owner-app/preferences',data=MultiDict([('_csrf',csrf)]+[(k,v) for k,values in data.items() for v in (values if isinstance(values,list) else [values])]))
    def test_summary_campus_money_partial_and_unmarked(self):
        response,ctx=self.page('/owner-app?campus=North');data=ctx['summaries']
        self.assertEqual(data['active-students']['value'],2);self.assertEqual(data['paid-amount']['value'],100025);self.assertEqual(data['fee-collection']['value'],100025);self.assertIn(b'Rs 1,000.25',response.data)
        self.assertEqual(data['attendance-donut']['marked'],1);self.assertEqual(data['attendance-donut']['percent'],100.0)
        self.assertIn(('Unmarked',1),data['attendance-donut']['chips']);self.assertEqual(ctx['staff_marked'],1);self.assertEqual(ctx['staff_unmarked'],0)
        _,south=self.page('/owner-app?campus=South');self.assertEqual(south['summaries']['paid-amount']['value'],200000);self.assertEqual(south['summaries']['attendance-donut']['percent'],0)
        self.assertEqual(self.c.get('/owner-app?campus=Foreign').status_code,404);self.assertEqual(self.c.get('/owner-app?month=not-a-month').status_code,422)
    def test_ledger_net_uses_postings_and_approval_history_uses_real_events(self):
        with self.tenant():
            fm=app.extensions['finance_models'];lm=app.extensions['ledger_models'];p=fm['period'].query.first();a=fm['account'].query.first()
            for campus,income,expense in [('North',125025,20000),('South',900000,10000)]:
                j=lm['journal'](token=secrets.token_urlsafe(20),fingerprint='fictional',day=self.today,campus=campus,kind='journal',period_id=p.id,actor='Fictional owner',actor_key='owner:1');db.session.add(j);db.session.flush()
                for typ,debit,credit in [('Income',0,income),('Expense',expense,0),('Assets',income-expense,0)]:db.session.add(lm['line'](journal_id=j.id,account_id=a.id,debit=debit,credit=credit,snapshot=dict(account_class=typ)))
            student=db.session.get(Student,3);student.status='Active';db.session.add(self.rm['event'](owner_kind='student',owner_id=3,action='Admission allowed'))
            R=app.extensions['requisition_models']['request'];db.session.add(R(number='QA-REQ-1',campus='North',actor_key='owner:1',raised_by='Fictional owner',category='Utilities & Bills',purpose='Fictional stationery',items=[],estimated=10000,status='Awaiting approval',token='qa-request',fingerprint='qa'))
            db.session.commit()
        _,ctx=self.page('/owner-app?campus=North');self.assertEqual(ctx['financial']['income'],125025);self.assertEqual(ctx['financial']['expense'],20000);self.assertEqual(ctx['financial']['net'],105025)
        _,ctx=self.page('/owner-app/approvals?campus=North&state=Approved');self.assertEqual([r['group'] for r in ctx['rows']],['Students'])
        _,ctx=self.page('/owner-app/approvals?campus=North&group=Finance');self.assertEqual(len(ctx['rows']),1)
        _,ctx=self.page('/owner-app/report/complaints?campus=North');self.assertEqual(ctx['summary']['value'],1);self.assertIn('OWNER-A feedback',str(ctx['rows']))
    def test_all_pages_reports_tools_and_no_desktop_navigation(self):
        for path in ('','/reports','/approvals','/connect','/notifications','/profile','/widgets','/reminders','/activity'):
            r,_=self.page('/owner-app'+path);self.assertNotIn(b'class="workspace-navigation"',r.data);self.assertNotIn(b'>null<',r.data);self.assertIn(b'<meta name="schoolflow-document" content="1">',r.data)
        for key in REPORT_KEYS:self.assertIn(self.c.get('/owner-app/report/'+key).status_code,(200,302),key)
        for key,(_,path) in TOOLS.items():
            self.page('/owner-app/open/'+key)
            result=self.c.get(path,follow_redirects=True);self.assertEqual(result.status_code,200,(key,path,result.status_code,result.data[:120]));self.assertNotIn(b'Awaiting reference',result.data)
        self.assertEqual(self.c.get('/owner-app/open/https://evil.invalid').status_code,404)
    def test_ask_reports_uses_owner_school_campus_language_and_receipt_dates(self):
        path = '/owner-app/reports/ask'
        for source in ('/owner-app', '/owner-app/reports'):
            response, _ = self.page(source + '?campus=North')
            self.assertIn(b'Ask for a report', response.data)
            self.assertIn(path.encode(), response.data)

        def ask(client, question, campus='North', field='question'):
            with client.session_transaction() as owner_session:
                token = owner_session['record_csrf']
            response = client.post(path, data={'_csrf': token, 'campus': campus, field: question},
                                   follow_redirects=True)
            if response.history:
                self.assertEqual(response.history[0].status_code, 303)
                self.assertNotIn('question=', response.history[0].location)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
            return response.get_data(as_text=True)

        english = ask(self.c, 'How much fee was collected today?')
        self.assertIn('PKR 1,000.25', english)
        self.assertNotIn('PKR 2,000.00', english)
        self.assertIn('campus=North', english)
        self.assertIn('daily-fees?from=' + self.today.isoformat(), english)
        urdu = ask(self.c, 'آج کتنی فیس وصول ہوئی؟', 'South')
        self.assertIn('2,000.00 روپے', urdu)
        self.assertIn('lang="ur" dir="rtl"', urdu)
        self.assertNotIn('1,000.25 روپے', urdu)
        spoken = ask(self.c, 'اج کوئی فیس ائی ہے', 'South')
        self.assertIn('2,000.00 روپے', spoken)
        self.assertIn(self.today.isoformat(), spoken)
        self.assertIn('2,000.00 روپے', ask(self.c, 'آج کوئی فیس آئی ہے؟', 'South'))
        self.assertIn('اس مدت میں فیس کی کوئی رسید درج نہیں ہوئی۔',
                      ask(self.c, 'کل کوئی فیس آئی ہے؟', 'South'))
        migration = ask(self.c, 'How do I import students?')
        self.assertIn('<h3>School Migration Center</h3>', migration)
        self.assertIn('/workspace/how-to/school-migration', migration)
        self.assertNotIn('PKR 1,000.25', migration)
        help_urdu = ask(self.c, 'فیس کیسے وصول کریں؟')
        self.assertIn('ہیلپ سینٹر کی رہنمائی', help_urdu)
        self.assertIn('/workspace/how-to/payments', help_urdu)
        self.assertIn('Available reports', ask(self.c, 'All reports'))
        self.assertIn('PKR 3,000.25', ask(self.c, 'Fee collected today', ''))
        self.assertIn('<dt>Total admissions</dt><dd>2</dd>',
                      ask(self.c, 'How many admissions this month?', field='example'))
        self.assertIn('<dt>کل داخلے</dt><dd>1</dd>', ask(self.c, 'آج کتنے داخلے ہوئے؟', 'South'))
        self.assertIn('<dt>Absent</dt><dd>1</dd>', ask(self.c, 'Student attendance today', 'South'))
        self.assertIn('<dt>غیر حاضر</dt><dd>1</dd>', ask(self.c, 'آج کتنے بچے غیر حاضر ہیں؟', 'South'))
        spoken_attendance = ask(self.c, 'اج کتنے بچے پریزنٹ تھے', 'South')
        self.assertIn('<dt>حاضر</dt><dd>0</dd>', spoken_attendance)
        self.assertIn('<dt>غیر حاضر</dt><dd>1</dd>', spoken_attendance)
        self.assertIn('<dt>حاضر</dt><dd>1</dd>', ask(self.c, 'آج کتنے بچے پریزنٹ تھے؟', 'North'))
        self.assertIn('<dt>Present</dt><dd>1</dd>', ask(self.c, 'Aaj kitne bachay present thay?', 'North'))
        self.assertIn('No attendance entries were saved', ask(self.c, 'Staff attendance today', 'South'))
        self.assertIn('PKR 0.00', ask(self.c, 'Fee collected yesterday'))
        self.assertIn('Use two dates for a range', ask(self.c, 'Fee collected last Friday'))
        self.assertIn('Trial Balance', ask(self.c, 'Trial Balance'))
        self.assertIn('Try a suggested question', ask(self.c, 'Unknown question'))

        other = self.login(1)
        with self.tenant(1):
            self.ops['receipt'].query.filter_by(student_id=1, voided=False).one().amount = 77700
            db.session.commit()
        self.assertIn('PKR 777.00', ask(other, 'Fee collected today'))
        self.assertIn('PKR 1,000.25', ask(self.c, 'Fee collected today'))
        self.assertEqual(self.c.post(path, data={'question': 'Fee collected today'}).status_code, 400)
        self.assertEqual(self.c.get(path + '?campus=Unknown').status_code, 404)
        self.assertIn(app.test_client().get(path).status_code, (302, 403))
        with self.c.session_transaction() as owner_session:
            owner_session['staff_id'] = 99
        self.assertIn(self.c.get(path).status_code, (302, 403))

    def test_owner_student_fee_question_never_substitutes_a_different_student(self):
        from html import unescape
        import re
        from owner_report_intents import speech_is_roman_urdu
        from whatsapp_reports import prefers_urdu

        with self.tenant():
            for sid, name, father, cohort in (
                (1,'Noor Fatima','Fictional guardian A','2027'),
                (2,'نور فاطمہ','Fictional guardian B','2026'),
                (4,'Zara Rashid','Fictional guardian C','2027'),
            ):
                student=db.session.get(Student,sid)
                student.name,student.father=name,father
                profile=self.rm['student'].query.filter_by(student_id=sid).one()
                profile.data={**profile.data,'academic_session':cohort}
            voided=self.ops['receipt'].query.filter_by(student_id=1,voided=True).one()
            voided.amount=999999
            db.session.commit()

        def ask(q, *, campus='North', client=None):
            c=client or self.c
            with c.session_transaction() as session:
                csrf=session['record_csrf']
            reply=c.post('/owner-app/reports/ask',data=dict(question=q,_csrf=csrf,campus=campus),
                         follow_redirects=True)
            self.assertEqual(reply.status_code,200)
            self.assertEqual(reply.headers['Cache-Control'],'no-store')
            return reply.get_data(as_text=True)

        exact=ask("Show me Noor Fatima's fee details today")
        self.assertIn('<dt>Student</dt><dd>Noor Fatima</dd>',exact)
        self.assertIn('<dt>Admission no.</dt><dd>QA-1</dd>',exact)
        self.assertIn('PKR 1,000.25',exact)
        self.assertIn('PKR 2,499.75',exact)  # Current balance on that billed month.
        self.assertIn(str(self.today),exact)
        self.assertIn('person_id=1',exact)
        for forbidden in ('PKR 2,000.00','PKR 9,999.99','Zara Rashid','Fictional guardian A'):
            self.assertNotIn(forbidden,exact)
        source=unescape(re.search(r'class="details-link" href="([^"]+)"',exact)[1])
        receipt_report,ctx=self.page(source)
        self.assertTrue(ctx['rows'])
        self.assertEqual({row[ctx['headers'].index('Student')] for row in ctx['rows']},{'Noor Fatima'})
        self.assertEqual({row[ctx['headers'].index('Campus')] for row in ctx['rows']},{'North'})
        self.assertEqual({row[ctx['headers'].index('Admission No.')] for row in ctx['rows']},{'QA-1'})
        self.assertEqual({row[ctx['headers'].index('SID')] for row in ctx['rows']},{1})
        self.assertEqual({row[ctx['headers'].index('Collected')] for row in ctx['rows']},{'1,000.25'})
        self.assertNotIn(b'OWNER-B',receipt_report.data)

        by_id=ask('Fee record for admission number QA-1 this month')
        self.assertIn('<dt>Student</dt><dd>Noor Fatima</dd>',by_id)
        self.assertIn('PKR 1,000.25',by_id)
        by_sid=ask('Student ID 1 fee detail today')
        self.assertIn('PKR 1,000.25',by_sid)
        urdu=ask('مجھے نُور فاطمہ کی جو ہے نا وہ فیس کی تفصیل دو')
        self.assertIn('<dt>طالب علم</dt><dd>نور فاطمہ</dd>',urdu)
        self.assertNotIn('1,000.25 روپے',urdu)
        roman=ask('Mujhe Noor Fatima ki fee ki details batao')
        self.assertIn('<dt>طالب علم</dt><dd>Noor Fatima</dd>',roman)
        after_urdu=ask('مجھے فیس کا ریکارڈ نور فاطمہ کا دو')
        self.assertIn('<dt>طالب علم</dt><dd>نور فاطمہ</dd>',after_urdu)
        after_roman=ask('Fees ka record Noor Fatima ka batao')
        self.assertIn('<dt>طالب علم</dt><dd>Noor Fatima</dd>',after_roman)
        self.assertIn('PKR 1,000.25',ask('Fee record student Noor Fatima'))
        self.assertIn('PKR 1,000.25',ask('Fee details for Noor Fatima in North campus',campus='South'))
        self.assertIn('PKR 1,000.25',ask("Give me Noor Fatima’s payment history"))
        self.assertIn('report-inline-preview',ask('Payment History'))
        self.assertIn('Fictional guardian A',ask("Noor Fatima's fee details and father name"))
        dated=ask('Fee detail for Noor Fatima yesterday')
        self.assertIn('No fee receipts in this period.',dated)
        self.assertNotIn('PKR 1,000.25',dated)

        for q,campus in (
            ('Give me Noora Fatima fee detail today','North'),
            ('Give me Noor fee details today','North'),
            ('Fee details for Zara Rashiid today','South'),
            ('Zara Rashid ki fee ki tafseel batao','North'),
            ('Fees for Noor Fatima today','South'),
            ('Fee record for admission number QA-4','North'),
            ("Show me Zoya Hamid's fee details; fee collected today",'North'),
            ('مجھے نورہ فاطمہ کی فیس کی تفصیل دو','North'),
            ('مجھے فیس کا ریکارڈ نورہ فاطمہ کا دو','North'),
            ('Fees ka record Noora Fatima ka batao','North'),
            ('Give me Noora Fatima’s payment history','North'),
            ('जारा राशिद की जो है ना वो फीस की डिटेल दो','South'),
        ):
            with self.subTest(question=q,campus=campus):
                result=ask(q,campus=campus)
                self.assertIn('کوئی فیس ریکارڈ نہیں دکھایا گیا' if prefers_urdu(q) or speech_is_roman_urdu(q)
                              else 'record was shown',result)
                self.assertNotIn('<table>',result.split('id="report-answer"',1)[1])
                self.assertNotIn('person_id=',result)
                self.assertNotIn('1,000.25',result)
                self.assertNotIn('2,000.00',result)

        mismatch=ask("Noor Fatima's fee details for admission number QA-2")
        self.assertIn('No unique student matched',mismatch)
        self.assertNotIn('person_id=',mismatch)
        other=ask("Fee history for Noor Fatima",client=self.login(1))
        self.assertIn('No unique student matched',other)
        self.assertNotIn('person_id=',other)
        self.assertIn('PKR 1,000.25',ask('Fee collected today for class One'))

        with self.tenant():
            student=db.session.get(Student,2)
            student.name,student.class_name='NOOR   FATIMA','Two'
            db.session.commit()
        repeated=ask("Fee records for Noor Fatima")
        self.assertIn('No unique student matched',repeated)
        self.assertNotIn('1,000.25',repeated)
        self.assertNotIn('person_id=',repeated)
        self.assertIn('PKR 1,000.25',ask('Fees for Noor Fatima class One'))
        self.assertIn('PKR 1,000.25',ask('Fees for Noor Fatima session 2027'))
        self.assertNotIn('PKR 1,000.25',ask('Fees for Noor Fatima class Unknown'))
        self.assertNotIn('PKR 1,000.25',ask('Fees for Noor Fatima session 2022'))
        with self.c.session_transaction() as session:
            self.assertNotIn('owner_report_context',session)

    def test_failed_named_fee_question_does_not_reuse_class_total_on_follow_up(self):
        with self.tenant():
            for ident,name in ((1,'Noor Fatima'),(2,'Noor Fatima'),(4,'Zara Rashid')):
                db.session.get(Student,ident).name=name
            db.session.commit()

        def ask(question):
            with self.c.session_transaction() as owner_session:
                csrf=owner_session['record_csrf']
            reply=self.c.post('/owner-app/reports/ask',data=dict(
                _csrf=csrf,campus='North',question=question),follow_redirects=True)
            self.assertEqual(reply.status_code,200)
            self.assertEqual(reply.headers['Cache-Control'],'no-store')
            return reply,reply.get_data(as_text=True).split('id="report-answer"',1)[1]

        for name in ('Noora Fatima','Noor Fatima'):
            with self.subTest(name=name):
                seeded,total=ask('Fee collected today for class One')
                self.assertEqual(seeded.request.args.get('report'),'fee-received')
                self.assertIn('PKR 1,000.25',total)
                with self.c.session_transaction() as owner_session:
                    self.assertIn('owner_report_context',owner_session)

                _,failure=ask(f"Give me {name}'s fee details today")
                self.assertIn('No unique student matched',failure)
                for query, message in (
                    ('اور اس کی پچھلے مہینے کی ادائیگی؟','داخلہ نمبر'),
                    ('اور اس کی فیس کل کتنی آئی؟','داخلہ نمبر'),
                    ('And their fee payment yesterday?','admission number'),
                ):
                    reply,follow_up=ask(query)
                    self.assertNotIn('report',reply.request.args)
                    self.assertIn(message,follow_up)
                    for forbidden in ('1,000.25','2,000.00','person_id=','Noor Fatima',
                                      'Zara Rashid','<table','<iframe','data-report-source'):
                        self.assertNotIn(forbidden,follow_up)
                    with self.c.session_transaction() as owner_session:
                        self.assertNotIn('owner_report_context',owner_session)

                _,recovery=ask('Fee details for Zara Rashid in South campus today')
                self.assertIn('<dt>Student</dt><dd>Zara Rashid</dd>',recovery)
                self.assertIn('PKR 2,000.00',recovery)
                self.assertIn('person_id=4',recovery)
                self.assertNotIn('1,000.25',recovery)
                self.assertNotIn('Noor Fatima',recovery)

    def test_report_catalogue_choices_use_real_scoped_inline_reports(self):
        from owner_report_questions import REPORT_LINKS, detailed_report_url, preview_url
        from urllib.parse import parse_qs, urlsplit

        catalogue = self.c.get('/owner-app/reports/ask?catalogue=1&campus=North')
        self.assertEqual(catalogue.status_code, 200)
        self.assertIn(f'{len(REPORT_LINKS)} reports'.encode(), catalogue.data)
        self.assertIn(b'report=staff-attendance-sheet', catalogue.data)
        targets={}
        with app.test_request_context('/owner-app/reports/ask'):
            for key in REPORT_LINKS:
                target = detailed_report_url(app, key, None, 'North')
                self.assertEqual(parse_qs(urlsplit(target).query)['campus'], ['North'], key)
                self.assertNotEqual(app.url_map.bind('localhost').match(urlsplit(target).path)[0], 'ops.entry', key)
                targets[key]=preview_url(target)
        for key,target in targets.items():
            with self.subTest(catalogue_report=key):
                source=self.c.get(target,follow_redirects=True)
                self.assertEqual(source.status_code,200,key)
                self.assertNotIn('/auth/',source.request.path,key)

        frame = self.c.get('/owner-app/reports/ask?report=ledger-trial&campus=North')
        self.assertEqual(frame.status_code, 200)
        self.assertIn(b'sandbox="allow-same-origin"', frame.data)
        self.assertIn(b'campus=North&amp;report_preview=1', frame.data)
        actual = self.c.get('/workspace/finance/ledger/report/trial?campus=North&report_preview=1')
        self.assertEqual(actual.status_code, 200)
        self.assertNotIn(b'class="workspace-navigation"', actual.data)

        widget = self.c.get('/owner-app/reports/ask?report=active-students&campus=South')
        self.assertIn(b'OWNER-A pupil', widget.data)
        self.assertNotIn(b'OWNER-B pupil', widget.data)
        with self.c.session_transaction() as session:
            token = session['record_csrf']
        ambiguous = self.c.post('/owner-app/reports/ask', data={
            '_csrf': token, 'question': 'show me fees reports', 'campus': 'North',
        })
        self.assertIn(b'Choose a matching report', ambiguous.data)
        self.assertNotIn(b'report-inline-preview', ambiguous.data)
        duplicate = self.c.post('/owner-app/reports/ask', data={
            '_csrf': token, 'question': 'Show me the SMS Report', 'campus': 'North',
        })
        self.assertIn(b'Choose a matching report', duplicate.data)
        self.assertIn(b'School SMS Report', duplicate.data)
        self.assertIn(b'Staff SMS Report', duplicate.data)

    def test_conversation_date_then_student_names_and_tenant_boundary(self):
        from datetime import timedelta
        import owner_app

        path = '/owner-app/reports/ask'
        today = date(2026, 12, 8)
        day_one = today.replace(day=1)
        self.today = today
        with self.tenant():
            R = self.ops['receipt']
            a = R.query.filter_by(student_id=1, voided=False).one()
            a.day=today
            bill = a.bill_id
            discount_bill = self.ops['bill'](student_id=2,month=today.strftime('%Y-%m'),
                due=today,lines=[{'particular':'Tuition','amount':5000}],discount=5000)
            db.session.add(discount_bill);db.session.flush()
            for day, sid, amount, discount, voided in (
                (day_one,1,12345,0,False), (day_one,1,10000,0,False),
                (day_one-timedelta(days=1),1,80000,0,False),
                (day_one,2,0,5000,False), (day_one,1,700000,0,True),
            ):
                db.session.add(R(student_id=sid,bill_id=bill if sid==1 else discount_bill.id,
                                 day=day,amount=amount,discount=discount,voided=voided,account='Cash',
                                 token=secrets.token_urlsafe(20)))
            db.session.commit()

        def ask(question,campus='North',client=None,**kw):
            browser=client or self.c
            with browser.session_transaction() as session:
                csrf=session['record_csrf']
            response=browser.post(path,data=dict(question=question,campus=campus,_csrf=csrf,**kw),follow_redirects=True)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.headers['Cache-Control'],'no-store')
            return response

        from unittest.mock import patch
        with patch.object(owner_app,'school_today',return_value=today):
            first=ask('Aaj kitni fee aayi?')
            self.assertIn('1,000.25 روپے',first.get_data(as_text=True))
            self.assertNotIn('question=',first.history[0].location)
            mtd=ask('یکم سے لے کر آج تک؟')
            self.assertIn('1,223.70 روپے',mtd.get_data(as_text=True))
            self.assertIn('2026-12-01',mtd.get_data(as_text=True))
            detail=ask('مجھے بچوں کے نام بتائیں، کن کن بچوں کی فیس آئی؟')
            body=detail.get_data(as_text=True)
            self.assertIn('پچھلے سوال کی مدت',body)
            self.assertIn('1,223.70 روپے',body)
            self.assertIn('50.00 روپے',body)  # Discount is not money received.
            self.assertIn('OWNER-A pupil 1',body)
            self.assertNotIn('OWNER-A pupil 2',body)  # Discount-only learner.
            self.assertNotIn('OWNER-A pupil 4',body)
            self.assertIn('2026-12-01',body)
            self.assertIn('2026-12-08',body)
            comparison, context=self.page('/workspace/reports/fees/daily-fees?from=2026-12-01&to=2026-12-08&campus=North')
            self.assertEqual(context['totals']['Total Fee Collected (Rs.)'],'1,223.7')
            self.assertEqual(context['totals']['Total Discount (Rs.)'],'50')
            day_rows=[r for r in context['rows'] if r[3]=='OWNER-A pupil 1']
            self.assertEqual(len(day_rows),2)  # The full report groups by date and pupil.
            self.assertEqual(sum(row[-3] for row in context['rows']),4)
            self.assertNotIn(b'OWNER-B pupil',comparison.data)
            invalid=ask('And from 2026-12-31 to today?')
            self.assertIn('Use two dates for a range',invalid.get_data(as_text=True))
            self.assertIn('1,223.70 روپے', ask('صرف ٹوٹل').get_data(as_text=True))
            explicit=ask('اب صرف آج کی بتائیں')
            self.assertIn('1,000.25 روپے',explicit.get_data(as_text=True))
            self.assertNotIn('2026-12-01',explicit.get_data(as_text=True))
            other=ask('Which students paid?', 'North',self.login(1))
            self.assertNotIn('OWNER-A',other.get_data(as_text=True))
            self.assertNotIn('2026-12-01',other.get_data(as_text=True))
            south=ask('Which students paid?','South')
            self.assertNotIn('OWNER-A pupil 1',south.get_data(as_text=True))
            self.assertNotIn('2026-12-01',south.get_data(as_text=True))
            ask('',reset_report='1')
            self.assertNotIn('previous question',ask('Which students paid?').get_data(as_text=True))
            self.assertEqual(self.c.get(path+'?report=fee-received&summary=1&direct=1&breakdown=raw_sql').status_code,422)
        with self.tenant():
            self.assertEqual(self.ops['receipt'].query.count(),9)

    def test_native_finance_payroll_and_attendance_read_only_tables(self):
        from datetime import timedelta
        lm=app.extensions['ledger_models'];fm=app.extensions['finance_models']
        with self.tenant():
            account=fm['account'].query.first()
            period=fm['period'].query.first()
            J=lm['journal'];L=lm['line']
            for i,campus in enumerate(('North','South'),1):
                journal=J(token=secrets.token_urlsafe(20),fingerprint='test',day=self.today,
                          campus=campus,kind='journal',period_id=period.id,actor='Fixture',actor_key='owner:1')
                db.session.add(journal);db.session.flush()
                for kind,dr,cr in [('Income',0,105000*i),('Expense',5000*i,0),('Assets',100000*i,0)]:
                    db.session.add(L(journal_id=journal.id,account_id=account.id,debit=dr,credit=cr,snapshot=dict(account_class=kind)))
            Salary=self.ops['salary']
            db.session.add(Salary(employee_id=1,month=self.today.strftime('%Y-%m'),earnings=125000,
                                    deductions=5000,net=120000,detail={},paid=10000,paid_date=self.today))
            self.ops['daily'].query.filter_by(kind='student',person_id=1,day=self.today).one().status='Absent'
            db.session.commit()
        def ask(question):
            with self.c.session_transaction() as ss:
                csrf=ss['record_csrf']
            res=self.c.post('/owner-app/reports/ask',data=dict(_csrf=csrf,campus='North',question=question),follow_redirects=True)
            self.assertEqual(res.status_code,200)
            return res.get_data(as_text=True)
        ledger=ask('Income and expenses today by day')
        self.assertIn('PKR 1,050.00',ledger);self.assertIn('PKR 1,000.00',ledger)
        self.assertNotIn('PKR 2,100.00',ledger)
        self.assertIn('PKR 1,100.00',ask('Salary summary this month, names'))
        paid=ask('How much salary was paid today, by day?')
        self.assertIn('Salary payments',paid);self.assertIn('PKR 100.00',paid)
        self.assertNotIn('PKR 1,200.00',paid)
        self.assertIn('PKR 2,499.75',ask('Which students have fee outstanding this month?'))
        self.assertIn('OWNER-A pupil 1',ask('List absent students today'))
        self.assertNotIn('OWNER-A pupil 4',ask('List absent students today'))
        self.assertIn('OWNER-A pupil 1',ask('New admissions this month, names'))

    def test_report_conversation_keeps_exact_class_and_campus_scope(self):
        with self.tenant():
            db.session.get(Student,2).class_name='Two'
            db.session.get(Student,4).class_name='Two'
            db.session.commit()
        path='/owner-app/reports/ask'
        with self.c.session_transaction() as sess:
            csrf=sess['record_csrf']
        def ask(q,campus='North'):
            res=self.c.post(path,data=dict(_csrf=csrf,campus=campus,question=q),follow_redirects=True)
            self.assertEqual(res.status_code,200)
            return res
        response=ask('Fee collected today for class One')
        self.assertIn(b'PKR 1,000.25',response.data)
        self.assertTrue(response.request.args.get('class_name')=='One')
        later=ask('And which students paid?')
        self.assertEqual(later.request.args.get('class_name'),'One')
        self.assertIn(b'OWNER-A pupil 1',later.data);self.assertNotIn(b'OWNER-A pupil 4',later.data)
        other=ask('Fee collected today for South campus and class Two')
        self.assertEqual(other.request.args.get('campus'),'South')
        self.assertIn(b'PKR 2,000.00',other.data)
        self.assertNotIn(b'PKR 1,000.25',other.data)
        bad=ask('Fee collected today for class Unknown')
        self.assertIn(b'Use the class name as saved',bad.data)
        self.assertNotIn(b'PKR',bad.data)
        bad=ask('Fee collected today for Bogus campus')
        self.assertIn(b'Select a campus',bad.data);self.assertNotIn(b'PKR',bad.data)
        narrow=ask('Fee collected today in cash')
        self.assertIn(b'Choose that section or receiving account',narrow.data)
        self.assertNotIn(b'PKR',narrow.data)
        self.assertEqual(self.c.get(path+'?report=fee-received&summary=1&direct=1&class_name=Bogus').status_code,404)
        exam=ask('Show exam results this month')
        self.assertEqual(exam.request.args.get('report'),'class-results')
        again=ask('And yesterday?')
        self.assertEqual(again.request.args.get('report'),'class-results')

    def test_voice_grade_aliases_filter_actual_receipts_and_the_detail_report(self):
        from html import unescape
        import re
        from datetime import timedelta

        with self.tenant():
            db.session.get(Student,1).class_name='Three'
            db.session.get(Student,4).class_name='Three'
            R=self.ops['receipt']
            existing=R.query.filter_by(student_id=1,voided=False).one()
            existing.discount=22500
            for day,amount,discount,voided in (
                (self.today,70000,10000,False),
                (self.today,99900,33000,True),
                (self.today-timedelta(days=1),3300,0,False),
            ):
                db.session.add(R(student_id=1,bill_id=existing.bill_id,day=day,amount=amount,
                                 discount=discount,voided=voided,account='Cash',token=secrets.token_urlsafe(20)))
            M=app.extensions['institute_setup_models']['mapping']
            db.session.add(M(campus='North',class_name='Grade Eight',data={},active=True))
            db.session.commit()

        def ask(question):
            with self.c.session_transaction() as owner:
                csrf=owner['record_csrf']
            r=self.c.post('/owner-app/reports/ask',data=dict(campus='North',question=question,_csrf=csrf),follow_redirects=True)
            self.assertEqual(r.status_code,200)
            return r

        for question in (
            'مجھے یہ بتاؤ کہ اج کلاس تھری میں کتنی فیس آئی ہے',
            'آج جماعت تین کی کتنی فیس وصول ہوئی؟',
            'Mujhe ye batado ke aaj class three mein kitni fees aayi hai',
            'How much was collected in fees today for class 3?',
        ):
            with self.subTest(question=question):
                response=ask(question)
                self.assertEqual(response.request.args.get('class_name'),'Three')
                self.assertEqual(response.request.args.get('date_from'),self.today.isoformat())
                self.assertIn(b'1,700.25',response.data)
                self.assertIn(b'325.00',response.data)
                self.assertIn(b'<dd>2</dd>',response.data)
                self.assertIn(b'<dd>1</dd>',response.data)
                self.assertNotIn(b'2,000.00',response.data)
                href=unescape(re.search(r'href="([^\"]*/fees/daily-fees\?[^\"]+)"',response.get_data(as_text=True))[1])
                self.assertIn('class_name=Three',href); self.assertIn('campus=North',href)
                detail=self.c.get(href)
                self.assertIn(b'1,700.25',detail.data); self.assertIn(b'OWNER-A pupil 1',detail.data)
                self.assertNotIn(b'OWNER-A pupil 4',detail.data)
        self.assertEqual(ask('And which students paid?').request.args.get('class_name'),'Three')
        zero=ask('How much fee did we collect in Grade 8 today?')
        self.assertEqual(zero.request.args.get('class_name'),'Grade Eight')
        self.assertIn(b'No fee receipts were recorded',zero.data)
        self.assertNotIn(b'1,700.25',ask('How much fee was collected today for class 3 A?').data)
        with self.tenant():
            db.session.get(Student,2).class_name='Grade 3'
            db.session.commit()
        ambiguous=ask('آج کلاس تھری کی کتنی فیس وصول ہوئی؟')
        self.assertIsNone(ambiguous.request.args.get('class_name'))
        self.assertNotIn(b'1,700.25',ambiguous.data)

    def test_payer_pagination_keeps_dates_and_all_rows(self):
        from html import unescape
        import re
        with self.tenant():
            for i in range(25):
                person=Student(admission_no='PAGER-'+str(i),name='Pagination Pupil '+str(i).zfill(2),
                               class_name='One',status='Active')
                db.session.add(person);db.session.flush()
                db.session.add(self.rm['student'](student_id=person.id,data={'campus':'North'}))
                bill=self.ops['bill'](student_id=person.id,month=self.today.strftime('%Y-%m'),
                                     due=self.today,lines=[{'particular':'Tuition','amount':10000}],paid=100)
                db.session.add(bill);db.session.flush()
                db.session.add(self.ops['receipt'](student_id=person.id,bill_id=bill.id,
                                                   day=self.today,amount=100,account='Cash',token=secrets.token_urlsafe(20)))
            db.session.commit()
        with self.c.session_transaction() as sess:
            csrf=sess['record_csrf']
        result=self.c.post('/owner-app/reports/ask',data=dict(
            _csrf=csrf,campus='North',question='Which students paid today?'),follow_redirects=True)
        first=result.get_data(as_text=True)
        self.assertIn('1–25',first);self.assertIn('PKR 1,025.25',first)
        self.assertNotIn('Pagination Pupil 24',first)
        link=unescape(re.search(r'href="([^"]+)"[^>]*>Next page', first)[1])
        second=self.c.get(link).get_data(as_text=True)
        self.assertIn('Pagination Pupil 24',second);self.assertNotIn('OWNER-A pupil 1',second)
        self.assertIn('PKR 1,025.25',second);self.assertIn('26–26',second)
        self.assertIn('campus=North',link);self.assertIn('date_from='+self.today.isoformat(),link)

    def test_builtin_assistant_reads_several_scoped_sources_and_compares_dates(self):
        from datetime import timedelta
        path='/owner-app/reports/ask'
        with self.c.session_transaction() as ss:
            token=ss['record_csrf']
        def ask(question):
            r=self.c.post(path,data=dict(question=question,_csrf=token,campus='North'),follow_redirects=True)
            self.assertEqual(r.status_code,200)
            self.assertEqual(r.headers['Cache-Control'],'no-store')
            return r
        with self.tenant():
            Receipt=self.ops['receipt']
            bill=Receipt.query.filter_by(student_id=1,voided=False).one().bill_id
            db.session.add(Receipt(student_id=1,bill_id=bill,day=self.today-timedelta(days=1),
                                   amount=5500,account='Cash',token=secrets.token_urlsafe(20)))
            db.session.commit()
        result=ask('Who settled up at the fee counter today, details? Also tell me staff attendance today; trial balance')
        body=result.get_data(as_text=True)
        self.assertIn('Answers from InstituteAxis',body)
        self.assertIn('PKR 1,000.25',body)
        self.assertIn('OWNER-A pupil 1',body)
        self.assertNotIn('OWNER-A pupil 4',body)
        self.assertNotIn('OWNER-B pupil',body)
        self.assertIn('Staff attendance',body)
        self.assertIn('/workspace/finance/ledger/report/trial?campus=North',body)
        self.assertIn('which of these reports',body)
        comparison=ask('Compare received fees today vs yesterday').get_data(as_text=True)
        self.assertIn('PKR 55.00',comparison)
        self.assertIn('PKR 1,000.25',comparison)
        self.assertIn(str(self.today-timedelta(days=1)),comparison)
        self.assertNotIn('PKR 2,000.00',comparison)
        mixed=ask('Fees collected today; QZZ unrecognized requesting something')
        self.assertIn(b'could not match every part',mixed.data)
        self.assertNotIn(b'1,000.25',mixed.data)
        help_answer=ask('How do I import students?')
        self.assertIn(b'/workspace/how-to/school-migration',help_answer.data)
        with self.tenant():
            self.assertEqual(self.ops['receipt'].query.count(),5)

    def test_admission_speech_route_does_not_use_fee_discount_and_checks_dates(self):
        from unittest.mock import patch
        import owner_app
        day=date(2026,12,8)
        with self.tenant():
            details=self.rm['student']
            for sid,admit_day in ((1,'2026-12-01'),(2,'2026-12-08'),(3,'2026-12-05'),(4,'2026-12-07')):
                profile=details.query.filter_by(student_id=sid).one()
                profile.data={**profile.data,'admission_date':admit_day}
            for n,status,admit_day in (
                (5,'Refused','2026-12-02'),(6,'Admission Query','2026-12-03'),
                (7,'Active','2026-11-30'),(8,'Active','2026-12-09'),
            ):
                learner=Student(name=f'Excluded fixture {n}',admission_no=f'EX-{n}',class_name='One',status=status)
                db.session.add(learner);db.session.flush()
                db.session.add(details(student_id=learner.id,data={'campus':'North','admission_date':admit_day}))
            db.session.commit()

        def ask(q,campus='North'):
            with self.c.session_transaction() as owner:
                csrf=owner['record_csrf']
            r=self.c.post('/owner-app/reports/ask',data={'_csrf':csrf,'question':q,'campus':campus},follow_redirects=True)
            self.assertEqual(r.status_code,200)
            return r

        with patch.object(owner_app,'school_today',return_value=day):
            for q in (
                'اج سے لے کر یعنی آپ مجھے بتاؤ کہ یکم سے لے کے اج تک کوئی سکول میں ایڈمیشن ہوا ہے؟',
                'یکم से लेकर आज तक कोई स्कूल में एडमिशन हुआ है',
                'Maine ye poocha hai ke yakum December se lekar yakum December do hazar chhabis se lekar aaj tak koi admission hua hai ab tak school mein?',
            ):
                with self.subTest(question=q):
                    r=ask(q)
                    self.assertEqual(r.request.args.get('report'),'admissions-count')
                    self.assertEqual(r.request.args.get('date_from'),'2026-12-01')
                    self.assertEqual(r.request.args.get('date_to'),'2026-12-08')
                    html=r.get_data(as_text=True)
                    self.assertIn('<dt>کل داخلے</dt><dd>2</dd>',html)
                    self.assertNotIn('رعایت کی قسم',html)
                    self.assertIn('انہی تاریخوں کے داخلے کھولیں',html)
                    self.assertIn('breakdown=students',html)
            exact=ask('Yakum December se 7 December tak admission hua?')
            self.assertEqual(exact.request.args.get('date_to'),'2026-12-07')
            self.assertTrue(b'<dd>1</dd>' in exact.data)
            confused=ask('Yakum December do hazar chhabis se lekar aaj saat tareekh do hazar chhabis koi admission hua?')
            self.assertIn('آج 2026-12-08 ہے',confused.get_data(as_text=True))
            self.assertNotIn('<dt>کل داخلے</dt>',confused.get_data(as_text=True))
            self.assertNotIn(b'<dt>Total admissions</dt>',confused.data)
            r=self.c.get('/owner-app/reports/ask?report=admissions-count&summary=1&direct=1&breakdown=students&campus=North&date_from=2026-12-01&date_to=2026-12-08')
            self.assertIn(b'OWNER-A pupil 1',r.data)
            self.assertIn(b'OWNER-A pupil 2',r.data)
            self.assertNotIn(b'OWNER-A pupil 3',r.data)
            self.assertNotIn(b'OWNER-A pupil 4',r.data)
            self.assertNotIn(b'Excluded fixture',r.data)
            zero=ask('Yakum December se 2 December tak koi admission hua?',campus='South')
            self.assertIn(b'No new admissions were recorded',zero.data)

    def test_voice_expenses_replace_old_admissions_and_use_only_posted_scope(self):
        from datetime import timedelta
        lm=app.extensions['ledger_models'];fm=app.extensions['finance_models']
        yesterday=self.today-timedelta(days=1)
        for tenant,entries in enumerate((
            [('North',self.today,'Expense',70000,0), ('North',self.today,'Expense',0,5500),
             ('North',self.today,'Income',0,350000), ('South',self.today,'Expense',91000,0),
             ('North',yesterday,'Expense',21000,0)],
            [('North',self.today,'Expense',999999,0)],
        )):
            with self.tenant(tenant):
                db.session.get(Student,1).class_name='Nine'
                account=fm['account'].query.first(); period=fm['period'].query.first()
                for campus,day,kind,debit,credit in entries:
                    j=lm['journal'](token=secrets.token_urlsafe(20),fingerprint='voice-expense-test',
                         day=day,campus=campus,kind='journal',period_id=period.id,actor='Fixture',actor_key='owner:1')
                    db.session.add(j);db.session.flush()
                    db.session.add(lm['line'](journal_id=j.id,account_id=account.id,debit=debit,credit=credit,
                                                snapshot={'account_class':kind}))
                db.session.commit()

        def ask(question, client=None, campus='North'):
            client=client or self.c
            with client.session_transaction() as state: csrf=state['record_csrf']
            r=client.post('/owner-app/reports/ask',data=dict(_csrf=csrf,campus=campus,question=question),follow_redirects=True)
            self.assertEqual(r.status_code,200)
            return r

        before=ask('آج کلاس نائن میں کتنے داخلے ہوئے؟')
        self.assertEqual(before.request.args.get('report'),'admissions-count')
        self.assertEqual(before.request.args.get('class_name'),'Nine')
        sample=ask('اج کتنا ایکسپینس ہوا ہے اسکول میں')
        self.assertEqual(sample.request.args.get('report'),'expense-total')
        self.assertIsNone(sample.request.args.get('class_name'))
        self.assertEqual(sample.request.args.get('date_from'),str(self.today))
        self.assertIn('<dt>درج اخراجات</dt><dd>645.00 روپے</dd>',sample.get_data(as_text=True))
        self.assertNotIn('<dt>کل داخلے</dt>',sample.get_data(as_text=True))
        self.assertNotIn('3,500.00 روپے',sample.get_data(as_text=True))
        self.assertNotIn('999.99 روپے',sample.get_data(as_text=True))
        self.assertIn('210.00 روپے',ask('Aur kal ka kitna kharcha?').get_data(as_text=True))
        self.assertIn(b'PKR 910.00', ask('How much did we spend today at South campus?').data)
        self.assertIn(b'PKR 9,999.99', ask('Today expenses', self.login(1)).data)
        for question in ('اج کتنا ایکسپینس ہوا ہے اسکول میں','اج کتنا خرچہ ہوا ہے اسکول میں'):
            with self.subTest(question=question):
                result=ask(question,campus='').get_data(as_text=True)
                self.assertIn('<dt>درج اخراجات</dt><dd>1,555.00 روپے</dd>',result)
        daily=ask('Expenses by day today',campus='')
        self.assertEqual(daily.request.args.get('breakdown'),'days')
        self.assertIn(b'<td><bdi>PKR 1,555.00</bdi></td>',daily.data)
        total=self.c.get('/owner-app/reports/ask',query_string=dict(
            report='income-expense',summary=1,direct=1,date_from=self.today,date_to=self.today,campus=''))
        self.assertEqual(total.status_code,200)
        self.assertIn(b'<dt>Net</dt><dd>PKR 1,945.00</dd>',total.data)
        empty=ask('Today expenses', self.login(1), campus='South')
        self.assertIn(b'No expenses were posted for this period.',empty.data)
        self.assertIn(b'<dt>Posted expenses</dt><dd>PKR 0.00</dd>',empty.data)
        self.assertIn(b'I can\xe2\x80\x99t separate expenses by payment method',ask('Cash only expenses today').data)
        with self.tenant():
            self.assertEqual(lm['line'].query.count(),5)

    def test_expense_payment_scope_never_returns_unfiltered_total(self):
        lm=app.extensions['ledger_models'];fm=app.extensions['finance_models']
        snapshot=app.extensions['ledger_helpers']['snapshot']
        with self.tenant():
            db.session.add(self.rm['settings'](category='campus',value='River Bank',class_name=''))
            period=fm['period'].query.first()
            accounts={a.code:a for a in fm['account'].query.all()}
            expense=next(a for a in accounts.values() if a.group.account_class=='Expense')
            for campus,method,amount in [('North',1001,10_000),('North',1002,25_000),
                                         ('South',1001,99_000),('River Bank',1002,7_500)]:
                journal=lm['journal'](token=secrets.token_urlsafe(20),fingerprint='expense-source-fixture',
                    day=self.today,campus=campus,kind='expense',period_id=period.id,actor='Fixture',actor_key='owner:1')
                db.session.add(journal);db.session.flush()
                for account,debit,credit in [(expense,amount,0),(accounts[method],0,amount)]:
                    db.session.add(lm['line'](journal_id=journal.id,account_id=account.id,
                        debit=debit,credit=credit,snapshot=snapshot(account)))
            db.session.commit()

        def ask(question):
            with self.c.session_transaction() as session:csrf=session['record_csrf']
            result=self.c.post('/owner-app/reports/ask',data=dict(
                _csrf=csrf,campus='North',question=question),follow_redirects=True)
            self.assertEqual(result.status_code,200)
            return result

        self.assertIn(b'<dt>Posted expenses</dt><dd>PKR 350.00</dd>',ask('Expenses today').data)
        for question in ('Cash expenses today','Bank expenses today','Aaj cash ka kharcha kitna hua?',
                         'آج نقد خرچ کتنا ہوا؟','آج کیش خرچ کتنا ہوا؟','آج بینک سے خرچہ کتنا ہوا؟',
                         'Card expenses today','Bank expenses today vs yesterday',
                         'Bank expenses today; Fee collection today',
                         'Cash expenses at River Bank campus today'):
            with self.subTest(question=question):
                result=ask(question)
                self.assertNotIn('350.00',result.get_data(as_text=True))
                self.assertNotIn('75.00',result.get_data(as_text=True))
                self.assertNotIn(b'<dt>Posted expenses</dt>',result.data)
                self.assertNotIn('درج اخراجات</dt>',result.get_data(as_text=True))
                if ';' not in question:
                    self.assertRegex(result.get_data(as_text=True),r'ادائیگی کے طریقے|expenses by payment method')
        self.assertNotIn(b'<dt>Posted expenses</dt>',ask('And yesterday?').data)
        self.assertIn(b'<dt>Posted expenses</dt><dd>PKR 75.00</dd>',ask('Expenses at River Bank campus today').data)
        trial=ask('Trial Balance report')
        self.assertEqual(trial.request.args.get('report'),'ledger-trial')
        self.assertIn(b'data-report-source',trial.data)

    def test_unknown_topic_does_not_inherit_report_and_catalogue_search_still_works(self):
        def ask(q):
            with self.c.session_transaction() as s: csrf=s['record_csrf']
            r=self.c.post('/owner-app/reports/ask',data={'_csrf':csrf,'question':q,'campus':'North'},follow_redirects=True)
            self.assertEqual(r.status_code,200)
            return r
        self.assertEqual(ask('How many new admissions today?').request.args.get('report'),'admissions-count')
        self.assertEqual(ask('And yesterday?').request.args.get('report'),'admissions-count')
        self.assertNotIn(b'Total admissions',ask('Today how much qzzunrecognized?').data)
        self.assertIn(b'could not match this to a reliable report',ask('Today how much qzzunrecognized?').data)
        for question,key in (
            ('Pull the trial balance report','ledger-trial'),
            ('Pull the roll number slips report','roll-slips'),
            ('Show me the employee salary report','salary-report'),
            ('Please show the family SMS report','family-sms'),
        ):
            with self.subTest(question=question):
                response=ask(question)
                self.assertEqual(response.request.args.get('report'),key)
                self.assertIn(b'data-report-source',response.data)
                self.assertIn(b'sandbox="allow-same-origin"',response.data)

    def test_report_meaning_matrix_in_owner_entrypoint(self):
        # Hold-out paraphrases per financial/operational dataset, across spoken
        # Urdu, Roman Urdu and English; assert the actual result, not only a key.
        matrix = {
            'fee-received': ('1,000.25', (
                'آج کتنی فیس آئی ہے؟','آج کتنی فیس اکٹھی ہوئی ہے؟','آج جو ہے وہ فیس آئی ہے یا نہیں؟',
                'آج اسکول میں بچوں سے جو فیس اکٹھی کی گئی اس کی رقم بتائیں',
                'آج کی فیس جو والدین سے وصول ہوئی وہ کتنی ہے؟',
                'Aaj walidain ne school ki feez kitni ikatthi ki?',
                'Aaj kitni fees wasool huin?', 'What did the school take in from fees today?',
            )),
            'fee-due': ('2,499.75',(
                'اس مہینے طالب علموں پر کتنی فیس واجب الادا ہے؟',
                'اس مہینے فیس کی رقم جو ابھی باقی ہے بتا دیں',
                'Is mahinay bachon par fees kitni baaqi hain?',
                'What amount do students still owe in fees this month?',
            )),
            'admissions-count': ('<dd>2</dd>',(
                'آج کن بچوں نے نئے داخلے لیے؟','آج سکول میں نئے طلبہ کتنے آئے؟',
                'Aaj school mein kitne naye bachay dakhil hue?', 'How many new students joined today?',
            )),
            'student-attendance': ('<dd>1</dd>',(
                'آج طلبہ میں کتنے حاضر تھے؟','آج بچوں کی حاضری کا حساب بتائیں',
                'Aaj school ke bachon ki hazri bata dein','How many learners attended today?',
            )),
            'staff-attendance': ('<dd>1</dd>',(
                'آج اسکول کے عملے کی حاضری بتائیں','آج کتنے ملازم حاضر تھے؟',
                'Aaj asatza ki hazri dikha dein','How many of the personnel were on duty today?',
            )),
            'expense-total': ('50.50',(
                'آج ہم نے اسکول پر کتنا خرچہ کیا؟','اسکول کے آج کے اخراجات کیا تھے؟',
                'Aaj school ke akhrajat kitne thay?','What was the school’s spending today?',
            )),
            'income-expense': ('1,249.50',(
                'آج آمدنی اور خرچ کا فرق کتنا رہا؟','آج کل نفع کتنا رہا؟',
                'Aaj income aur expense ka hisab dikhao','Show what we earned and our net profit today',
            )),
            'salary-due': ('1,100.00',(
                'اس مہینے تنخواہوں کی رقم کتنی باقی ہے؟','اس ماہ باقی ادائیگی کے لیے کتنی سیلری ہے؟',
                'Is mahine tankhwah kitni baqi hai?', 'What balance is still owed in wages this month?',
            )),
            'salary-payments': ('100.00',(
                'آج عملے میں کتنی تنخواہیں تقسیم کی گئیں جو ادا ہو چکی ہیں؟',
                'ملازمین کو آج تنخواہ میں کتنی رقم دی گئی؟',
                'Aaj mulazmeen ko kitni tankhwa di gayi?', 'How much did we disburse in wages today?',
            )),
        }
        with self.tenant():
            lm=app.extensions['ledger_models'];fm=app.extensions['finance_models']
            account=fm['account'].query.first();period=fm['period'].query.first()
            journal=lm['journal'](token=secrets.token_urlsafe(20),fingerprint='meaning-matrix',
                day=self.today,campus='North',kind='journal',period_id=period.id,actor='Fixture',actor_key='owner:1')
            db.session.add(journal);db.session.flush()
            for label,d,c in [('Income',0,130000),('Expense',5050,0),('Assets',124950,0)]:
                db.session.add(lm['line'](journal_id=journal.id,account_id=account.id,debit=d,credit=c,
                                          snapshot=dict(account_class=label)))
            db.session.add(self.ops['salary'](employee_id=1,month=self.today.strftime('%Y-%m'),
                earnings=125000,deductions=5000,net=120000,detail={},paid=10000,paid_date=self.today))
            db.session.commit()
        def ask(question):
            with self.c.session_transaction() as login: token=login['record_csrf']
            response=self.c.post('/owner-app/reports/ask',data=dict(
                _csrf=token,campus='North',question=question),follow_redirects=True)
            self.assertEqual(response.status_code,200)
            return response
        for key,(expected,questions) in matrix.items():
            for question in questions:
                with self.subTest(question=question,key=key):
                    response=ask(question)
                    self.assertEqual(response.request.args.get('report'),key)
                    self.assertEqual(response.request.args.get('campus'),'North')
                    self.assertIn(expected,response.get_data(as_text=True))
        for question,key in (
            ('School strength report','student-strength'),('امتحان کا شیڈول دکھائیں','date-sheets'),
            ('Can I see the books trial balance?','ledger-trial'),('خریداری کی درخواستیں دکھائیں','req-reports'),
            ('Open the staff SMS report','staff-sms'),('فیس آڈٹ دکھائیں','finance-fee-audit'),
            ('Please show the parent app activity report','parent-adoption'),
            ('آج داخلے کی پوچھ گچھ دکھائیں','admission-queries'),
        ):
            with self.subTest(question=question,key=key):
                response=ask(question)
                self.assertEqual(response.request.args.get('report'),key)
                self.assertIn(b'class="report-answer"',response.data)
                if key not in ('student-strength','admission-queries'):
                    self.assertIn(b'data-report-source',response.data)
        response=ask('New admissions and income today')
        self.assertIn(b'more than one report',response.data)
        self.assertNotIn(b'<dt>Total admissions</dt>',response.data)
        self.assertNotIn(b'<dt>Posted income</dt>',response.data)
        self.assertIn('ہیلپ سینٹر کی رہنمائی',ask('فیس کیسے وصول کریں؟').get_data(as_text=True))
        self.assertNotIn(b'1,000.25',ask('Are refunded fees shown today?').data)

    def test_schedule_questions_read_papers_for_requested_day_campus_and_class(self):
        from unittest.mock import patch
        import owner_app
        from urllib.parse import parse_qs,urlsplit
        day=date(2026,12,8)
        W=self.ops['workflow']
        def add(subject,campus,cls,when,status='Active'):
            db.session.add(W(kind='date-sheets',status=status,data=dict(
                name='Fictional date sheet',campus=campus,class_name=cls,
                papers=[dict(subject=subject,date=when,time='09:15')])))
        with self.tenant():
            add('Today Algebra','North','Three','2026-12-08')
            add('Yesterday Science','North','Three','2026-12-07')
            add('Tomorrow Urdu','North','Three','2026-12-09')
            add('Other Class Fiction','North','Four','2026-12-09')
            add('Later Geography','North','Three','2026-12-15')
            add('South History','South','Three','2026-12-09')
            add('Old Cancelled Biology','North','Three','2026-12-09','Cancelled')
            db.session.commit()
        with self.tenant(1):
            add('Other School Literature','North','Three','2026-12-09')
            db.session.commit()
        def ask(question,campus='North',client=None):
            client=client or self.c
            with client.session_transaction() as state:token=state['record_csrf']
            r=client.post('/owner-app/reports/ask',data=dict(
                question=question,campus=campus,_csrf=token),follow_redirects=True)
            self.assertEqual(r.status_code,200)
            return r

        with patch.object(owner_app,'school_today',return_value=day):
            for question in ('اج کون سا پیپر تھا اسکول کا','آج اسکول میں کون سا پرچہ تھا؟',
                             'آج کون سا پیپر ہے؟','Aaj school ka konsa paper tha?','What paper was scheduled today?'):
                with self.subTest(question=question):
                    result=ask(question)
                    self.assertEqual(result.request.args.get('date_from'),'2026-12-08')
                    self.assertIn('Today Algebra',result.get_data(as_text=True))
                    self.assertIn(b'09:15',result.data)
                    self.assertNotIn(b'Tomorrow Urdu',result.data)
                    self.assertNotIn(b'Yesterday Science',result.data)
            future=ask('Next exam tomorrow for class three')
            self.assertEqual(future.request.args.get('date_from'),'2026-12-09')
            self.assertEqual(future.request.args.get('class_name'),'Three')
            self.assertIn(b'Tomorrow Urdu',future.data)
            for different in (b'Other Class Fiction',b'Other School Literature',b'South History',
                              b'Later Geography',b'Old Cancelled Biology',b'Today Algebra'):
                self.assertNotIn(different,future.data)
            detail=future.get_data(as_text=True).split('class="details-link" href="',1)[1].split('"',1)[0]
            import html
            detail=html.unescape(detail)
            args=parse_qs(urlsplit(detail).query)
            self.assertEqual(args['campus'],['North']);self.assertEqual(args['class_name'],['Three'])
            self.assertEqual(args['date_from'],['2026-12-09'])
            full=self.c.get(detail)
            self.assertEqual(full.status_code,200)
            self.assertIn(b'Tomorrow Urdu',full.data);self.assertNotIn(b'Other Class Fiction',full.data)
            self.assertNotIn(b'Later Geography',full.data)
            for q,result in (('کل کون سا پیپر تھا؟',b'Yesterday Science'),
                             ('کل کون سا پیپر ہے؟',b'Tomorrow Urdu'),
                             ('Kal konsa paper hai?',b'Tomorrow Urdu'),
                             ('کل کون سا پیپر ہوگا؟',b'Tomorrow Urdu'),
                             ('Next exam on 09/12/2026',b'Tomorrow Urdu'),
                             ('Which papers are scheduled next week?',b'Later Geography'),
                             ('Next paper at South campus tomorrow',b'South History')):
                with self.subTest(question=q):
                    self.assertIn(result,ask(q).data)
            empty=ask('What paper is scheduled on 2026-12-10?')
            self.assertIn(b'No papers are saved',empty.data);self.assertNotIn(b'Later Geography',empty.data)
            ambiguous=ask('کل کا پیپر بتائیں')
            self.assertIn('واضح مدت',ambiguous.get_data(as_text=True))
            self.assertNotIn(b'Tomorrow Urdu',ambiguous.data);self.assertNotIn(b'Yesterday Science',ambiguous.data)
            invalid=ask('Next exam tomorrow for Class Unknown')
            self.assertIn(b'Use the class name saved for this campus',invalid.data)
            self.assertNotIn(b'Tomorrow Urdu',invalid.data)
            self.assertIn(b'Use two dates for a range',ask('Expenses tomorrow').data)
            sheet=ask('ڈیٹ شیٹ دکھائیں')
            self.assertEqual(sheet.request.args.get('report'),'date-sheets')
            self.assertIn(b'data-report-source',sheet.data)
            self.assertIn(b'campus=North',sheet.data)
            other=ask('Next exam tomorrow',client=self.login(1))
            self.assertIn(b'Other School Literature',other.data)
            self.assertNotIn(b'Tomorrow Urdu',other.data)

    def test_cross_school_data_preferences_and_owner_only(self):
        other=self.login(1);r,_=self.page('/owner-app/report/active-students',other);self.assertIn(b'OWNER-B pupil',r.data);self.assertNotIn(b'OWNER-A pupil',r.data)
        self.assertEqual(self.post(action='favourite',key='active-students',version='0').status_code,302)
        _,ctx=self.page('/owner-app/reports',other);self.assertEqual(ctx['owner_pref']['favourites'],[])
        self.assertIn(app.test_client().get('/owner-app').status_code,(302,403))
        with self.c.session_transaction() as s:s['staff_id']=99
        self.assertIn(self.c.get('/owner-app').status_code,(302,403))
    def test_preferences_csrf_conflicts_campus_and_persistence(self):
        self.assertEqual(self.c.post('/owner-app/preferences',data=dict(action='pin',key='active-students',version='0')).status_code,400)
        self.assertEqual(self.post(action='pin',key='active-students',version='0').status_code,302)
        self.assertEqual(self.post(action='favourite',key='active-students',version='0').status_code,409)
        self.assertEqual(self.post(action='favourite',key='active-students',version='1').status_code,302)
        self.assertEqual(self.post(action='widgets',widgets=['active-students','attendance-donut'],version='2').status_code,302)
        self.assertEqual(self.post(action='campus',campus='South',version='3').status_code,302)
        _,ctx=self.page();self.assertEqual(ctx['owner_campus'],'South');self.assertEqual(ctx['summaries']['active-students']['value'],1)
        fresh=self.login();_,ctx=self.page(client=fresh);self.assertIn('active-students',ctx['owner_pref']['pinned']);self.assertIn('active-students',ctx['owner_pref']['favourites']);self.assertEqual(len(ctx['owner_pref']['widgets']),2)
        self.assertEqual(self.post(action='reminder',text='<script>Fictional task</script>',due=str(self.today),version='3').status_code,302)
        r,ctx=self.page('/owner-app/reminders');self.assertIn(b'&lt;script&gt;Fictional task',r.data)
        key=ctx['owner_pref']['reminders'][0]['id'];self.assertEqual(self.post(action='done',key=key,version='4').status_code,302)
        _,ctx=self.page('/owner-app/notifications');self.assertEqual(ctx['reminders'],[])
    def test_attendance_notifications_acknowledge_only_displayed_revisions(self):
        _,ctx=self.page('/owner-app/notifications?campus=North');events=ctx['events'];student=next(e for e in events if e['key'].startswith('owner-attendance:student:'));self.assertIn('1 active records',student['detail'])
        with self.c.session_transaction() as s:csrf=s['record_csrf']
        def read(items):return self.c.post('/owner-app/notifications/read?campus=North',data=dict(_csrf=csrf,items=json.dumps(items)))
        self.assertEqual(read([student]).status_code,204)
        _,ctx=self.page('/owner-app/notifications?campus=North');self.assertTrue(next(e for e in ctx['events'] if e['key']==student['key'])['read'])
        with self.tenant():
            db.session.add(self.ops['daily'](kind='student',person_id=2,day=self.today,status='Present'));db.session.query(self.ops['daily']).filter_by(kind='student',person_id=1,day=self.today).delete();db.session.commit()
        self.assertEqual(read([student]).status_code,204)
        _,ctx=self.page('/owner-app/notifications?campus=North');current=next(e for e in ctx['events'] if e['key']==student['key']);self.assertFalse(current['read']);self.assertNotEqual(current['revision'],student['revision'])
        self.assertEqual(read([dict(key='fake',revision='fake')]).status_code,204)
    def test_approval_counts_real_statuses_and_feedback_scope(self):
        _,ctx=self.page('/owner-app/approvals?campus=North');self.assertEqual(len(ctx['rows']),2);self.assertEqual({r['group'] for r in ctx['rows']},{'Students','Employees'})
        _,ctx=self.page('/owner-app/approvals?campus=South&state=Approved');self.assertEqual(len(ctx['rows']),1)
        _,ctx=self.page('/owner-app/connect?campus=North');self.assertEqual(ctx['feedback']['complaint']['total'],1)
        _,ctx=self.page('/owner-app/connect?campus=South');self.assertEqual(ctx['feedback']['complaint']['total'],0)
        browser=self.login(bound=False);r=browser.get('/workspace/dashboard');self.assertIn(b'class="workspace-navigation"',r.data)
        r=self.c.get('/workspace/general/parents');self.assertIn(b'owner-embed.css',r.data)

    def test_direct_leave_review_and_decision_is_scoped_and_not_repeated(self):
        Leave=app.extensions['general_leave_model']
        with self.tenant():
            row=Leave(institute_scope=self.schools[0][1],student_id=1,from_date=self.today,to_date=self.today,leave_type='Sick Leave',reason='Fictional leave request')
            db.session.add(row);db.session.flush();lid=row.id;db.session.commit()
        path='/owner-app/approvals/student-leave/'+str(lid)
        r,_=self.page('/owner-app/approvals?campus=North')
        self.assertIn(path.encode(),r.data)
        r,_=self.page(path+'?campus=North')
        self.assertIn(b'Fictional leave request',r.data);self.assertIn(b'name="decision" value="Approved"',r.data);self.assertNotIn(b'<iframe',r.data)
        self.assertEqual(self.c.get(path+'?campus=South').status_code,404)
        other=self.login(1);self.assertEqual(other.get(path).status_code,404)
        self.assertEqual(self.c.post(path,data=dict(decision='Approved')).status_code,400)
        with self.c.session_transaction() as s:csrf=s['record_csrf']
        self.assertEqual(self.c.post(path,data=dict(_csrf=csrf,campus='South',decision='Approved')).status_code,404)
        self.assertEqual(self.c.post(path,data=dict(_csrf=csrf,campus='North',decision='Approved',comment='Fictional note')).status_code,302)
        self.assertEqual(self.c.post(path,data=dict(_csrf=csrf,campus='North',decision='Rejected')).status_code,409)
        r,_=self.page(path+'?campus=North');self.assertIn(b'Fictional note',r.data);self.assertNotIn(b'name="decision"',r.data)
        with self.tenant():
            row=db.session.get(Leave,lid);self.assertEqual(row.status,'Approved')
            self.assertEqual(self.ops['audit'].query.filter_by(action='Decide student leave').count(),1)

if __name__=='__main__':unittest.main()

