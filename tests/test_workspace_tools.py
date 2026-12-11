"""Private schools, real human support, authorised notices and bounded assistant."""
import hashlib,hmac,io,json,re,secrets,time,unittest,wave
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch
from flask import g
from werkzeug.security import generate_password_hash
import test_messaging as messaging_tests
from app import app,db,Student
from school_clock import school_today
import urllib.request

class WorkspaceToolsTests(unittest.TestCase):
    password=messaging_tests.MessagingTests.password
    def setUp(self):
        messaging_tests.MessagingTests.setUp(self)
        def move():
            d=self.rm['student'].query.filter_by(student_id=2).one();d.data={**d.data,'campus':'South'}
        self.tenant(move)
        # These tests exercise support/message unread counts in isolation.
        # Explicitly opt out of automatic financial reports for this fixture.
        Setting=app.extensions['school_settings_models']['setting']
        self.tenant(lambda:db.session.add(Setting(key='automatic-owner-reports',data={'fee-received':dict(enabled=False,frequency='daily',time='20:00')})))
    tearDown=messaging_tests.MessagingTests.tearDown;tenant=messaging_tests.MessagingTests.tenant;csrf=messaging_tests.MessagingTests.csrf;login=messaging_tests.MessagingTests.login;post=messaging_tests.MessagingTests.post;policy=messaging_tests.MessagingTests.policy
    def vendor(self):
        V=app.extensions['vendor_models']['owner'];db.session.add(V(id=1,email='vendor@example.invalid',password_hash=generate_password_hash(self.password)));db.session.commit()
        c=app.test_client();c.get('/vendor/login');r=self.post('/vendor/login',dict(email='vendor@example.invalid',password=self.password),c);self.assertEqual(r.status_code,302);return c
    def ticket(self,c=None,**changes):
        data=dict(token=secrets.token_urlsafe(32),subject='Fictional issue',body='Cannot open an attendance form.',category='Technical',priority='Normal',campus='North');data.update(changes)
        r=self.post('/workspace/support/new',data,c);self.assertEqual(r.status_code,302,r.data[:300]);return r.location
    def ask(self,c=None,**changes):
        data=dict(token=secrets.token_urlsafe(32),question='Fee plan kaise banate hain?',action='guide');data.update(changes);return self.post('/workspace/assistant/ask',data,c)
    def grant(self):
        def f():
            staff=db.session.get(self.Staff,1);staff.data={**staff.data,'permissions':{**staff.data['permissions'],'assistant.view':['North'],'support.view':['North'],'support.create':['North'],'admissions.view':['North'],'admissions.approve':['North']}}
        self.tenant(f)
    def test_header_routes_and_guide_mode_history_idempotency(self):
        self.assertIn(b'data-assistant-open',self.c.get('/workspace/dashboard').data)
        for path in ('/workspace/assistant','/workspace/support','/workspace/notifications','/workspace/notifications/page'):
            self.assertEqual(self.c.get(path).status_code,200,path)
        token=secrets.token_urlsafe(32);r=self.ask(token=token);self.assertEqual(r.status_code,200,r.data);self.assertEqual(r.json['answer']['mode'],'Guide');self.assertTrue(r.json['answer']['links'])
        self.assertEqual(self.ask(token=token).json,r.json);self.assertEqual(self.ask(token=token,question='Changed').status_code,422)
        cid=r.json['chat_id'];self.assertEqual(len(self.c.get('/workspace/assistant/chats/'+cid).json['turns']),2)
        self.assertEqual(len(self.c.get('/workspace/assistant/history').json['chats']),1)
        self.assertEqual(app.test_client().get('/workspace/assistant/history').status_code,302)
        self.assertEqual(self.c.post('/workspace/assistant/ask',data={'question':'fee'}).status_code,400)
    def test_unauthenticated_tool_fetch_does_not_replace_the_browser_session(self):
        background = app.test_client(use_cookies=False)
        headers = {'Accept': 'application/json'}
        for method, path in (
            ('GET', '/workspace/notifications'),
            ('GET', '/workspace/assistant/history'),
            ('POST', '/workspace/assistant/ask'),
        ):
            with self.subTest(path=path):
                response = background.open(path, method=method, headers=headers)
                self.assertEqual(response.status_code, 401)
                self.assertIn('Sign in', response.json['error'])
                self.assertNotIn('Set-Cookie', response.headers)
        self.assertEqual(self.ask().status_code, 200)
    def test_chat_tenant_and_actor_isolation(self):
        cid=self.ask().json['chat_id'];self.grant();teacher=self.login('teacher1');self.assertEqual(teacher.get('/workspace/assistant/chats/'+cid).status_code,404)
        self.H['provision']('MSG-TWO','Second fictional','owner@example.invalid',self.password);other=self.login(code='MSG-TWO');self.assertEqual(other.get('/workspace/assistant/chats/'+cid).status_code,404);self.assertEqual(other.get('/workspace/assistant/history').json['chats'],[])
    def test_staff_live_counts_campus_scope_and_access_revocation(self):
        self.grant();teacher=self.login('teacher1')
        r=self.ask(teacher,action='students',question='Student counts');self.assertEqual(r.status_code,200,r.data);self.assertIn('Active: 1',r.json['answer']['body']);self.assertNotIn('Fictional child',r.json['answer']['body'])
        self.assertEqual(self.ask(teacher,action='fees',question='Fees').status_code,403)
        self.assertEqual(self.ask(teacher,action='delete',question='Delete').status_code,422)
        cid=r.json['chat_id']
        self.tenant(lambda:setattr(db.session.get(self.Staff,1),'data',dict(role='Teacher',campuses=['North'],permissions={'assistant.view':['North']})))
        self.assertEqual(teacher.get('/workspace/assistant/chats/'+cid).status_code,302)
    def test_no_staff_permission_does_not_expose_help_or_stats(self):
        teacher=self.login('teacher1');self.assertEqual(teacher.get('/workspace/assistant/history').status_code,403);self.assertEqual(teacher.get('/workspace/support').status_code,403)
        self.assertNotIn(b'data-assistant-open',teacher.get('/workspace/dashboard').data)
    def test_live_fee_and_attendance_correct_units(self):
        today=datetime.now(ZoneInfo('Asia/Karachi')).date()
        def seed():
            db.session.add(self.ops['bill'](student_id=1,month=today.strftime('%Y-%m'),due=today,lines=[{'amount':12345}],paid=2000,discount=345));db.session.add(self.ops['daily'](kind='student',person_id=1,day=today,status='Present'))
        self.tenant(seed)
        r=self.ask(action='fees',question='Fee balance');self.assertIn('123.45',r.json['answer']['body']);self.assertIn('100.00',r.json['answer']['body']);self.assertIn('Net payable PKR: 120.00',r.json['answer']['body']);self.assertIn('Paid PKR: 20.00',r.json['answer']['body'])
        self.assertIn('Present: 1',self.ask(action='attendance',question='Today attendance').json['answer']['body'])
    def test_guide_information_is_central_and_activation_is_disabled(self):
        self.assertEqual(self.c.get('/vendor/assistant').status_code,302);v=self.vendor()
        page=v.get('/vendor/assistant');self.assertEqual(page.status_code,200);self.assertIn(b'No AI credits',page.data);self.assertNotIn(b'name="model"',page.data)
        r=self.post('/vendor/assistant',dict(version='0',model='gpt-5-mini',enabled='1'),v);self.assertEqual(r.status_code,403)
        P=app.extensions['assistant_models']['policy'];self.assertIsNone(db.session.get(P,1))
    def legacy_policy(self):
        P=app.extensions['assistant_models']['policy'];db.session.add(P(id=1,enabled=True,model='gpt-5-mini'));db.session.commit()
    def test_guide_ignores_legacy_ai_policy_and_never_calls_network(self):
        self.legacy_policy();token=secrets.token_urlsafe(32)
        with patch('urllib.request.OpenerDirector.open',side_effect=AssertionError('External network is not permitted')) as network:
            r=self.ask(token=token);self.assertEqual(r.json['answer']['mode'],'Guide');self.assertEqual(self.ask(token=token).json,r.json);network.assert_not_called()
        self.assertEqual(self.c.get('/workspace/assistant/history').json['mode'],'Guide');self.assertFalse(self.c.get('/workspace/assistant/history').json['provider_enabled'])
    def test_live_summary_and_guide_do_not_write_external_budgets(self):
        self.legacy_policy();B=app.extensions['assistant_models']['budget']
        with patch('urllib.request.OpenerDirector.open',side_effect=AssertionError('External network is not permitted')) as network:
            self.assertEqual(self.ask().json['answer']['mode'],'Guide');self.assertEqual(self.ask(action='students',question='counts').json['answer']['mode'],'Live summary');network.assert_not_called()
        self.assertEqual(B.query.count(),0)
    def test_support_real_owner_reply_files_read_and_no_stale_reply(self):
        path=self.ticket(attachments=(io.BytesIO(b'%PDF-1.4\nfictional'),'issue.pdf'));v=self.vendor();self.assertIn(b'Fictional issue',v.get('/vendor/support').data)
        tid=path.rsplit('/',1)[-1];S=app.extensions['support_models'];ticket=db.session.get(S['ticket'],tid);version=ticket.version;fid=S['file'].query.one().id
        self.assertEqual(self.c.get(path+'/files/'+str(fid)).status_code,200)
        self.assertEqual(self.post('/vendor/support/'+tid+'/reply',dict(token=secrets.token_urlsafe(32),version=str(version),body='Human answer',status='Waiting for School'),v).status_code,302)
        page=self.c.get(path);self.assertIn(b'Human Support',page.data);version=db.session.get(S['ticket'],tid).version;last=S['reply'].query.order_by(S['reply'].id.desc()).first().id
        self.assertEqual(self.post(path+'/read',dict(last=last)).status_code,204);self.assertEqual(db.session.get(S['ticket'],tid).version,version)
        self.assertEqual(self.post(path+'/reply',dict(token=secrets.token_urlsafe(32),version=str(version),body='Thanks',status='Resolved')).status_code,302)
    def test_whatsapp_ticket_guide_human_reply_and_unlink(self):
        config={
            'SUPPORT_WHATSAPP_APP_SECRET':'mock-webhook-secret',
            'SUPPORT_WHATSAPP_VERIFY_TOKEN':'mock-verification',
            'SUPPORT_WHATSAPP_NUMBER':'15550001000',
            'SUPPORT_WHATSAPP_PHONE_NUMBER_ID':'123456',
            'SUPPORT_WHATSAPP_ACCESS_TOKEN':'mock-access-token',
            'SUPPORT_WHATSAPP_GRAPH_VERSION':'v25.0',
        }
        endpoint='/webhooks/support/whatsapp'
        client=app.test_client()
        phone='15550001001'
        def webhook(ident,body,sender=phone,number='123456',signed=True):
            msg=dict(id=ident,type='text',text={'body':body},timestamp=str(int(time.time())))
            msg['from']=sender
            value=dict(metadata=dict(phone_number_id=number),messages=[msg])
            payload=dict(object='whatsapp_business_account',entry=[dict(changes=[dict(field='messages',value=value)])])
            raw=json.dumps(payload).encode()
            signature='sha256='+hmac.new(config['SUPPORT_WHATSAPP_APP_SECRET'].encode(),raw,hashlib.sha256).hexdigest()
            return client.post(endpoint,data=raw,headers={'X-Hub-Signature-256':signature if signed else 'forged'})
        S=app.extensions['support_models']
        self.assertEqual(client.get(endpoint).status_code,404)
        with patch.dict(app.config,config),patch('support_whatsapp.urlopen') as send:
            verify={'hub.mode':'subscribe','hub.verify_token':'mock-verification','hub.challenge':'12345'}
            self.assertEqual(client.get(endpoint,query_string=verify).data,b'12345')
            issued=self.post('/workspace/support/whatsapp-link',{'action':'link'})
            code=re.search(rb'LINK [A-Za-z0-9_-]{24}',issued.data)[0].decode()
            self.assertEqual(webhook('bad',code,signed=False).status_code,403)
            self.assertEqual(webhook('wrong-id',code,number='654321').status_code,200)
            self.assertEqual(webhook('before-link','Payroll Deduction Policy').status_code,200)
            self.assertEqual(S['ticket'].query.count(),0)
            self.assertEqual(webhook('link',code).status_code,200)
            self.assertEqual(webhook('reuse',code,sender='15550001002').status_code,200)
            self.assertEqual(webhook('wrong-owner','Payroll Deduction Policy',sender='15550001002').status_code,200)
            self.assertEqual(webhook('inbound','Payroll Deduction Policy').status_code,200)
            self.assertEqual(webhook('inbound','Payroll Deduction Policy').status_code,200)
            row=S['ticket'].query.one()
            tid=row.id
            self.assertEqual(S['reply'].query.count(),2)
            path='/workspace/support/'+tid
            self.assertIn(b'InstituteAxis Guide',self.c.get(path).data)
            events=self.c.get('/workspace/notifications').json['events']
            self.assertTrue(any(e['url']==path and e['title']=='WhatsApp question answered' for e in events))
            owner_page=self.c.get('/owner-app/open/support',query_string={'ticket':tid})
            self.assertIn(path.encode(),owner_page.data)
            self.assertEqual(client.get(path).status_code,302)
            self.assertEqual(send.call_count,1)
            self.assertIn(b'Talk to support',self.c.get(path).data)
            row=db.session.get(S['ticket'],tid)
            self.assertEqual(self.post(path+'/resolution',dict(version=str(row.version),resolution='request-help')).status_code,302)
            row=db.session.get(S['ticket'],tid)
            self.assertEqual(row.status,'Open')
            payload=json.loads(send.call_args.args[0].data)
            self.assertEqual(payload['to'],phone)
            self.assertNotIn('Payroll Deduction Policy',payload['text']['body'])
            vendor=self.vendor()
            row=db.session.get(S['ticket'],tid)
            reply=dict(token=secrets.token_urlsafe(32),version=str(row.version),body='Human answer',status='Waiting for School')
            self.assertEqual(self.post('/vendor/support/'+tid+'/reply',reply,vendor).status_code,302)
            self.assertEqual(self.post('/vendor/support/'+tid+'/reply',reply,vendor).status_code,302)
            self.assertEqual(send.call_count,2)
            events=self.c.get('/workspace/notifications').json['events']
            self.assertTrue(any(e['url']==path and e['title']=='Software owner replied' for e in events))
            for action,state in [('resolved','Resolved'),('reopen','Open')]:
                row=db.session.get(S['ticket'],tid)
                self.assertEqual(self.post(path+'/resolution',dict(version=str(row.version),resolution=action)).status_code,302)
                self.assertEqual(db.session.get(S['ticket'],tid).status,state)
            today=school_today()
            def receipts(amount,second=False):
                if second:
                    db.session.add(Student(id=1,admission_no='OTHER',name='Other school pupil',class_name='One',status='Active'))
                    db.session.flush()
                bill=self.ops['bill'](student_id=1,month=today.strftime('%Y-%m'),due=today,lines=[{'amount':9999999}])
                db.session.add(bill)
                db.session.flush()
                for value,day,voided in [(amount,today,False),(999999,today,True),(75000,today-timedelta(days=1),False)]:
                    db.session.add(self.ops['receipt'](student_id=1,bill_id=bill.id,amount=value,discount=2500,
                        day=day,voided=voided,account='Cash',token=secrets.token_urlsafe(12)))
                if not second:
                    detail=self.rm['student'].query.filter_by(student_id=1).one()
                    detail.data={**detail.data,'admission_date':str(today)}
            self.tenant(lambda:receipts(125050))
            other=self.H['provision']('MSG-TWO','Other fictional institute','other@example.invalid',self.password).id
            self.tenant(lambda:receipts(8888800,second=True),other)
            question='آج کتنی فیس آئی ہے؟'
            def latest_answer():
                return json.loads(send.call_args.args[0].data)['text']['body']
            self.assertEqual(webhook('reports-off',question).status_code,200)
            self.assertNotIn('1,250.50',latest_answer())
            self.assertEqual(self.post('/workspace/support/whatsapp-link',{'action':'reports-enable'}).status_code,302)
            self.assertEqual(webhook('fee-today',question).status_code,200)
            body=latest_answer()
            for value in ('1,250.50','25.00',str(today),'daily-fees'):
                self.assertIn(value,body)
            for value in ('88,888','9,999','750.00','Fictional child','Other school pupil'):
                self.assertNotIn(value,body)
            after=send.call_count
            self.assertEqual(webhook('fee-today',question).status_code,200)
            self.assertEqual(send.call_count,after)
            self.assertEqual(webhook('fee-today-en','How much fee was collected today?').status_code,200)
            english=latest_answer()
            self.assertIn('Received: PKR 1,250.50',english)
            self.assertEqual(english.split('Detailed report: ')[-1],body.split('تفصیلی رپورٹ: ')[-1])
            self.assertEqual(webhook('fee-yesterday','fees received yesterday').status_code,200)
            self.assertIn('750.00',latest_answer())
            self.assertEqual(webhook('admissions-today','آج کوئی داخلہ ہوا؟').status_code,200)
            self.assertIn('کل داخلے: 1',latest_answer())
            self.assertEqual(webhook('report-link','Individual Attendance Report').status_code,200)
            self.assertIn('/owner-app/whatsapp-report/individual-attendance',latest_answer())
            self.assertEqual(webhook('report-link-ur','انفرادی حاضری رپورٹ بھیج دیں').status_code,200)
            self.assertIn('انفرادی حاضری رپورٹ',latest_answer())
            self.assertIn('/owner-app/whatsapp-report/individual-attendance',latest_answer())
            href=body.split('https://schoolflow-phase1.onrender.com')[-1]
            self.assertTrue(self.c.get(href).location.startswith('/workspace/reports/fees/daily-fees?'))
            guest=app.test_client()
            self.assertEqual(guest.get(href).location,'/auth/institute')
            self.assertEqual(guest.get('/auth/institute').status_code,200)
            self.assertEqual(self.post('/auth/institute',{'code':'MSG-ONE'},guest).status_code,302)
            login=self.post('/auth/login',{'email':'owner@example.invalid','password':self.password},guest)
            self.assertEqual(login.location,href)
            self.assertTrue(guest.get(href).location.startswith('/workspace/reports/fees/daily-fees?'))
            self.assertEqual(self.post('/workspace/support/whatsapp-link',{'action':'reports-disable'}).status_code,302)
            self.assertEqual(webhook('after-off',question).status_code,200)
            self.assertNotIn('1,250.50',latest_answer())
            self.assertEqual(self.post('/workspace/support/whatsapp-link',{'action':'disconnect'}).status_code,302)
            self.assertEqual(webhook('after-unlink','Another question').status_code,200)
            self.assertEqual(S['reply'].query.count(),3)

    def test_support_voice_only_message(self):
        recording=io.BytesIO()
        with wave.open(recording,'wb') as wav:
            wav.setparams((1,2,8000,0,'NONE','not compressed'))
            wav.writeframes(b'\0'*16000)
        recording.seek(0)
        path=self.ticket(body='',voice=(recording,'voice.wav'))
        page=self.c.get(path)
        self.assertIn(b'Voice note attached.',page.data)
        self.assertIn(b'Download voice.wav',page.data)

    def test_support_school_actor_isolation_and_vendor_expiry(self):
        path=self.ticket();self.grant();teacher=self.login('teacher1');self.assertEqual(teacher.get(path).status_code,404)
        self.H['provision']('MSG-TWO','Second fictional','owner@example.invalid',self.password);other=self.login(code='MSG-TWO');self.assertEqual(other.get(path).status_code,404)
        self.assertEqual(self.c.get('/vendor/support').status_code,302);v=self.vendor()
        with v.session_transaction() as s:s['vendor_signed_at']=time.time()-4000
        self.assertEqual(v.get('/vendor/support').status_code,302)
    def test_support_exact_create_retry_and_validation(self):
        data=dict(token=secrets.token_urlsafe(32),subject='Retry',body='Details',category='Technical',priority='Normal',campus='North');r=self.post('/workspace/support/new',data);self.assertEqual(r.status_code,302);self.assertEqual(self.post('/workspace/support/new',data).location,r.location)
        self.assertEqual(self.post('/workspace/support/new',{**data,'body':'Different'}).status_code,422)
        self.assertEqual(self.c.post('/workspace/support/new',data=data).status_code,400)
        self.assertEqual(self.post('/workspace/support/new',{**data,'token':secrets.token_urlsafe(32),'attachments':(io.BytesIO(b'executable'),'bad.pdf')}).status_code,422)
    def test_demo_support_preview_cannot_send(self):
        app.config['PUBLIC_DEMO_ENABLED']=True;c=app.test_client();c.get('/auth/institute');r=self.post('/auth/demo',{},c);self.assertEqual(r.status_code,302)
        self.assertIn(b'Demo preview only',c.get('/workspace/support').data)
        self.assertEqual(self.post('/workspace/support/new',dict(token=secrets.token_urlsafe(32)),c).status_code,403)
    def test_notice_support_reply_revision_ack_and_read_all_race(self):
        path=self.ticket();tid=path.rsplit('/',1)[-1];S=app.extensions['support_models'];v=self.vendor()
        def reply(text):
            ver=db.session.get(S['ticket'],tid).version
            return self.post('/vendor/support/'+tid+'/reply',dict(token=secrets.token_urlsafe(32),version=str(ver),body=text,status='In Progress'),v)
        self.assertEqual(reply('First reply').status_code,302);data=self.c.get('/workspace/notifications').json;self.assertEqual(data['count'],1);old=data['events'][0]
        self.assertEqual(self.post('/workspace/notifications/read',dict(key=old['key'],revision=old['revision'])).status_code,204);self.assertEqual(self.c.get('/workspace/notifications').json['count'],0)
        self.assertEqual(reply('New reply').status_code,302)
        self.assertEqual(self.post('/workspace/notifications/read',dict(items=json.dumps([old]))).status_code,204);self.assertEqual(self.c.get('/workspace/notifications').json['count'],1)
        self.assertEqual(self.post('/workspace/notifications/read',dict(key=old['key'],revision=old['revision'])).status_code,409)
    def test_notice_waiting_approvals_scopes_and_no_names(self):
        self.grant();self.tenant(lambda:setattr(db.session.get(Student,1),'status','Waiting'));self.tenant(lambda:setattr(db.session.get(Student,2),'status','Waiting'))
        teacher=self.login('teacher1');r=teacher.get('/workspace/notifications');self.assertEqual(r.status_code,200,r.data);self.assertEqual(len(r.json['events']),1);self.assertNotIn('Fictional child',r.text);self.assertNotIn('South',r.text)
        second=self.login('teacher2');self.assertEqual(second.get('/workspace/notifications').json['events'],[])
    def test_notice_unread_message_disabled_account_and_inactive_child(self):
        def seed():
            C=self.M['conversation'];M=self.M['message'];db.session.add(C(id='fictional-conversation',campus='North',subject='Private subject',people={},first_actor='owner:1',second_actor='staff:1',student_id=1));db.session.flush();db.session.add(M(conversation_id='fictional-conversation',actor='staff:1',label='Teacher',role='Teacher',body='hello'))
        self.tenant(seed);r=self.c.get('/workspace/notifications');self.assertEqual(r.status_code,200,r.data);self.assertEqual(r.json['count'],1)
        self.policy(disabled=['owner:1']);self.assertEqual(self.c.get('/workspace/notifications').json['count'],0)
        self.policy(disabled=[]);self.tenant(lambda:setattr(db.session.get(Student,1),'status','Inactive'));self.assertEqual(self.c.get('/workspace/notifications').json['count'],0)
