"""Real institute/device state transitions; no SIM or real destination is contacted."""
import os,tempfile,time,unittest,hashlib
os.environ['DATABASE_URL']='sqlite:///:memory:'
from flask import g
from app import app,db,Student

class SmsGatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.old={key:app.config.get(key) for key in ('TESTING','IDENTITY_ENFORCE_IN_TESTS','INSTITUTE_DATABASE_DIR','PUBLIC_DEMO_ENABLED')}
        app.config.update(TESTING=True,IDENTITY_ENFORCE_IN_TESTS=True,INSTITUTE_DATABASE_DIR=self.tmp.name,PUBLIC_DEMO_ENABLED=False)
        self.ctx=app.app_context();self.ctx.push();db.drop_all();db.create_all();self.key='k'*43;self.M=app.extensions['sms_models']
        self.school=app.extensions['identity_helpers']['provision']('SMS-QA','Fictional SMS School','qa@example.invalid','Fictional-SMS-password-2026');self.school_id=self.school.id;self.school_scope=self.school.storage_key
        with app.test_request_context('/'):
            g.institute_engine=app.extensions['identity_helpers']['engine'](self.school_id)
            rm=app.extensions['record_models'];db.session.add(rm['settings'](category='campus',value='North',class_name=''))
            db.session.add(self.M['device'](name='Fictional school phone',campus='North',active=True,digest=hashlib.sha256(self.key.encode()).hexdigest()))
            db.session.add(self.M['job'](id='j'*43,source='fictional:1',device_id=1,generation=1,phone='+12025550123',text='Fictional test only'))
            db.session.commit();db.session.remove()
        self.c=app.test_client();self.headers={'X-Institute-Code':'SMS-QA','Authorization':'Bearer '+self.key}
    def tearDown(self):
        db.session.remove();db.drop_all();self.ctx.pop();app.config.update(self.old);self.tmp.cleanup()
    def call(self,action,data=None,headers=None,did=1):return self.c.post(f'/api/sms/devices/{did}/{action}',json={} if data is None else data,headers=self.headers if headers is None else headers)
    def heartbeat(self):
        response=self.call('heartbeat');self.assertEqual(response.status_code,200);self.headers['X-Device-Scope']=response.json['scope']
        self.assertEqual(response.json['school_scope'],self.school_scope)
        self.assertEqual(response.json['school_name'],'Fictional SMS School')
    def claim(self):
        self.heartbeat();response=self.call('claim');self.assertEqual(response.status_code,200);return response.json['job']
    def ref(self,job):return {key:job[key] for key in ('id','token')}
    def login(self):
        self.c.get('/auth/institute')
        with self.c.session_transaction() as session:token=session['record_csrf']
        self.c.post('/auth/institute',data={'_csrf':token,'code':'SMS-QA'})
        with self.c.session_transaction() as session:token=session['record_csrf']
        self.assertEqual(self.c.post('/auth/login',data={'_csrf':token,'email':'qa@example.invalid','password':'Fictional-SMS-password-2026'}).status_code,302)
        with self.c.session_transaction() as session:return session['record_csrf']
    def test_defaulter_due_sms_selected_students_and_verified_breakdown(self):
        from datetime import date
        with app.test_request_context('/'):
            g.institute_engine=app.extensions['identity_helpers']['engine'](self.school_id)
            rm=app.extensions['record_models'];ops=app.extensions['ops_models']
            students=[]
            for index in range(3):
                pupil=Student(admission_no=f'DUE-{index}',name=f'Fictional Pupil {index}',class_name='One',status='Active')
                db.session.add(pupil);db.session.flush()
                family=rm['family'](number=f'DUE-F-{index}',data={'phone':'+12025550123'})
                db.session.add(family);db.session.flush()
                db.session.add(rm['student'](student_id=pupil.id,family_id=family.id,data={'campus':'North' if index<2 else 'South'}))
                bill=ops['bill'](student_id=pupil.id,month='2026-10',due=date(2026,10,10),
                    lines=[dict(particular='Annual',amount=60000),dict(particular='Tuition',amount=40000)],
                    paid=25000,discount=5000)
                db.session.add(bill);db.session.flush()
                db.session.add(ops['receipt'](student_id=pupil.id,bill_id=bill.id,amount=25000,discount=5000,
                    day=date(2026,10,12),account='Cash',token=f'due-{index}',notes='[SF-LINES][[20000,5000],[5000,0]]'))
                students.append(pupil.id)
            # A prior mixed-head bill with unallocated receipt must not be guessed.
            legacy=ops['bill'](student_id=students[0],month='2026-09',due=date(2026,9,10),
                lines=[dict(particular='Annual',amount=20000),dict(particular='Tuition',amount=20000)],paid=10000)
            db.session.add(legacy);db.session.flush()
            db.session.add(ops['receipt'](student_id=students[0],bill_id=legacy.id,amount=10000,
                day=date(2026,9,10),account='Cash',token='due-legacy'))
            db.session.commit();db.session.remove()
        csrf=self.login()
        report=self.c.get('/workspace/reports/fees/defaulters?from=2026-10&to=2026-10')
        self.assertEqual(report.status_code,200)
        self.assertIn(b'Send Selected Due SMS',report.data)
        self.assertIn(b'Select All',report.data)
        self.assertIn(b'<th colspan="10" scope="row" class="report-total-screen-label no-print">',report.data)
        self.assertIn(b'<th colspan="9" scope="row" class="report-total-print-label">',report.data)
        self.assertNotIn(b'<td class="no-print"></td>',report.data)
        self.assertIn(b'value="'+str(students[0]).encode()+b'" aria-label="Select',report.data)
        path='/workspace/fee-defaulters-send?from=2026-10&to=2026-10'
        form={'_csrf':csrf,'sms_token':'d'*43,'student_ids':[str(students[0]),str(students[2])],'confirm':'yes'}
        self.assertEqual(self.c.post(path,data={**form,'_csrf':'wrong'}).status_code,400)
        for _ in range(2):
            response=self.c.post(path,data=form)
            self.assertEqual(response.status_code,303)
            self.assertIn('/workspace/reports/fees/defaulters?',response.headers['Location'])
        with app.test_request_context('/'):
            g.institute_engine=app.extensions['identity_helpers']['engine'](self.school_id)
            jobs=self.M['job'].query.filter(self.M['job'].source.like('fee-reminder:%')).all()
            self.assertEqual(len(jobs),1)
            job=jobs[0]
            self.assertEqual(job.state,'queued');self.assertEqual(job.phone,'+12025550123')
            self.assertIn('Annual: Rs. 350',job.text)
            self.assertIn('Tuition: Rs. 350',job.text)
            self.assertIn('Unallocated dues (head details unavailable): Rs. 300',job.text)
            self.assertTrue(job.text.endswith('Total Outstanding: Rs. 1,000'))
            self.assertNotIn('Fictional Pupil 1',job.text)
            db.session.remove()
        export=self.c.get('/workspace/reports/fees/defaulters?from=2026-10&to=2026-10&export=csv')
        self.assertNotIn(b'Send Selected Due SMS',export.data)

    def test_sms_report_uses_outbox_state_and_filters_without_sending(self):
        self.login()
        path='/workspace/message-log?view=sms-report'
        page=self.c.get(path)
        self.assertEqual(page.status_code,200)
        self.assertIn(b'SMS History',page.data)
        self.assertIn(b'Fictional test only',page.data)
        self.assertIn('no-store',page.headers.get('Cache-Control',''))
        self.assertNotIn(b'Fictional test only',self.c.get(path+'&state=sent').data)
        export=self.c.get(path+'&state=queued&export=csv')
        self.assertEqual(export.status_code,200)
        self.assertIn('text/csv',export.content_type)
        self.assertIn(b'Fictional test only',export.data)
        self.assertIn(b'Pending',export.data)
        self.assertNotIn(b'Fictional test only',self.c.get(path+'&q=NoSuchRecipient').data)
        self.assertEqual(self.c.get(path+'&from=2027-01-10&to=2027-01-01').status_code,422)
        self.assertEqual(self.c.get(path+'&state=invalid').status_code,422)
        self.assertIn(b'Communication Requests',self.c.get('/workspace/message-log').data)
        self.heartbeat()
        self.assertEqual(self.call('heartbeat').json['queued'],1)
    def test_authentication_scope_and_replay_do_not_implicitly_send(self):
        self.assertEqual(self.call('heartbeat',headers={}).status_code,401)
        self.heartbeat();wrong={**self.headers,'X-Device-Scope':'wrong'}
        self.assertEqual(self.call('claim',headers=wrong).status_code,409)
        job=self.call('claim').json['job'];self.assertEqual(job['state'],'claimed')
        self.assertEqual(self.call('claim').json['job']['token'],job['token'])
        self.assertEqual(self.call('result',{**self.ref(job),'state':'sent'}).status_code,409)
        self.assertEqual(self.call('start',self.ref(job)).status_code,200)
        self.assertEqual(self.call('start',self.ref(job)).status_code,409)
        self.assertIsNone(self.call('claim').json['job'])
        body={**self.ref(job),'state':'sent','detail':'Synthetic accepted callback'}
        self.assertFalse(self.call('result',body).json['replayed'])
        self.assertTrue(self.call('result',body).json['replayed'])
        self.assertEqual(self.call('result',{**body,'state':'failed'}).status_code,409)
        self.assertEqual(self.call('start',{'id':job['id'],'token':'غلط'}).status_code,403)
    def test_expired_pre_dispatch_claim_can_be_reclaimed_but_started_cannot(self):
        job=self.claim()
        with app.test_request_context('/'):
            g.institute_engine=app.extensions['identity_helpers']['engine'](self.school_id);stored=db.session.get(self.M['job'],job['id']);stored.expires=1;db.session.commit();db.session.remove()
        reclaimed=self.call('claim').json['job'];self.assertNotEqual(reclaimed['token'],job['token'])
        self.assertEqual(self.call('start',self.ref(job)).status_code,403)
        self.assertEqual(self.call('start',self.ref(reclaimed)).status_code,200)
        self.assertEqual(self.call('result',{**self.ref(reclaimed),'state':'unknown'}).status_code,200)
        self.assertIsNone(self.call('claim').json['job'])
    def test_rotation_suspension_and_wrong_school_cannot_dispatch(self):
        job=self.claim();token=self.login()
        self.assertEqual(self.c.post('/workspace/general/sms',data={'_csrf':token,'device_id':1,'action':'suspend'}).status_code,302)
        self.assertEqual(self.call('start',self.ref(job)).status_code,403)
        self.c.post('/workspace/general/sms',data={'_csrf':token,'device_id':1,'action':'activate'})
        response=self.c.post('/workspace/general/sms',data={'_csrf':token,'device_id':1,'action':'rotate'})
        self.assertEqual(response.status_code,200);self.assertNotIn(self.key.encode(),response.data)
        self.assertEqual(self.call('heartbeat').status_code,401)
        self.assertEqual(self.call('heartbeat',headers={**self.headers,'X-Institute-Code':'UNKNOWN-QA'}).status_code,401)
    def test_explicit_preview_release_deduplication_and_campus(self):
        with app.test_request_context('/'):
            g.institute_engine=app.extensions['identity_helpers']['engine'](self.school_id);rm=app.extensions['record_models'];ops=app.extensions['ops_models']
            f=rm['family'](number='QA',data={'phone':'+12025550123'});db.session.add(f);db.session.flush()
            s=Student(admission_no='SMS-1',name='Fictional SMS Pupil',class_name='One',status='Active');db.session.add(s);db.session.flush();db.session.add(rm['student'](student_id=s.id,family_id=f.id,data={'campus':'North'}))
            row=ops['workflow'](kind='message',status='Provider not configured',data={'audience':'parent','preferences':{'app_sms':True,'father_contact':True},'ids':[s.id],'messages':[{'person_id':s.id,'text':'Fictional preview','unresolved':[]}]});db.session.add(row);db.session.commit();wid=row.id;db.session.remove()
        token=self.login();path=f'/workspace/general/sms/release/{wid}'
        self.assertEqual(self.c.get(path+'?device_id=1').status_code,200)
        self.assertEqual(self.c.post(path,data={'_csrf':token,'device_id':1}).status_code,422)
        for i in range(2):self.assertEqual(self.c.post(path,data={'_csrf':token,'device_id':1,'confirm':'yes'}).status_code,302)
        with app.test_request_context('/'):
            g.institute_engine=app.extensions['identity_helpers']['engine'](self.school_id)
            self.assertEqual(self.M['job'].query.count(),2)
            row=db.session.get(ops['workflow'],wid);row.data={**row.data,'preferences':{'branded_sms':True,'father_contact':True}};db.session.commit();db.session.remove()
        self.assertEqual(self.c.post(path,data={'_csrf':token,'device_id':1,'confirm':'yes'}).status_code,422)
    def test_blaster_direct_queue_branding_and_repeat_submit(self):
        with app.test_request_context('/'):
            g.institute_engine=app.extensions['identity_helpers']['engine'](self.school_id)
            rm=app.extensions['record_models'];ops=app.extensions['ops_models']
            s=Student(admission_no='BLASTER-QA',name='Fictional Pupil',class_name='One',status='Active',phone='+12025550123')
            db.session.add(s);db.session.flush();sid=s.id
            db.session.add(rm['student'](student_id=sid,data={'campus':'North','section':'A'}))
            profile_model=app.extensions['institute_setup_models']['profile']
            profile=db.session.get(profile_model,1)
            if profile:profile.data={**profile.data,'name':'Fictional Campus School'}
            else:db.session.add(profile_model(id=1,data={'name':'Fictional Campus School'}))
            db.session.commit();db.session.remove()
        token=self.login();path='/workspace/messages'
        data={'_csrf':token,'action':'send_sms','send_token':'a'*43,'campus':'North','class_name':'One','section':'A','student_ids':str(sid),'father_contact':'on','app_sms':'on','message':'PTM at {school_name}.'}
        self.assertIn(b'Send SMS',self.c.get(path).data)
        for _ in range(2):self.assertEqual(self.c.post(path,data=data).status_code,302)
        with app.test_request_context('/'):
            g.institute_engine=app.extensions['identity_helpers']['engine'](self.school_id)
            row=ops['workflow'].query.filter_by(kind='message').one()
            self.assertEqual(row.status,'Queued for SMS App')
            self.assertEqual(row.data['messages'][0]['text'],'PTM at Fictional Campus School.')
            job=self.M['job'].query.filter(self.M['job'].source!='fictional:1').one()
            self.assertEqual((job.text,job.state,job.device_id),('PTM at Fictional Campus School.','queued',1))
            db.session.remove()
        self.assertEqual(self.c.post(path,data={**data,'send_token':'b'*43,'message':'PTM at {school_name}. Marks: {missing_marks}'}).status_code,422)
        with app.test_request_context('/'):
            g.institute_engine=app.extensions['identity_helpers']['engine'](self.school_id)
            self.assertEqual(self.M['job'].query.count(),2)
            self.assertEqual(ops['workflow'].query.filter_by(kind='message').count(),1)
            db.session.remove()
    def test_admission_and_challan_notices_use_the_existing_family_mobile(self):
        with app.test_request_context('/'):
            g.institute_engine = app.extensions['identity_helpers']['engine'](self.school_id)
            rm = app.extensions['record_models']
            for category, value in [('class_name', 'One'), ('section', 'A'), ('group_name', 'General'),
                                    ('academic_session', '2026-27'), ('fee_plan', 'QA Plan')]:
                db.session.add(rm['settings'](category=category, value=value, class_name=''))
            family = rm['family'](number='QA-FAMILY', data=dict(father='QA Guardian', phone='03001234567'))
            db.session.add(family)
            db.session.commit()
            family_id = family.id
            db.session.remove()

        form = dict(_csrf=self.login(), name='Fictional New Pupil', admission_no='QA-ADM', gender='Male',
                    admission_date='2026-12-16', family_mode='existing', family_id=family_id,
                    father='QA Guardian', father_cnic='QA-GUARDIAN', guardian_relation='Father',
                    phone='03007654321', campus='North', class_name='One', section='A',
                    group_name='General', academic_session='2026-27', fee_plan='QA Plan',
                    status='Active', app_sms='1', father_contact='1')
        admission = self.c.post('/records/student/new', data=form, follow_redirects=True)
        self.assertIn(b'1 admission confirmation SMS queued', admission.data)
        with app.test_request_context('/'):
            g.institute_engine = app.extensions['identity_helpers']['engine'](self.school_id)
            sid = Student.query.filter_by(admission_no='QA-ADM').one().id
            plan = app.extensions['student_fee_plan_model']
            db.session.add(plan(student_id=sid, effective='2026-12', data=dict(due_day=20,
                lines=[dict(particular='Tuition Fee', actual=350000, net=350000, discount=0, arrears=0)])))
            db.session.commit()
            db.session.remove()

        route = '/workspace/student-fee-plans/generate'
        self.assertIn(b'Generate &amp; Send SMS', self.c.get(route+'?month=2026-12').data)
        bill_form = dict(_csrf=form['_csrf'], month='2026-12', student_ids=sid, timing_mode='plan',
                         sms_action='send')
        self.assertIn(b'1 challan SMS queued', self.c.post(route, data=bill_form, follow_redirects=True).data)
        self.assertEqual(self.c.post(route, data=bill_form).status_code, 302)
        bill_form.pop('sms_action')
        self.assertEqual(self.c.post(route, data={**bill_form, 'month':'2027-01'}).status_code, 302)
        waiting = {**form, 'name':'Fictional Waiting Pupil', 'admission_no':'QA-WAIT', 'status':'Waiting'}
        self.assertEqual(self.c.post('/records/student/new', data=waiting).status_code, 302)
        self.heartbeat()
        notices = [job for job in self.call('pending').json['jobs'] if job['id'] != 'j' * 43]
        self.assertEqual(len(notices), 2)
        self.assertTrue(all(job['phone'] == '+923001234567' for job in notices))
        self.assertTrue(any('Admission confirmed for Fictional New Pupil' in job['text'] for job in notices))
        self.assertTrue(any('Amount due: Rs. 3,500.00\nDue date: 2026-12-20' in job['text'] for job in notices))
        with app.test_request_context('/'):
            g.institute_engine = app.extensions['identity_helpers']['engine'](self.school_id)
            waiting_id = Student.query.filter_by(admission_no='QA-WAIT').one().id
            db.session.remove()
        approved = self.c.post(f'/records/student/{waiting_id}/enroll',
                               data={'_csrf':form['_csrf'], 'action':'approve'}, follow_redirects=True)
        self.assertIn(b'1 admission confirmation SMS queued', approved.data)
        notices = self.call('pending').json['jobs']
        self.assertEqual(len(notices), 4)
        self.assertTrue(any('Admission confirmed for Fictional Waiting Pupil' in job['text'] for job in notices))

    def test_fee_receipt_request_queues_campus_sms_only_for_posted_payment(self):
        from datetime import date

        with app.test_request_context('/'):
            g.institute_engine = app.extensions['identity_helpers']['engine'](self.school_id)
            rm = app.extensions['record_models']
            ops = app.extensions['ops_models']
            student = Student(admission_no='RECEIPT-QA', name='Fictional Receipt Pupil',
                              class_name='One', status='Active', phone='+12025550123')
            db.session.add(student)
            db.session.flush()
            sid = student.id
            db.session.add(rm['student'](student_id=sid, data={'campus': 'North'}))
            bill = ops['bill'](student_id=sid, month='2026-12', due=date(2026, 12, 20),
                               lines=[dict(particular='Registration Fee', amount=200000),
                                      dict(particular='Tuition Fee', amount=350000),
                                      dict(particular='Annual Charges', amount=300000),
                                      dict(particular='Other', display_name='Library Fee', amount=25000)])
            older = ops['bill'](student_id=sid, month='2026-11', due=date(2026, 11, 20),
                                lines=[dict(particular='Tuition Fee', amount=50000)])
            db.session.add_all([bill, older])
            db.session.commit()
            bid = bill.id
            db.session.remove()

        data = dict(_csrf=self.login(), student_id=sid, bill_id=bid, mode='through',
                    token='receipt_sms_' + 'a' * 30, paid_date='2026-12-16',
                    account='Cash in Hand', action='send', app_sms='on', father_contact='on',
                    **{f'line_amount_{bid}_0': '2000', f'line_discount_{bid}_1': '100'})
        popup = self.c.post('/workspace/pay?payment_popup=1', data=data)
        self.assertEqual(popup.status_code, 302)
        self.assertEqual(popup.location, '/workspace/fees/payments?payment_popup=1')
        self.assertEqual(self.c.get(popup.location).data, b'')
        register = self.c.get('/workspace/fees/payments?bill_month=2026-12&campus=North')
        self.assertEqual(register.status_code, 200)
        self.assertIn(b'1 fee receipt SMS queued', register.data)
        self.assertIn(b'Fictional Receipt Pupil', register.data)
        self.heartbeat()
        pending = self.call('pending').json
        self.assertEqual(pending['total'], 2)
        receipt_sms = next(job for job in pending['jobs'] if job['id'] != 'j' * 43)
        self.assertEqual(receipt_sms['phone'], '+12025550123')
        self.assertEqual(receipt_sms['text'],
                         'Fictional SMS School\nFee receipt for Fictional Receipt Pupil\n'
                         'Paid: Rs. 2,000.00 on 2026-12-16\n\nUnpaid fees\n'
                         'Tuition Fee (2026-11): Rs. 500.00\n'
                         'Tuition Fee (2026-12): Rs. 3,400.00\n'
                         'Annual Charges (2026-12): Rs. 3,000.00\n'
                         'Library Fee (2026-12): Rs. 250.00\n\nTotal remaining balance: Rs. 7,150.00')

        self.assertEqual(self.c.post('/workspace/pay', data=data).status_code, 422)
        data.update(action='save', token='receipt_sms_' + 'b' * 30)
        del data[f'line_amount_{bid}_0'], data[f'line_discount_{bid}_1']
        data[f'line_amount_{bid}_1'] = '1000'
        self.assertEqual(self.c.post('/workspace/pay', data=data).status_code, 302)
        self.assertEqual(self.call('pending').json['total'], 2)

        with app.test_request_context('/'):
            g.institute_engine = app.extensions['identity_helpers']['engine'](self.school_id)
            db.session.get(self.M['device'], 1).active = False
            db.session.commit()
            db.session.remove()
        direct = self.c.post('/workspace/direct-payment', data={
            **data, 'action': 'send', 'token': 'receipt_sms_' + 'c' * 30,
            'number': sid, 'lookup': 'sid', f'amount_{bid}': '1000',
        }, follow_redirects=True)
        self.assertIn(b'Fee receipt SMS not queued', direct.data)
        self.assertIn(b'Communication Requests', direct.data)
        with app.test_request_context('/'):
            g.institute_engine = app.extensions['identity_helpers']['engine'](self.school_id)
            self.assertEqual(ops['receipt'].query.count(), 3)
            self.assertEqual(self.M['job'].query.count(), 2)
            rows = ops['workflow'].query.filter_by(kind='message').order_by(ops['workflow'].id).all()
            self.assertEqual([row.status for row in rows], ['Queued for SMS App', 'Pending SMS review'])
            self.assertIn('Paid: Rs. 1,000.00', rows[1].data['messages'][0]['text'])
            self.assertEqual(rows[1].data['fee_balance_details'],
                             '\nUnpaid fees\nTuition Fee (2026-11): Rs. 500.00\n'
                             'Tuition Fee (2026-12): Rs. 1,400.00\nAnnual Charges (2026-12): Rs. 3,000.00\n'
                             'Library Fee (2026-12): Rs. 250.00\n\nTotal remaining balance: Rs. 5,150.00')
            self.assertEqual(db.session.get(ops['bill'], bid).remaining, 465000)
            db.session.remove()

    def test_long_fee_breakdown_is_queued_in_ordered_parts_once(self):
        lines = [f'Fee head {i} (2026-12): Rs. 150.00' for i in range(50)]
        with app.test_request_context('/'):
            g.institute_engine = app.extensions['identity_helpers']['engine'](self.school_id)
            rm = app.extensions['record_models']
            workflow = app.extensions['ops_models']['workflow']
            student = Student(admission_no='MULTIPART-QA', name='Fictional Pupil',
                              class_name='One', status='Active', phone='+12025550123')
            db.session.add(student)
            db.session.flush()
            db.session.add(rm['student'](student_id=student.id, data={'campus': 'North'}))
            row = workflow(kind='message', status='Pending SMS review',
                           data=dict(subject='Fee receipt', audience='parent',
                                     preferences=dict(app_sms=True, father_contact=True),
                                     messages=[dict(person_id=student.id, text='Test fee receipt', unresolved=[])],
                                     fee_balance_details='\n'.join(lines)))
            db.session.add(row)
            db.session.commit()
            wid = row.id
            db.session.remove()
        token = self.login()
        for _ in range(2):
            result = self.c.post(f'/workspace/general/sms/release/{wid}',
                                 data=dict(_csrf=token, device_id=1, confirm='yes'))
            self.assertEqual(result.status_code, 302)
        self.heartbeat()
        parts = sorted(job['text'] for job in self.call('pending').json['jobs'] if job['id'] != 'j' * 43)
        self.assertEqual(len(parts), 2)
        self.assertTrue(all(len(part) <= 1000 for part in parts))
        reassembled = '\n'.join(part.split('\n', 1)[1] for part in parts)
        self.assertEqual(reassembled, 'Test fee receipt\n' + '\n'.join(lines))

    def test_followup_sms_uses_unique_campus_device_and_institute_name(self):
        with app.test_request_context('/'):
            g.institute_engine=app.extensions['identity_helpers']['engine'](self.school_id)
            ops=app.extensions['ops_models']
            row=ops['workflow'](kind='queries',status='Follow-up',data={'name':'Fictional Applicant','phone':'+12025550123','campus':'North','class_name':'One','sms_consent':True})
            db.session.add(row);db.session.commit();wid=row.id;db.session.remove()
        token=self.login();path='/workspace/admission-query-sms'
        payload={'_csrf':token,'query_id':wid,'sms_token':'x'*43,'message':'Follow-up for {student_name} at {school_name}.'}
        for _ in range(2):self.assertEqual(self.c.post(path,data=payload).status_code,302)
        with app.test_request_context('/'):
            g.institute_engine=app.extensions['identity_helpers']['engine'](self.school_id)
            job=self.M['job'].query.filter(self.M['job'].source!='fictional:1').one()
            self.assertEqual(job.device_id,1);self.assertEqual(job.state,'queued')
            self.assertEqual(job.text,'Follow-up for Fictional Applicant at Fictional SMS School.')
            db.session.remove()
    def test_cross_institute_colliding_device_ids_are_isolated(self):
        other=app.extensions['identity_helpers']['provision']('SMS-OTHER','Other Fictional School','other@example.invalid','Fictional-SMS-password-2026');other_id=other.id
        with app.test_request_context('/'):
            g.institute_engine=app.extensions['identity_helpers']['engine'](other_id);db.session.add(self.M['device'](id=1,name='Other phone',campus='North',active=True,digest=hashlib.sha256(('z'*43).encode()).hexdigest()));db.session.commit();db.session.remove()
        self.assertEqual(self.call('heartbeat',headers={**self.headers,'X-Institute-Code':'SMS-OTHER'}).status_code,401)
        job=self.claim();headers={'X-Institute-Code':'SMS-OTHER','Authorization':'Bearer '+'z'*43}
        headers['X-Device-Scope']=self.call('heartbeat',headers=headers).json['scope']
        self.assertIsNone(self.call('claim',headers=headers).json['job'])
        self.assertEqual(self.call('start',self.ref(job),headers=headers).status_code,404)
    def test_public_mobile_entries_and_private_outbox(self):
        for kind in ('parents','teacher','owner'):self.assertEqual(self.c.get('/mobile/'+kind).status_code,200)
        self.assertEqual(self.c.get('/mobile/unknown').status_code,404)
        self.assertEqual(self.c.post('/mobile/parents',data={'code':'SMS-QA','_csrf':'wrong'}).status_code,400)
        self.assertEqual(self.c.get('/workspace/general/sms').status_code,302)
        token=self.login();self.assertEqual(self.c.get('/workspace/general/sms').status_code,200)
        self.assertEqual(self.c.post('/workspace/general/sms',data={'action':'add','name':'New','campus':'North'}).status_code,400)
        self.assertEqual(self.c.post('/workspace/general/sms',data={'action':'add','name':'New','campus':'North','_csrf':token}).status_code,200)

if __name__=='__main__':unittest.main()


