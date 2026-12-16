"""Dated fee assignments, monetary bounds and billing integration, fictional data only."""
import os,re,unittest
from datetime import date
os.environ['DATABASE_URL']='sqlite:///:memory:'
from app import app,db,Student

class StudentFeePlanTests(unittest.TestCase):
    def setUp(self):
        app.config.update(TESTING=True,SECRET_KEY='fee-plan-test')
        self.ctx=app.app_context();self.ctx.push();db.drop_all();db.create_all()
        self.m=app.extensions['ops_models']; self.P=app.extensions['student_fee_plan_model']; self.rm=app.extensions['record_models']
        self.s=Student(admission_no='FICTIONAL-1',name='Fictional Student',father='Fictional Guardian',class_name='One',status='Active')
        db.session.add(self.s);db.session.flush();db.session.add(self.rm['student'](student_id=self.s.id,data={'campus':'Test Campus'}))
        for particular,amount in [('Admission Fee','2000'),('Tuition Fee','3500'),('Registration Fee','1500')]:
            db.session.add(self.m['workflow'](kind='fee-plans',status='Active',data=dict(name='Test Schedule',campus='Test Campus',class_name='One',particular=particular,amount=amount,due_day='10')))
        db.session.commit();self.c=app.test_client();self.c.get('/workspace/dashboard')
        with self.c.session_transaction() as session:self.csrf=session['record_csrf']
    def tearDown(self):db.session.remove();db.drop_all();self.ctx.pop()
    def post(self,path,**data):return self.c.post('/workspace/student-fee-plans'+path,data={'_csrf':self.csrf,**data})
    def form(self,**changes):
        latest=self.P.query.order_by(self.P.effective.desc()).first()
        data=dict(schedule='Test Schedule',origin=f'{latest.id}:{latest.version}' if latest else 'new',effective='2026-09',year='2026',percentage='0',reason='Test concession',notes='Fictional fixture')
        for i in range(8):data.update({f'discount_{i}':'0',f'arrears_{i}':'0'})
        data.update(discount_0='2000',discount_1='2400',discount_7='1500');data.update(changes);return data
    def save(self,**changes):return self.post(f'/{self.s.id}/edit',**self.form(**changes))
    def generate(self,month='2026-09',**changes):
        data=dict(month=month,due=month+'-10',student_ids=str(self.s.id),particular='Tuition Fee',include_arrears='on');data.update(changes)
        return self.post('/generate',**data)
    def test_saved_plan_generates_all_due_fees_without_particular_selection(self):
        Head = app.extensions['fee_setup_models']['head']
        fees = [('Tuition Fee', 350000, 'monthly'), ('Annual Charges', 300000, 'first'),
                ('Registration Fee', 200000, 'manual')]
        for head, _, timing in fees:
            db.session.add(Head(key=head, label=head, timing=timing, months=[]))
        lines = [dict(particular=head, actual=amount, net=amount, discount=0, arrears=0)
                 for head, amount, _ in fees]
        db.session.add(self.P(student_id=self.s.id, effective='2026-12',
                              data=dict(lines=lines, due_day=20)))
        db.session.commit()

        page = self.c.get('/workspace/student-fee-plans/generate?month=2026-12')
        self.assertEqual(page.status_code, 200)
        self.assertNotIn(b'name="particular"', page.data)
        self.assertIn(b'aria-label="Fee breakdown"', page.data)
        for month in ('2026-12', '2027-01'):
            response = self.post('/generate', month=month, student_ids=str(self.s.id), timing_mode='plan')
            self.assertEqual(response.status_code, 302)
        first, second = self.m['bill'].query.order_by(self.m['bill'].month).all()
        self.assertEqual({x['particular']: x['amount'] for x in first.lines},
                         {head: amount for head, amount, _ in fees})
        self.assertEqual(first.total, 850000)
        self.assertEqual([x['particular'] for x in second.lines], ['Tuition Fee'])
        self.assertEqual(second.total, 350000)

    def test_older_balances_roll_forward_on_print_without_creating_a_second_debt(self):
        self.assertEqual(self.save(discount_1='0').status_code, 302)
        Bill = self.m['bill']
        for month in ('2026-09', '2026-10', '2026-11'):
            self.assertEqual(self.generate(month).status_code, 302)
        first, second, third = Bill.query.order_by(Bill.month).all()

        def pay(anchor, mode, **amounts):
            route = '/workspace/pay'
            scope = dict(student_id=str(self.s.id), bill_id=str(anchor.id), mode=mode)
            page = self.c.get(route, query_string=scope)
            self.assertEqual(page.status_code, 200)
            token = re.search(rb'name="token" value="([^"]+)"', page.data).group(1).decode()
            response = self.c.post(route, data=dict(
                _csrf=self.csrf, token=token, paid_date='2026-10-15',
                account='Cash in Hand', **scope, **amounts))
            return page, response

        def print_challan(bill):
            return self.c.post('/workspace/fee-action', data=dict(
                _csrf=self.csrf, action='branded', ids=str(bill.id))).data

        self.assertEqual(pay(first, 'current', **{f'amount_{first.id}':'1000'})[1].status_code, 302)
        self.assertIn(b'Previous unpaid challans</th><td>2,500', print_challan(second))
        self.assertIn(b'Total payable</th><td>6,000', print_challan(second))
        self.assertIn(b'Previous unpaid challans</th><td>6,000', print_challan(third))
        self.assertIn(b'Total payable</th><td>9,500', print_challan(third))
        dashboard = app.extensions['operation_helpers']['dashboard']
        self.assertEqual(dashboard()['due'], 950000)

        register = self.c.get('/workspace/fees/payments?bill_month=2026-10')
        self.assertEqual(register.status_code, 200)
        pay_button = re.search(rb'<button[^>]+class="challan-action challan-pay"[^>]+>Pay</button>', register.data)
        self.assertIsNotNone(pay_button)
        payment_url = re.search(rb'data-payment-url="([^"]+)"', pay_button.group())[1]
        payment_page = self.c.get(payment_url.decode().replace('&amp;', '&'))
        self.assertEqual(payment_page.status_code, 200)
        self.assertIn(b'Total payable: Rs. 6,000', payment_page.data)
        self.assertIn(f'name="line_amount_{first.id}_'.encode(), payment_page.data)
        self.assertIn(f'name="line_amount_{second.id}_'.encode(), payment_page.data)
        self.assertNotIn(f'name="line_amount_{third.id}_'.encode(), payment_page.data)

        rejected = pay(second, 'through', **{f'amount_{third.id}':'3500'})[1]
        self.assertEqual(rejected.status_code, 422)
        page, paid = pay(second, 'through',
                         **{f'amount_{first.id}':'2500', f'amount_{second.id}':'3500'})
        self.assertNotIn(f'name="line_amount_{third.id}_'.encode(), page.data)
        self.assertEqual(paid.status_code, 302)
        self.assertEqual((first.remaining, second.remaining, third.remaining), (0, 0, 350000))
        self.assertEqual(dashboard()['due'], 350000)
        self.assertNotIn(b'Previous unpaid challans', print_challan(third))

    def test_create_update_view_and_zero_rows(self):
        self.assertIn(b'Fictional Student',self.c.get('/workspace/student-fee-plans').data)
        self.assertEqual(self.save().status_code,302)
        p=self.P.query.one();self.assertEqual(sum(x['actual'] for x in p.data['lines']),700000)
        self.assertEqual(sum(x['discount'] for x in p.data['lines']),590000)
        self.assertEqual(sum(x['net'] for x in p.data['lines']),110000)
        page=self.c.get(f'/workspace/student-fee-plans/{self.s.id}');self.assertEqual(page.status_code,200)
        for text in [b'Annual Charges',b'Parent',b'Principal Signature',b'1,100']:self.assertIn(text,page.data)
        self.assertNotIn(b'Fictional Student',self.c.get('/workspace/student-fee-plans').data)
        self.assertIn(b'Fictional Student',self.c.get('/workspace/student-fee-plans?mode=update').data)
        self.assertEqual(self.c.get(f'/workspace/student-fee-plans/{self.s.id}/edit').status_code,200)
    def test_money_bounds_nan_and_unconfirmed_percentage(self):
        for changes in [dict(discount_1='3500.01'),dict(discount_1='NaN'),dict(arrears_1='-1'),dict(percentage='-1'),dict(year='abc'),dict(effective='2026-13')]:
            self.assertEqual(self.save(**changes).status_code,422,changes);self.assertEqual(self.P.query.count(),0)
    def test_student_actual_override_and_incomplete_rows_rejected(self):
        data=self.form();data.pop('discount_1')
        self.assertEqual(self.post(f'/{self.s.id}/edit',**data).status_code,422)
        self.assertEqual(self.save(actual_1='3600',net_1='1').status_code,302)
        self.assertEqual(self.P.query.one().data['lines'][1]['actual'],360000)
        self.assertEqual(self.P.query.one().data['lines'][1]['net'],120000)
        self.assertEqual(self.m['workflow'].query.filter_by(kind='fee-plans').filter(self.m['workflow'].data['particular'].as_string()=='Tuition Fee').one().data['amount'],'3500')
    def test_stale_save_rejected_and_change_audited(self):
        data=self.form();self.assertEqual(self.post(f'/{self.s.id}/edit',**data).status_code,302)
        self.assertEqual(self.post(f'/{self.s.id}/edit',**data).status_code,422)
        stale=self.form();self.assertEqual(self.save(discount_1='2300').status_code,302)
        self.assertEqual(self.post(f'/{self.s.id}/edit',**stale).status_code,422)
        audit=self.m['audit'].query.filter_by(action='Save student fee plan').order_by(self.m['audit'].id.desc()).first()
        self.assertEqual(audit.data['before']['lines'][1]['net'],110000);self.assertEqual(audit.data['after']['lines'][1]['net'],120000)
    def test_dated_plan_billing_snapshot_and_once_only_arrears(self):
        self.save(arrears_1='100');self.save(effective='2026-11',discount_1='2000')
        self.assertEqual(self.generate().status_code,302);bill=self.m['bill'].query.one();self.assertEqual(bill.total,120000)
        self.assertEqual(self.generate().status_code,302);self.assertEqual(self.m['bill'].query.count(),1)
        self.assertEqual(self.generate('2026-10').status_code,302)
        self.assertEqual(self.m['bill'].query.filter_by(month='2026-10').one().total,110000)
        self.assertEqual(self.generate('2026-11').status_code,302)
        self.assertEqual(self.m['bill'].query.filter_by(month='2026-11').one().total,150000)
        self.save(effective='2026-11',discount_1='1900');self.assertEqual(bill.total,120000)
        self.assertEqual(self.save(effective='2026-08').status_code,422)
    def test_atomic_batch_invalid_student_plan(self):
        self.save();other=Student(admission_no='EMPTY',name='No Plan',status='Active');db.session.add(other);db.session.commit()
        self.assertEqual(self.generate(student_ids=[str(self.s.id),str(other.id)]).status_code,422)
        self.assertEqual(self.m['bill'].query.count(),0)
    def test_pre_effective_plan_and_existing_bill_guard(self):
        self.save();self.assertEqual(self.generate('2026-08').status_code,422)
        db.session.add(self.m['bill'](student_id=self.s.id,month='2026-09',due=date(2026,9,10),lines=[dict(particular='Legacy',amount=500)]));db.session.commit()
        self.assertEqual(self.generate().status_code,422);self.assertEqual(self.m['bill'].query.count(),1)
    def test_old_generator_cannot_bypass_student_discounts(self):
        self.save();master=self.m['workflow'].query.filter_by(kind='fee-plans').first()
        r=self.c.post('/workspace/generate-challans',data=dict(_csrf=self.csrf,plan_id=master.id,month='2026-09',student_ids=str(self.s.id)))
        self.assertEqual(r.status_code,422);self.assertEqual(self.m['bill'].query.count(),0)
    def test_csrf_missing_and_cross_student_view(self):
        self.assertEqual(self.c.post(f'/workspace/student-fee-plans/{self.s.id}/edit',data=self.form()).status_code,400)
        self.save();other=Student(admission_no='OTHER',name='Other Pupil',status='Active');db.session.add(other);db.session.commit()
        self.assertEqual(self.c.get(f'/workspace/student-fee-plans/{other.id}?plan_id={self.P.query.one().id}').status_code,404)
    def test_scoped_schedules_and_all_pages_render(self):
        master=self.m['workflow'].query.first();master.data={**master.data,'campus':'Different Campus'};db.session.commit()
        r=self.save(discount_0='0');self.assertEqual(r.status_code,302)
        self.assertEqual(self.P.query.one().data['lines'][0]['actual'],0)
        for path in ['', '?mode=update', '/generate',f'/{self.s.id}/edit']:
            self.assertEqual(self.c.get('/workspace/student-fee-plans'+path).status_code,200,path)

    def test_increment_uses_discounted_fee_and_same_period_does_not_compound(self):
        self.assertEqual(self.save(percentage='10',discount_1='1500').status_code,302)
        line=self.P.query.one().data['lines'][1]
        self.assertEqual((line['base_actual'],line['discount'],line['base_net'],line['increment'],line['actual'],line['net']),(350000,150000,200000,20000,370000,220000))
        self.assertEqual(self.save(percentage='10',discount_1='1500').status_code,302)
        self.assertEqual(self.P.query.one().data['lines'][1]['net'],220000)
        self.generate();bill=self.m['bill'].query.one();self.assertEqual(bill.total,220000)
        self.assertEqual(self.save(effective='2027-09',percentage='10',discount_1='1500').status_code,302)
        future=self.P.query.filter_by(effective='2027-09').one();self.assertEqual(future.data['lines'][1]['net'],242000)
        self.assertEqual(bill.total,220000)
    def test_increment_rounding_and_excludes_arrears(self):
        self.save(percentage='50',discount_1='3499.99',arrears_1='100')
        line=self.P.query.one().data['lines'][1];self.assertEqual((line['net'],line['increment'],line['arrears']),(2,1,10000))

    def test_discount_category_snapshot_retirement_and_invalid_assignments(self):
        Item=app.extensions['school_settings_models']['item']
        category=Item(kind='discount-type',scope='',name='Sibling concession',data={'active':True})
        retired=Item(kind='discount-type',scope='',name='Retired category',data={'active':False})
        db.session.add_all([category,retired]);db.session.commit()
        for invalid in ['999999','abc',str(retired.id)]:
            self.assertEqual(self.save(discount_type=invalid).status_code,422)
            self.assertEqual(self.P.query.count(),0)
        self.assertEqual(self.save(discount_type=str(category.id)).status_code,302)
        plan=self.P.query.one();original_lines=plan.data['lines']
        self.assertEqual(plan.data['discount_type_name'],'Sibling concession')
        self.assertEqual(plan.data['reason'],'Test concession')
        category.name='Renamed category';category.data={'active':False};db.session.commit()
        self.assertIn(b'Sibling concession',self.c.get(f'/workspace/student-fee-plans/{self.s.id}').data)
        self.assertIn(b'Inactive (existing)',self.c.get(f'/workspace/student-fee-plans/{self.s.id}/edit').data)
        self.assertEqual(self.save(discount_type=str(category.id)).status_code,302)
        self.assertEqual(self.P.query.one().data['lines'],original_lines)
        self.assertEqual(self.P.query.one().data['discount_type_name'],'Sibling concession')
        self.assertEqual(self.save(effective='2026-10',discount_type='').status_code,302)
        self.assertNotIn('discount_type_id',self.P.query.filter_by(effective='2026-10').one().data)
        self.assertEqual(self.P.query.filter_by(effective='2026-09').one().data['discount_type_name'],'Sibling concession')
