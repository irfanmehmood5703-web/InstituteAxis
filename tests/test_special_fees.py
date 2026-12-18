"""Special fees run through the ordinary tuition/receipt objects in private test schools."""
import re
import secrets
import unittest

from tests import test_parents_ptm as fixture
from app import app, db, Student
from school_clock import school_today

PATH = '/workspace/special-fees'


class SpecialFeeTests(unittest.TestCase):
    setUp = fixture.ParentsPtmTests.setUp
    tearDown = fixture.ParentsPtmTests.tearDown
    tenant = fixture.ParentsPtmTests.tenant
    token = fixture.ParentsPtmTests.token
    owner = fixture.ParentsPtmTests.owner
    post = fixture.ParentsPtmTests.post
    credential = fixture.ParentsPtmTests.credential
    parent = fixture.ParentsPtmTests.parent
    password = fixture.ParentsPtmTests.password

    def form(self, students=('1',), **changes):
        return dict(token=secrets.token_urlsafe(32), title='School trip', message='Pay at the office.',
                    month=school_today().strftime('%Y-%m'), due=school_today().isoformat(),
                    head=['Trip fee'], amount=['1000.00'], student_ids=list(students), **changes)

    def make(self, *args, **kwargs):
        form=self.form(*args,**kwargs)
        r=self.post(PATH,form)
        self.assertEqual(r.status_code,303,r.get_data(as_text=True)[-1300:])
        return int(r.location.rsplit('/',1)[1])

    def charge(self, cid, student=1):
        model=app.extensions['special_fee_models']['charge']
        return self.tenant(lambda:model.query.filter_by(campaign_id=cid,student_id=student).one().id)

    def plan(self, student):
        self.tenant(lambda:db.session.add(app.extensions['student_fee_plan_model'](
            student_id=student,effective=school_today().strftime('%Y-%m'),data=dict(due_day=10,lines=[
                dict(particular='Tuition Fee',actual=320000,net=320000,discount=0,arrears=0,student_custom=True,fee_rules=dict(timing='monthly'))
            ]))))

    def generate(self, *students):
        return self.post('/workspace/student-fee-plans/generate',dict(
            month=school_today().strftime('%Y-%m'), timing_mode='auto', student_ids=list(students)))

    def collect(self, receipt_page, bid, charge, *, amount='1000', idx=0):
        token=re.search(rb'name="token" value="([^"]+)"',receipt_page.data)[1].decode()
        return self.post('/workspace/pay',{'student_id':'1','bill_id':str(bid),'mode':'current',
            'special_fee':str(charge),'token':token,'paid_date':school_today().isoformat(),
            'account':'Cash in Hand','action':'save',f'line_amount_{bid}_{idx}':amount})

    def bill_stats(self, student=1):
        def inside():
            bills=self.ops['bill'].query.filter_by(student_id=student).order_by(self.ops['bill'].id).all()
            return [(b.id,b.paid,b.total,b.remaining,b.source,[x['particular'] for x in b.lines]) for b in bills]
        return self.tenant(inside)

    def print(self,cid,ids,**opts):
        return self.post(f'{PATH}/{cid}/print',{'charge_ids':list(ids),'copies':'1','mode':'voucher',**opts})

    def test_one_thousand_before_regular_billing_stays_paid_once(self):
        self.plan(1)
        self.assertIn(b'Special Fee Vouchers',self.c.get(PATH).data)
        cid=self.make();charge=self.charge(cid)
        self.assertFalse(self.bill_stats())
        voucher=self.print(cid,[str(charge)])
        self.assertEqual(voucher.status_code,200)
        self.assertIn(b'Payment notice only. This is not a receipt.',voucher.data)
        self.assertEqual(self.print(cid,[str(charge)],mode='receipt').status_code,422)
        early=self.post(f'{PATH}/charge/{charge}/issue',{'next':'payment'})
        self.assertEqual(early.status_code,303,early.data[:100])
        bid,paid,total,due,source,heads=self.bill_stats()[0]
        self.assertEqual((paid,total,due,heads),(0,100000,100000,['Trip fee']))
        self.assertTrue(source.startswith('special-only:'))
        self.assertIn(b'Fictional Child 1',self.c.get('/workspace/student-fee-plans/generate').data)
        page=self.c.get(early.location)
        self.assertEqual(page.status_code,200)
        self.assertRegex(page.data,rb'name="line_amount_\d+_0" value="1000\.0"')
        self.assertEqual(self.collect(page,bid,charge).status_code,302)
        self.assertEqual(self.bill_stats()[0][1:4],(100000,100000,0))
        self.assertEqual(self.generate('1').status_code,302)
        self.assertEqual(self.generate('1').status_code,302)
        row=self.bill_stats()
        self.assertEqual(len(row),1)
        self.assertEqual(row[0][:4],(bid,100000,420000,320000))
        self.assertEqual(row[0][5],['Trip fee','Tuition Fee'])
        printed=self.print(cid,[str(charge)],mode='receipt',copies='2')
        self.assertEqual(printed.status_code,200,printed.data[-400:])
        self.assertEqual(printed.data.count(b'class="special-print-sheet"'),2)
        self.assertIn(b'Total received for this voucher',printed.data)
        self.assertIn(b'1,000.00',printed.data)
        receipt=self.tenant(lambda:self.ops['receipt'].query.filter_by(voided=False).one().id)
        stats=self.tenant(lambda:app.extensions['operation_helpers']['dashboard']())
        self.assertEqual((stats['due'],stats['collected']),(320000,100000))
        report=self.c.get('/workspace/reports/fees/class-fees')
        self.assertIn(b'Trip fee',report.data)
        self.assertNotIn(b'Allocation unavailable',report.data)
        self.assertEqual(self.post('/workspace/reverse-receipts',{'ids':str(receipt),'confirm':'yes'}).status_code,302)
        self.assertEqual(self.bill_stats()[0][1:4],(0,420000,420000))
        self.assertEqual(self.print(cid,[str(charge)],mode='receipt').status_code,422)

    def test_scheduled_two_students_and_batch_limits(self):
        for sid in (1,2):self.plan(sid)
        cid=self.make(('1','2'))
        charges=[str(self.charge(cid,sid)) for sid in (1,2)]
        self.assertEqual(self.print(cid,charges,copies='101').status_code,422)
        printout=self.print(cid,charges,copies='100')
        self.assertEqual(printout.status_code,200)
        self.assertEqual(printout.data.count(b'class="special-print-sheet"'),200)
        page=self.c.get('/workspace/student-fee-plans/generate')
        self.assertEqual(page.data.count(b'data-special-due="100000"'),2)
        self.assertEqual(self.generate('1','2').status_code,302)
        for s in (1,2):
            self.assertEqual(self.bill_stats(s)[0][1:4],(0,420000,420000))
        self.assertEqual(self.print(cid,charges,mode='receipt').status_code,422)

    def test_existing_bill_append_idempotence_and_partial_receipts(self):
        self.plan(1)
        self.assertEqual(self.generate('1').status_code,302)
        bill_id=self.bill_stats()[0][0]
        self.tenant(lambda:(setattr(db.session.get(self.ops['bill'],bill_id),'paid',50000),
                            db.session.add(self.ops['receipt'](student_id=1,bill_id=bill_id,amount=50000,
                                discount=0,day=school_today(),account='Cash in Hand',token=secrets.token_urlsafe(32)))))
        data=self.form()
        self.assertEqual(self.post(PATH,data).status_code,422)
        self.assertEqual(self.bill_stats()[0][1:4],(50000,320000,270000))
        data['append_existing']='yes'
        result=self.post(PATH,data);self.assertEqual(result.status_code,303)
        cid=int(result.location.rsplit('/',1)[1]);charge=self.charge(cid)
        self.assertEqual(self.post(PATH,data).location,result.location)
        self.assertEqual(self.post(PATH,{**data,'title':'Different event'}).status_code,409)
        self.assertEqual(self.bill_stats()[0][1:4],(50000,420000,370000))
        pay=self.c.get(f'/workspace/pay?student_id=1&bill_id={bill_id}&special_fee={charge}')
        self.assertEqual(pay.status_code,200)
        self.assertEqual(self.collect(pay,bill_id,charge,amount='500',idx=0).status_code,422)
        self.assertEqual(self.collect(pay,bill_id,charge,amount='500',idx=1).status_code,302)
        receipt=self.print(cid,[str(charge)],mode='receipt')
        self.assertEqual(receipt.status_code,200)
        self.assertIn(b'Remaining for this voucher: PKR 500.00',receipt.data)
        self.assertNotIn(b'1,000.00</th></tr>',receipt.data.split(b'Total received for this voucher',1)[1])
        self.assertEqual(self.post(f'{PATH}/charge/{charge}/cancel').status_code,422)

    def test_family_notice_draft_cancellation_and_isolation(self):
        visible=self.make(parent_notice='yes'); hidden=self.make(('2',))
        c1,c2=self.charge(visible),self.charge(hidden,2)
        private=self.make()
        p=self.parent()
        base='/parents/PARENT-TEST/app/students'
        page=p.get('/parents/PARENT-TEST/app/notifications?sid=1')
        self.assertIn(f'{base}/1/special-fees/{c1}'.encode(),page.data)
        self.assertNotIn(f'{base}/1/special-fees/{self.charge(private)}'.encode(),page.data)
        parent=p.get(f'{base}/1/special-fees/{c1}')
        self.assertEqual(parent.status_code,200)
        self.assertIn(b'Fictional School',parent.data)
        self.assertNotIn(b'Fictional Child 2',parent.data)
        self.assertEqual(p.get(f'{base}/2/special-fees/{c1}').status_code,404)
        self.assertEqual(p.get(f'{base}/1/special-fees/{c2}').status_code,404)
        self.H['provision']('OTHER-FEES','Other fictional school','owner@example.invalid',self.password)
        self.assertEqual(self.owner('OTHER-FEES').get(f'{PATH}/{visible}').status_code,404)
        self.assertEqual(self.post(f'{PATH}/charge/{c1}/cancel').status_code,303)
        self.assertEqual(p.get(f'{base}/1/special-fees/{c1}').status_code,404)

    def test_frozen_challan_rolls_back_entire_selection(self):
        for sid in (1,2):self.plan(sid)
        self.generate('1','2')
        self.tenant(lambda:setattr(self.ops['bill'].query.filter_by(student_id=2).one(),'frozen',True))
        response=self.post(PATH,self.form(('1','2'),append_existing='yes'))
        self.assertEqual(response.status_code,422)
        self.assertEqual(self.bill_stats(1)[0][2],320000)
        self.assertEqual(self.tenant(lambda:app.extensions['special_fee_models']['campaign'].query.count()),0)

    def test_validates_amount_and_casts_invalid_selection_safely(self):
        self.assertEqual(app.test_client().post(PATH,data=self.form()).status_code,302)
        self.assertEqual(self.c.post(PATH,data=self.form()).status_code,400)
        for raw in ('NaN','0','1.000','21474836.48','-5'):
            data=self.form();data['amount']=[raw]
            self.assertEqual(self.post(PATH,data).status_code,422,raw)
        self.assertEqual(self.post(PATH,self.form(('1','999'))).status_code,422)


from tests import test_staff_access as staff_fixture


class SpecialFeeStaffTests(unittest.TestCase):
    setUp = staff_fixture.StaffAccessTests.setUp
    tearDown = staff_fixture.StaffAccessTests.tearDown
    tenant = staff_fixture.StaffAccessTests.tenant
    token = staff_fixture.StaffAccessTests.token
    csrf = staff_fixture.StaffAccessTests.csrf
    login = staff_fixture.StaffAccessTests.login
    two_step = staff_fixture.StaffAccessTests.two_step
    password = staff_fixture.StaffAccessTests.password

    def test_scoped_students_print_and_same_two_step_approval(self):
        self.two_step()
        self.login('owner@example.invalid')
        form=dict(_csrf=self.token(),token=secrets.token_urlsafe(32),title='Owner trip notice',
                  month=school_today().strftime('%Y-%m'), due=school_today().isoformat(),
                  head='Trip fee',amount='1000',student_ids=['1','2'])
        create=self.c.post(PATH,data=form)
        self.assertEqual(create.status_code,303,create.data[:100])
        paths=self.tenant(lambda:{c.student_id:c.id for c in app.extensions['special_fee_models']['charge'].query.all()})
        issue=self.c.post(f'{PATH}/charge/{paths[1]}/issue',data={'_csrf':self.token(),'next':'payment'})
        self.assertEqual(issue.status_code,303)
        bid=self.tenant(lambda:self.ops['bill'].query.filter_by(student_id=1,month=school_today().strftime('%Y-%m')).one().id)
        self.login()
        page=self.c.get(create.location)
        self.assertIn(b'Pupil Campus A',page.data)
        self.assertNotIn(b'Pupil Campus B',page.data)
        self.assertEqual(self.c.post(create.location+'/print',data={'_csrf':self.token(),'charge_ids':paths[1],
                        'mode':'voucher','copies':'1'}).status_code,403)
        self.assertEqual(self.c.post(f'{PATH}/charge/{paths[2]}/issue',data={'_csrf':self.token()}).status_code,403)
        self.assertEqual(self.c.post(PATH,data={**form,'_csrf':self.token()}).status_code,403)
        pay=self.c.get(issue.location)
        self.assertEqual(pay.status_code,200)
        token=re.search(rb'name="token" value="([^"]+)"',pay.data)[1].decode()
        payment=dict(_csrf=self.token(),bill_id=bid,student_id='1',mode='current',special_fee=paths[1],
                     token=token,account='Cash in Hand',paid_date=school_today().isoformat(),action='save',
                     discount_account='Discounts', **{f'line_amount_{bid}_0':'1000', f'line_discount_{bid}_0':'0'})
        self.assertEqual(self.c.post('/workspace/pay',data=payment).status_code,302)
        def snapshot():
            row=self.ops['workflow'].query.filter_by(kind='staff-payment-approval').one()
            return row.id,row.status,self.ops['receipt'].query.count()
        rid,state,count=self.tenant(snapshot);self.assertEqual((state,count),('Pending',0))
        self.login('owner@example.invalid')
        review = self.c.get('/workspace/core/users/payment-requests')
        self.assertEqual(review.status_code, 200)
        self.assertIn(b'Trip fee', review.data)
        self.assertIn(b'Payment Rs. 1,000', review.data)
        approve=self.c.post('/workspace/core/users/payment-requests',data={'_csrf':self.token(),'action':'approve','id':rid})
        self.assertEqual(approve.status_code,302,approve.data[-1200:])
        self.assertEqual(self.tenant(snapshot),(rid,'Approved',1))
        self.assertEqual(self.tenant(lambda:db.session.get(self.ops['bill'],bid).paid),100000)
