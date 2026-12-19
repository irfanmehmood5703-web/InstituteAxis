"""Workflow integration tests use fictional people and isolated in-memory storage."""
import os,re,unittest
from html import unescape
from unittest.mock import patch
from datetime import date
os.environ['DATABASE_URL']='sqlite:///:memory:'
from app import app,db,Student,Employee
from operations import money
from module_catalog import MENUS
from tests.payroll_fixtures import create_salary_cash_account

class OperationTests(unittest.TestCase):
    def setUp(self):
        app.config.update(TESTING=True,SECRET_KEY='test-secret')
        self.ctx=app.app_context();self.ctx.push();db.drop_all();db.create_all()
        self.m=app.extensions['ops_models'];self.rm=app.extensions['record_models']
        self.s=Student(admission_no='TEST-01',name='Test Pupil',father='Test Guardian',class_name='Test Class',status='Active')
        self.e=Employee(employee_no='TEST-E01',name='Test Teacher',role='Teacher',status='Active')
        db.session.add_all([self.s,self.e]);db.session.flush();db.session.add(self.rm['employee'](employee_id=self.e.id,data={'joining_date':'2000-01-01'}));db.session.commit()
        self.client=app.test_client();self.client.get('/workspace/dashboard')
        with self.client.session_transaction() as sess:self.csrf=sess['record_csrf']
    def tearDown(self):db.session.remove();db.drop_all();self.ctx.pop()
    def post(self,path,**data):
        if path.startswith('/workspace/marks/') and 'marks_review_token' not in data:
            import html
            page=self.client.get(path);data['marks_review_token']=html.unescape(re.search(rb'name="marks_review_token" value="([^"]+)"',page.data)[1].decode())
        return self.client.post(path,data=dict(_csrf=self.csrf,**data))
    def bill(self,amount=100000,month='2026-09'):
        b=self.m['bill'](student_id=self.s.id,month=month,due=date(2026,9,10),lines=[dict(particular='Tuition Fee',amount=amount)])
        db.session.add(b);db.session.commit();return b
    def plan(self,**changes):
        data=dict(employee_id=str(self.e.id),basic=1000000,security_return=0,security_payment=0,incentive_per_lecture=0,annual_increment=0,bonus_amount=0,rules=[dict(status='Absent',allowed=0,type='Abs',amount=10000,frequency='Recursive',jump=0,limit=0)])
        data.update(changes);p=self.m['workflow'](kind='salary-plans',status='Approved',data=data);db.session.add(p);db.session.commit();return p
    def test_all_menu_entries_render_and_keep_order(self):
        self.assertEqual([len([x for _,items in g for x in items]) for g in MENUS.values()],[4,17,4,9,22,16,12])
        for groups in MENUS.values():
            for _,items in groups:
                for _,key in items:
                    # Owner-only pages are covered by authenticated test fixtures.
                    if key.startswith('general-') or key=='lecture-timetable':continue
                    r=self.client.get('/workspace/'+key,follow_redirects=True)
                    self.assertEqual(r.status_code,200,key)
        nav=self.client.get('/workspace/dashboard').data.split(b'<nav class="workspace-navigation"',1)[1].split(b'</nav>',1)[0]
        self.assertNotIn(b'<aside',nav)
        self.assertLess(nav.index(b'>Dashboard</a>'),nav.index(b'<summary>Student Management</summary>'))
        modules = re.findall(rb'<summary>([^<]+)</summary>(.*?)</details>',nav,re.S)
        self.assertEqual([label for label,_ in modules][:4],[b'Student Management',b'Fees Section',b'Examination',b'Attendance'])
        sections = dict(modules)
        self.assertIn(b'>Manage Students</a>',sections[b'Student Management'])
        self.assertNotIn(b'>Admission Letter</a>',sections[b'Student Management'])
        self.assertIn(b'>Student Card and Certificates</a>',sections[b'Student Management'])
        for option in (b'Manage Fee Plans',b'Fee Challans',b'Fee Payments',b'Special Fee Vouchers',b'Payment History',b'Detail Fee Report'):
            self.assertNotIn(b'>'+option+b'</a>',sections[b'Student Management'])
            self.assertIn(b'>'+option+b'</a>',sections[b'Fees Section'])
        self.assertIn(b'Student Attendance',nav)
        for label in (b'Combine Attendance Report',b'Combine Day Wise Attendance Report',b'Individual Attendance Report',b'Attendance Summary',b'Absentees',b'Attendance Sheet'):
            self.assertIn(label,nav)
        self.assertIn(b'<summary>Examination</summary>',nav)
        self.assertNotIn(b'School App Links',sections[b'General'])
        self.assertNotIn(b'Lecture Timetable',sections[b'Staff Management'])
        tools = nav.rsplit(b'</details>',1)[1]
        self.assertEqual(re.findall(rb'<strong>([^<]+)</strong>',tools),
                         [b'Substitute Teacher / Class Cover',b'Student Follow-up Center',b'School Migration Center',b'School App Links'])
        for path in ('/workspace/core/institute/student-import','/workspace/general/app-links'):
            self.assertIn(path.encode(),tools)
            self.assertEqual(self.client.get(path).status_code,200)
        self.assertIn(b'<summary>Attendance</summary>',nav)
        self.assertNotIn(b'<summary>Exam & Attendance</summary>',nav)
    def test_one_click_reports_link_to_existing_pages_with_school_dates(self):
        with patch('operations.school_today', return_value=date(2026, 1, 8)):
            page = self.client.get('/workspace/dashboard')
        shortcuts = page.text.split('<summary>One-Click Reports</summary>',1)[1].split('</details>',1)[0]
        links = {label: unescape(path) for path, label in re.findall(r'<a href="([^"]+)"[^>]*>([^<]+)</a>', shortcuts)}
        self.assertEqual(len(links), 9)
        self.assertEqual(links['Today’s Fee Collection'], '/workspace/reports/fees/daily-fees?from=2026-01-08&to=2026-01-08')
        self.assertEqual(links['This Month’s Fee Collection'], '/workspace/reports/fees/daily-fees?from=2026-01-01&to=2026-01-08')
        self.assertEqual(links['Family Dues This Month'], '/workspace/reports/fees/family-defaulters?from=2026-01&to=2026-01')
        self.assertEqual(links['Today’s Student Absentees'], '/workspace/reports/attendance/absentees?from=2026-01-08&to=2026-01-08')
        self.assertEqual(links['Employee Salary Report'], '/workspace/hrm-reports/salary-report?from=2025-12&to=2025-12')
        for label, path in links.items():
            with self.subTest(report=label):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_student_filters_apply_to_fee_lists_and_history(self):
        bill = self.bill()
        other=Student(admission_no='SECOND-FEE',name='Another Pupil',class_name='Other Class',status='Active')
        db.session.add(other);db.session.flush()
        other_bill = self.m['bill'](student_id=other.id,month='2026-09',due=date(2026,9,10),lines=[dict(particular='Tuition',amount=1000)])
        db.session.add(other_bill)
        db.session.add(self.rm['student'](student_id=self.s.id,data={'section':'Alpha','academic_session':'2026-27'}))
        db.session.add(self.rm['student'](student_id=other.id,data={'section':'Beta','academic_session':'2026-27'}))
        db.session.commit()
        for paid_bill in (bill, other_bill):
            self.assertEqual(self.post('/workspace/pay', student_id=paid_bill.student_id, bill_id=paid_bill.id,
                                       paid_date='2026-09-15', account='Cash', token=f'history_filter_receipt_{paid_bill.id}',
                                       **{f'amount_{paid_bill.id}': '5'}).status_code, 302)
        for path in ('/workspace/fees/payments','/workspace/history','/workspace/student-fee-plans'):
            response=self.client.get(path+'?section=Alpha&academic_session=2026-27')
            self.assertEqual(response.status_code,200,path)
            self.assertIn(b'Test Pupil',response.data,path)
            self.assertNotIn(b'Another Pupil',response.data,path)

    def test_challan_registers_keep_one_visible_search_per_column(self):
        target = self.bill(month='2026-09')
        self.bill(month='2026-10')
        db.session.add(self.rm['student'](student_id=self.s.id, data={'family_no': 'F-QUICK'}))
        for name, family, class_name in (
            ('Pupil Other Family', 'F-OTHER', self.s.class_name),
            ('Pupil Other Class', 'F-QUICK', 'Other Class'),
            ('Another Student', 'F-QUICK', self.s.class_name),
        ):
            pupil = Student(admission_no=name, name=name, class_name=class_name, status='Active')
            db.session.add(pupil)
            db.session.flush()
            db.session.add(self.rm['student'](student_id=pupil.id, data={'family_no': family}))
            db.session.add(self.m['bill'](student_id=pupil.id, month='2026-09', due=date(2026, 9, 10),
                                          lines=[dict(particular='Tuition Fee', amount=100000)]))
        db.session.commit()

        for mode in ('challans', 'payments'):
            page = self.client.get(f'/workspace/fees/{mode}', query_string={
                'q': 'Pupil', 'family_no': 'F-QUICK', 'class_name': self.s.class_name, 'bill_month': '2026-09',
            })
            self.assertEqual(page.status_code, 200)
            html = page.get_data(as_text=True)
            form = re.search(r'<form id="challan-column-filters".*?</form>', html, re.S)[0]
            self.assertIn('type="hidden" name="q"', form)
            header_row = re.search(r'<tr id="challan-filter-row".*?</tr>', html, re.S)[0]
            for field in ('challan_no', 'student_name', 'family_no', 'class_name', 'bill_month', 'due_date', 'bill_status'):
                self.assertNotIn(f'name="{field}"', form)
                self.assertIn(f'name="{field}"', header_row)
            self.assertNotIn('More filters (active)', form)
            self.assertEqual(re.findall(r'name="ids" value="(\d+)" data-challan-balance', html), [str(target.id)])
            self.assertEqual('class="pay-print-desktop-tools"' in html, mode == 'payments')
            self.assertEqual('class="pay-print-tools"' in html, mode == 'payments')
            self.assertEqual('<summary>Manage challans</summary>' in html, mode == 'challans')

    def test_challan_column_filters_apply_without_selecting_challans_for_payment(self):
        target = self.bill(month='2026-09')
        self.bill(month='2026-10')
        for mode in ('challans', 'payments'):
            page = self.client.get(f'/workspace/fees/{mode}', query_string={
                'challan_no': f'#{target.id}', 'due_date': '2026-09-10',
                'student_name': 'Test Pupil', 'bill_status': 'Unpaid',
                'bill_month_from': '2026-08',
            })
            self.assertEqual(page.status_code, 200)
            html = page.get_data(as_text=True)
            header_row = re.search(r'<tr id="challan-filter-row".*?</tr>', html, re.S)[0]
            for name in ('challan_no', 'student_name', 'family_no', 'class_name', 'bill_month', 'due_date', 'bill_status'):
                self.assertRegex(header_row, rf'form="challan-column-filters" name="{name}"')
            self.assertRegex(html, r'name="bill_month_from"[^>]*value="2026-08"')
            self.assertEqual(re.findall(r'name="ids" value="(\d+)" data-challan-balance', html), [str(target.id)])
            unmatched = self.client.get(f'/workspace/fees/{mode}', query_string={'due_date': '2026-09-11'})
            self.assertNotIn(b'data-challan-balance=', unmatched.data)

    def test_register_student_search_matches_exact_sid_and_preserves_other_filters(self):
        other = Student(admission_no='SID-OTHER', name='Other Pupil', status='Active')
        db.session.add(other)
        db.session.flush()
        other_bill = self.m['bill'](student_id=other.id, month='2026-09', due=date(2026, 9, 10),
                                    lines=[dict(particular='Tuition Fee', amount=100000)])
        db.session.add(other_bill)
        target = self.bill(month='2026-09')
        self.bill(month='2026-10')
        self.assertNotEqual(target.id, self.s.id)
        for mode in ('challans', 'payments'):
            path = f'/workspace/fees/{mode}'
            for value, expected in (
                (str(self.s.id), [target.id]),
                (f'SID {self.s.id}', [target.id]),
                ('Test Pup', [target.id]),
                ('999999', []),
                ('', [target.id, other_bill.id]),
            ):
                with self.subTest(mode=mode, value=value):
                    page = self.client.get(path, query_string={'student_name': value, 'bill_month': '2026-09'})
                    self.assertEqual(page.status_code, 200)
                    shown = re.findall(rb'name="ids" value="(\d+)" data-challan-balance', page.data)
                    self.assertCountEqual([int(item) for item in shown], expected)
                    if not expected:
                        self.assertIn(b'No challans match the selected filters.', page.data)

    def test_challan_register_student_columns_show_and_filter_the_saved_profile(self):
        target = self.bill()
        other = Student(admission_no='ALT-FEE-21', name='Other pupil', class_name='Class One', status='Active')
        self.s.class_name = 'Imported Class'
        db.session.add(other)
        db.session.flush()
        db.session.add_all([
            self.rm['student'](student_id=self.s.id, data={'roll_no': '27', 'campus': 'RazaAbad', 'section': 'B',
                                                          'academic_session': '2026-27'}),
            self.rm['student'](student_id=other.id, data={'roll_no': '28', 'campus': 'West Campus', 'section': 'A',
                                                         'academic_session': '2027-28'}),
            self.m['bill'](student_id=other.id, month='2026-09', due=date(2026, 9, 10),
                           lines=[dict(particular='Tuition Fee', amount=100000)]),
        ])
        db.session.commit()
        filters = {'sid': self.s.id, 'admission_no': self.s.admission_no, 'roll_no': '27',
                   'father': 'Test Guardian', 'campus': 'RazaAbad', 'class_name': 'Imported Class',
                   'section': 'B', 'academic_session': '2026-27'}
        for mode in ('challans', 'payments'):
            page = self.client.get(f'/workspace/fees/{mode}', query_string=filters)
            self.assertEqual(page.status_code, 200)
            html = page.get_data(as_text=True)
            self.assertEqual(re.findall(r'name="ids" value="(\d+)" data-challan-balance', html), [str(target.id)])
            for key, value in filters.items():
                self.assertIn(f'class="challan-col-{key}">{value}</td>', html)
                self.assertEqual(html.count(f'name="{key}"'), 1)
            self.assertIn('<option value="Imported Class" selected>', html)
            self.assertIn('<option value="Class One" ', html)
            self.assertIn('data-add-manual-fine', html)
            self.assertIn('data-manual-fine-url=', html)
            self.assertNotIn('>Add Fine</a>', html)

    def test_challan_register_month_range_includes_both_boundaries(self):
        months = ('2026-12', '2027-01', '2027-02', '2027-03', '2027-04')
        bills = {month: str(self.bill(month=month).id) for month in months}
        for mode in ('challans', 'payments'):
            for start, end, expected in (
                ('2027-01', '2027-03', months[1:4]),
                ('', '2027-02', months[:3]),
                ('2027-03', '', months[3:]),
            ):
                with self.subTest(mode=mode, start=start, end=end):
                    page = self.client.get(f'/workspace/fees/{mode}', query_string={
                        'bill_month_from': start, 'bill_month_to': end,
                    })
                    self.assertEqual(page.status_code, 200)
                    html = page.get_data(as_text=True)
                    self.assertIn('Month range (active)', html)
                    self.assertNotIn('More filters (active)', html)
                    shown = re.findall(r'name="ids" value="(\d+)" data-challan-balance', html)
                    self.assertCountEqual(shown, [bills[month] for month in expected])

    def test_leaving_and_reenrolling_remove_and_restore_only_current_dues(self):
        from datetime import timedelta
        from school_clock import school_today
        from widget_sources import build_widgets

        today = school_today()
        month = today.strftime('%Y-%m')
        family = self.rm['family'](number='F-DUES-STATUS', data={'father': 'Test Guardian'})
        other = Student(admission_no='ACTIVE-SIBLING', name='Active Sibling', status='Active')
        db.session.add_all([family, other])
        db.session.flush()
        for student in (self.s, other):
            db.session.add(self.rm['student'](student_id=student.id, family_id=family.id,
                                             data={'campus': 'Test Campus'}))
        db.session.add(self.m['bill'](student_id=other.id, month=month, due=today - timedelta(days=1),
                                      lines=[dict(particular='Tuition Fee', amount=200000)]))
        bill = self.bill(650000, month)
        bill.due = today - timedelta(days=1)
        db.session.add(app.extensions['student_fee_plan_model'](
            student_id=self.s.id, effective=month,
            data={'lines': [{'particular': 'Tuition Fee', 'arrears': 25000}]}))
        db.session.commit()

        paid = self.post('/workspace/pay', student_id=self.s.id, bill_id=bill.id,
                         token='left_student_original_receipt', paid_date=today.isoformat(),
                         account='Cash', **{f'amount_{bill.id}': '1000'})
        self.assertEqual(paid.status_code, 302)
        original = (bill.total, bill.paid, bill.remaining, bill.version)
        self.assertEqual(original[:3], (650000, 100000, 550000))
        dashboard = app.extensions['operation_helpers']['dashboard']
        keys = {'unpaid-amount', 'unpaid-challans', 'fee-defaulters', 'paid-amount'}
        due_pages = [
            '/workspace/fees/payments',
            '/workspace/history?view=defaulters',
            '/workspace/reports/fees/defaulters',
            '/workspace/reports/fees/monthly-defaulters',
            '/workspace/reports/fees/fee-sheet',
            '/workspace/fees/add-amount',
        ]

        for status, due, count, opening in [
            ('Active', 750000, 2, 25000), ('Left', 200000, 1, 0), ('Active', 750000, 2, 25000),
        ]:
            with self.subTest(status=status):
                response = self.post('/records/student/bulk-status', status=status,
                                     student_ids=str(self.s.id), effective_date=today.isoformat(),
                                     reason='Fictional test status change')
                self.assertEqual(response.status_code, 302)
                totals = dashboard()
                self.assertEqual((totals['due'], totals['unpaid'], totals['opening_unbilled']),
                                 (due, count, opening))
                self.assertEqual(totals['this_month'], 100000)
                self.assertEqual(totals['remaining_months'][month], due)
                with app.test_request_context('/'):
                    widgets = build_widgets(app, db, Student, Employee, keys, today.replace(day=1), today, today, [])
                self.assertEqual(widgets['unpaid-amount']['value'], due)
                self.assertEqual(widgets['unpaid-challans']['value'], count)
                self.assertEqual(widgets['fee-defaulters']['value'], count)
                self.assertEqual(widgets['paid-amount']['value'], 100000)
                for path in due_pages:
                    page = self.client.get(path)
                    self.assertEqual(page.status_code, 200, path)
                    self.assertEqual(b'Test Pupil' in page.data, status == 'Active', path)
                    self.assertIn(b'Active Sibling', page.data, path)
                self.assertIn(b'Test Pupil', self.client.get('/workspace/history').data)
                self.assertIn(b'Test Pupil', self.client.get('/workspace/fees/paid-challans').data)
                summary = self.client.get('/workspace/family-fee-summary?family_no=F-DUES-STATUS')
                self.assertEqual(summary.status_code, 200)
                self.assertEqual(b'5,500' in summary.data, status == 'Active')
                self.assertEqual((bill.total, bill.paid, bill.remaining, bill.version), original)
                self.assertEqual(self.m['receipt'].query.filter_by(bill_id=bill.id, voided=False).count(), 1)

    def test_family_challan_totals_by_range_and_month(self):
        sibling=Student(admission_no='SIBLING',name='Sibling',status='Active')
        db.session.add(sibling)
        db.session.flush()
        for pupil in (self.s,sibling):
            db.session.add(self.rm['student'](student_id=pupil.id,data={'family_no':'101'}))
        november=self.bill(630000,'2026-11')
        december=self.bill(680000,'2026-12')
        december.student_id=sibling.id
        self.bill(900000,'2027-01')
        for bill,amount,discount in ((november,500,200),(december,1600,100)):
            response=self.post('/workspace/pay',student_id=bill.student_id,bill_id=bill.id,
                token=f'family_total_test_token_{bill.id}',paid_date='2026-12-15',account='Cash',
                **{f'amount_{bill.id}':str(amount),f'discount_{bill.id}':str(discount)})
            self.assertEqual(response.status_code,302)
        path='/workspace/fees/payments'
        for query,expected in (
            ('?bill_month_from=2026-01&bill_month_to=2026-12',('13,100','300','2,100','10,700')),
            ('?bill_month=2026-11',('6,300','200','500','5,600')),
        ):
            response=self.client.get(path+query)
            self.assertEqual(response.status_code,200)
            subtotal=re.search(rb'<tr class="challan-family-total">(.*?)</tr>',response.data,re.S)[1]
            self.assertIn('Family total · 101'.encode(), subtotal)
            total, discount, paid, remaining = expected
            self.assertIn(f'<span>Total Fee</span><strong>Rs. {total}</strong>'.encode(), subtotal)
            self.assertIn(f'<td>{discount}</td>'.encode(), subtotal)
            self.assertIn(f'<td>{paid}</td>'.encode(), subtotal)
            self.assertIn(f'<span>Remaining Balance</span><strong>Rs. {remaining}</strong>'.encode(), subtotal)
            self.assertNotIn(b'2027-01',response.data)
        for path in ('/workspace/fees/payments?family_no=101',
                     '/workspace/fees/challans?family_no=101',
                     '/workspace/family-payment?number=101',
                     '/workspace/family-fee-summary?family_no=101'):
            response=self.client.get(path)
            self.assertEqual(response.status_code,200,path)
            self.assertIn(b'Family total',response.data,path)
            self.assertIn(b'Sibling',response.data,path)
            self.assertIn(b'2,100',response.data,path)
        path='/workspace/fees/payments'
        self.assertEqual(self.client.get(path+'?bill_month_from=2026-12&bill_month_to=2026-01').status_code,422)

    def test_payment_discount_duplicate_guard_overpayment_and_reversal(self):
        b=self.bill();token='testtoken_abcdefghijklmnop'
        args=dict(student_id=self.s.id,bill_id=b.id,token=token,paid_date='2026-10-01',account='Cash',action='save',**{f'amount_{b.id}':'400',f'discount_{b.id}':'100'})
        self.assertEqual(self.post('/workspace/pay',**args).status_code,302)
        self.assertEqual((b.paid,b.discount,b.remaining),(40000,10000,50000))
        self.assertEqual(self.post('/workspace/pay',**args).status_code,422)
        args.update(token='newtoken_abcdefghijklmnop',**{f'amount_{b.id}':'501'})
        self.assertEqual(self.post('/workspace/pay',**args).status_code,422)
        self.assertEqual(b.remaining,50000)
        r=self.m['receipt'].query.one();self.assertEqual(self.post('/workspace/reverse-receipts',ids=str(r.id),confirm='yes').status_code,302)
        self.assertEqual(b.remaining,100000);self.assertTrue(r.voided)
    def test_fee_payment_school_totals_match_dashboard_after_payment(self):
        september = self.bill(100000)
        self.bill(250000, '2026-10')
        for status, amount in [('Inactive', 50000), ('Left', 90000)]:
            student = Student(admission_no=f'TOTALS-{status}', name=f'{status} Pupil', status=status)
            db.session.add(student)
            db.session.flush()
            db.session.add(self.m['bill'](student_id=student.id, month='2026-09', due=date(2026, 9, 10),
                                          lines=[dict(particular='Tuition Fee', amount=amount)]))
        db.session.commit()

        dashboard = app.extensions['operation_helpers']['dashboard']
        path = '/workspace/fees/payments?bill_month=2026-09'

        def summary(page, scope):
            footer = re.search(r'<tfoot class="fee-register-footer">(.*?)</tfoot>', page, re.S)
            self.assertIsNotNone(footer)
            row = re.search(rf'data-fee-totals="{scope}">(.*?)</tr>', footer[1], re.S)
            self.assertIsNotNone(row)
            heading = re.search(r'<th scope="row" colspan="14">(.*?)</th>', row[1])
            self.assertIsNotNone(heading)
            return heading[1], re.findall(r'<td>(.*?)</td>', row[1])

        before = self.client.get(path).get_data(as_text=True)
        self.assertEqual(summary(before, 'school')[1][3], 'Rs. 4,000')
        self.assertEqual(dashboard()['due'], 400000)

        paid = self.post('/workspace/pay', student_id=self.s.id, bill_id=september.id,
                         token='fee_register_totals_payment', paid_date='2026-10-01', account='Cash',
                         **{f'amount_{september.id}': '400', f'discount_{september.id}': '100'})
        self.assertEqual(paid.status_code, 302)
        page = self.client.get(path).get_data(as_text=True)
        self.assertRegex(page, r'(?s)</tbody>\s*<tfoot class="fee-register-footer">.*?</tfoot>\s*</table>')
        self.assertEqual(summary(page, 'displayed'), (
            'Displayed Challans Total', ['Rs. 1,000', 'Rs. 100', 'Rs. 400', 'Rs. 500', '1 of 1 pending', ''],
        ))
        self.assertEqual(summary(page, 'school'), (
            'School Total', ['Rs. 4,000', 'Rs. 100', 'Rs. 400', 'Rs. 3,500', '3 of 3 pending', ''],
        ))
        self.assertEqual((dashboard()['due'], dashboard()['unpaid']), (350000, 3))

    def test_atomic_multi_challan_payment(self):
        a=self.bill();b=self.bill(20000)
        r=self.post('/workspace/pay',student_id=self.s.id,mode='all',token='atomic_token_abcdefghijkl',paid_date='2026-10-01',account='Cash',**{f'amount_{a.id}':'10',f'amount_{b.id}':'201'})
        self.assertEqual(r.status_code,422);self.assertEqual(a.paid,0);self.assertEqual(self.m['receipt'].query.count(),0)
    def test_installment_preserves_combined_debt(self):
        b=self.bill();r=self.post(f'/workspace/installment/{b.id}',month='2026-11',due='2026-11-10',amount_0='300')
        self.assertEqual(r.status_code,302);self.assertEqual(sum(x.total for x in self.m['bill'].query.all()),100000)
        self.assertEqual(b.total,70000)
    def test_generate_challan_idempotent(self):
        p=self.m['workflow'](kind='fee-plans',status='Active',data=dict(name='Test plan',amount='1000',particular='Tuition',due_day='10'))
        db.session.add(p);db.session.commit()
        for _ in range(2):self.assertEqual(self.post('/workspace/generate-challans',plan_id=p.id,month='2026-09',student_ids=str(self.s.id)).status_code,302)
        self.assertEqual(self.m['bill'].query.count(),1)
    def test_attendance_upsert_invalid_rollback(self):
        for status in ['Present','Absent']:
            self.assertEqual(self.post('/workspace/attendance/student',day='2026-09-01',**{f'status_{self.s.id}':status}).status_code,302)
        self.assertEqual(self.m['daily'].query.count(),1);self.assertEqual(self.m['daily'].query.one().status,'Absent')
        self.assertEqual(self.post('/workspace/attendance/student',day='2026-09-01',**{f'status_{self.s.id}':'Invalid'}).status_code,422)
        self.assertEqual(self.m['daily'].query.one().status,'Absent')
    def test_award_marks_bounds_and_absence(self):
        r=self.post('/workspace/examination/awards',name='Test term',subject=['Math','Science'],exam_date=['2026-09-01','2026-09-02'],test_type=['Written','Oral'],total=['50','50'],teacher=[str(self.e.id),str(self.e.id)])
        self.assertEqual(r.status_code,302);p=self.m['workflow'].query.filter_by(kind='awards').one()
        self.assertEqual(self.post(f'/workspace/marks/{p.id}',**{f'mark_{self.s.id}_0':'51'}).status_code,422)
        self.assertEqual(self.m['score'].query.count(),0)
        self.assertEqual(self.post(f'/workspace/marks/{p.id}',**{f'mark_{self.s.id}_0':'45',f'state_{self.s.id}_1':'A'}).status_code,302)
        self.assertEqual(self.m['score'].query.count(),2)
        self.assertEqual(self.client.get(f'/workspace/marks/{p.id}').status_code,200)
    @patch('operations.school_today', return_value=date(2026,10,1))
    def test_salary_generation_duplicate_and_snapshot_pay_unpay(self, _today):
        db.session.add(self.rm['settings'](category='campus',value='Campus A',class_name=''))
        detail=self.rm['employee'].query.filter_by(employee_id=self.e.id).one()
        detail.data={**detail.data,'campus':'Campus A'}
        db.session.commit()
        cash=create_salary_cash_account(self,self.client,self.csrf)
        p=self.plan();db.session.add(self.m['daily'](kind='staff',person_id=self.e.id,day=date(2026,9,5),status='Absent'));db.session.commit()
        args=dict(month='2026-09',action='generate',employee_ids=str(self.e.id),attendance_based='on')
        for _ in range(2):self.assertEqual(self.post('/workspace/payroll',**args).status_code,302)
        s=self.m['salary'].query.one();self.assertEqual(s.net,990000)
        p.data={**p.data,'basic':2000000};db.session.commit();self.assertEqual(s.detail['basic'],1000000)
        payment=dict(month='2026-09',action='pay',ids=str(s.id),paid_date='2026-10-01',credit=str(cash.id),debit='auto')
        finance=app.extensions['finance_models']
        ledger=app.extensions['ledger_models']
        period=finance['period'].query.one()
        period.closed=True;db.session.commit()
        self.assertEqual(self.post('/workspace/payroll',**payment).status_code,422)
        self.assertEqual(s.paid,0)
        self.assertIsNone(s.paid_date)
        self.assertEqual(ledger['journal'].query.count(),0)
        self.assertEqual(finance['account'].query.filter_by(name='Salaries').count(),0)
        period.closed=False;db.session.commit()
        for _ in range(2):
            self.assertEqual(self.post('/workspace/payroll',**payment).status_code,302)
        self.assertEqual(s.paid,s.net)
        journal=ledger['journal'].query.filter_by(kind='salary_payment').one()
        expense=finance['account'].query.filter_by(name='Salaries').one()
        lines=ledger['line'].query.filter_by(journal_id=journal.id).all()
        self.assertEqual({(line.account_id,line.debit,line.credit) for line in lines},
                         {(expense.id,s.net,0),(cash.id,0,s.net)})
        with patch('dashboard.school_today',return_value=date(2026,10,1)):
            dashboard=self.client.get('/workspace/dashboard').get_data(as_text=True)
        self.assertRegex(dashboard,r'Oct 2026</td><td[^>]*>0</td><td[^>]*>9,900</td><td[^>]*>-9,900</td>')
        self.assertEqual(self.post('/workspace/payroll',month='2026-09',action='delete',ids=str(s.id),confirm='yes').status_code,422)
        self.assertEqual(self.post('/workspace/payroll',month='2026-09',action='unpay',ids=str(s.id)).status_code,302);self.assertEqual(s.paid,0)
        reversal=ledger['journal'].query.filter_by(kind='salary_reversal').one()
        lines=ledger['line'].query.filter_by(journal_id=reversal.id).all()
        self.assertEqual({(line.account_id,line.debit,line.credit) for line in lines},
                         {(expense.id,0,s.net),(cash.id,s.net,0)})
        for layout in ['slip','signature','report','bank']:
            self.assertEqual(self.post('/workspace/payroll',month='2026-09',action=layout,ids=str(s.id)).status_code,200)
    def test_unverified_rules_do_not_generate_invented_payroll(self):
        self.plan(annual_increment=10000)
        self.assertEqual(self.post('/workspace/payroll',month='2026-09',action='generate',employee_ids=str(self.e.id)).status_code,422)
        self.assertEqual(self.m['salary'].query.count(),0)
    def test_lecture_import_dedup_approval_and_payment(self):
        self.plan(lecture_wise=True)
        db.session.add(self.m['workflow'](kind='lecture-rates',status='Active',data=dict(employee_id=str(self.e.id),starts='2026-09',status='Active',amount='500',class_name='',section='',subject='')))
        db.session.add(self.m['daily'](kind='staff',person_id=self.e.id,day=date(2026,9,2),status='Present',lectures=2));db.session.commit()
        for _ in range(2):self.assertEqual(self.post('/workspace/lecture-import',month='2026-09').status_code,302)
        entry=self.m['workflow'].query.filter_by(kind='lecture-register').one();self.assertEqual(entry.status,'Pending')
        self.post('/workspace/register/lecture-register',action='approve',ids=str(entry.id))
        self.assertEqual(self.post('/workspace/payroll',month='2026-09',action='generate',employee_ids=str(self.e.id)).status_code,302)
        self.assertEqual(self.m['salary'].query.one().net,100000)
    def test_csrf_messages_api_and_money(self):
        self.assertEqual(self.client.post('/workspace/payroll',data={}).status_code,400)
        self.assertEqual(self.client.get('/api/v1/summary').status_code,503)
        self.assertEqual(money('0.105'),11)
        for v in ['NaN','-1','Infinity','1e100']:
            with self.assertRaises(ValueError):money(v)
        self.assertEqual(self.post('/workspace/messages',student_ids=str(self.s.id),message='Test notice').status_code,302)
        self.assertEqual(self.m['workflow'].query.filter_by(kind='message').one().status,'Provider not configured')
    def test_family_history_print_and_batch(self):
        family=self.rm['family'](number='F-TEST',data={});db.session.add(family);db.session.flush();db.session.add(self.rm['student'](student_id=self.s.id,family_id=family.id,data={}));db.session.commit();b=self.bill()
        for path in ['/workspace/history?detail=1','/workspace/history?family_view=1','/workspace/history?family=F-TEST&detail=1','/workspace/family-payment?number=F-TEST']:
            self.assertEqual(self.client.get(path).status_code,200,path)
        for layout in ['horizontal','vertical','family']:
            self.assertEqual(self.post('/workspace/fee-action',action=layout,ids=str(b.id)).status_code,200)
        self.assertEqual(self.post('/workspace/family-payment',number='F-TEST',paid_date='2026-10-01',account='Cash',token='family_token_abcdefghijkl',**{f'amount_{b.id}':'100'}).status_code,302)
        self.assertEqual(b.paid,10000)

    def test_payment_history_statement_for_blank_family_number(self):
        db.session.add(self.rm['student'](student_id=self.s.id,data={'family_no':''}))
        self.bill()
        family_key=f'Individual {self.s.id}'
        grouped=self.client.get('/workspace/history',query_string={'family_view':'1'})
        self.assertIn(f'Family {family_key}'.encode(),grouped.data)
        statement=self.client.get('/workspace/history',query_string={'family':family_key,'detail':'1'})
        self.assertEqual(statement.status_code,200)
        self.assertIn(b'Test Pupil',statement.data)
        self.assertIn(b'2026-09',statement.data)

    def test_direct_payment_breakdown_uses_the_saved_fee_head_order(self):
        bill = self.bill()
        bill.lines = [
            dict(particular='Tuition Fee', amount=350000),
            dict(particular='Books Payment', amount=200000),
            dict(particular='Annual Charges', amount=150000),
        ]
        db.session.commit()
        path = '/workspace/direct-payment'
        preview = self.client.get(path, query_string={'number': bill.id, 'lookup': 'challan'})
        self.assertEqual(preview.status_code, 200)
        html = preview.get_data(as_text=True)
        self.assertEqual(re.findall(r'data-head-balance="(\d+)"', html), ['350000', '200000', '150000'])
        self.assertIn('Fee Head Breakdown', html)
        self.assertIn('name="preview_version_{}" value="{}"'.format(bill.id, bill.version), html)
        payment = {'number': str(bill.id), 'lookup': 'challan', 'paid_date': '2026-09-15',
                   'account': 'Cash', 'token': 'partial_direct_payment_first',
                   f'amount_{bill.id}': '5000', f'preview_version_{bill.id}': str(bill.version)}
        self.assertEqual(self.post(path, **payment).status_code, 302)
        receipt = self.m['receipt'].query.one()
        self.assertEqual(receipt.notes.splitlines()[0], '[SF-LINES][[350000,0],[150000,0],[0,0]]')
        self.assertEqual(bill.remaining, 200000)

        payment.update({'token': 'partial_direct_payment_stale', f'amount_{bill.id}': '100'})
        stale = self.post(path, **payment)
        self.assertEqual(stale.status_code, 422)
        self.assertIn(b'updated fee-head breakdown', stale.data)
        self.assertEqual(self.m['receipt'].query.count(), 1)

    def test_payment_history_lists_only_received_transactions(self):
        bill = self.bill()
        self.bill(month='2026-10')
        receipt = self.m['receipt']
        db.session.add_all([
            receipt(student_id=self.s.id, bill_id=bill.id, day=date(2026, 10, 1), account='Cash',
                    amount=12000, token='history-first'),
            receipt(student_id=self.s.id, bill_id=bill.id, day=date(2026, 10, 2), account='Bank',
                    amount=23000, discount=1000, token='history-second'),
            receipt(student_id=self.s.id, bill_id=bill.id, day=date(2026, 10, 3), account='Discount only',
                    amount=0, discount=1000, token='history-discount'),
            receipt(student_id=self.s.id, bill_id=bill.id, day=date(2026, 10, 4), account='Reversed account',
                    amount=45000, voided=True, token='history-reversed'),
        ])
        db.session.commit()

        response = self.client.get('/workspace/history')
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertNotRegex(page, r'<th>(Payable|Discount|Remaining|Status)</th>')
        self.assertLess(page.index('<td>2026-10-02</td>'), page.index('<td>2026-10-01</td>'))
        self.assertIn('Rs. 350', page)
        self.assertNotIn('Discount only', page)
        self.assertNotIn('Reversed account', page)

        csv = self.client.get('/workspace/history?paid_from=2026-10-02&paid_to=2026-10-02&export=csv')
        lines = csv.get_data(as_text=True).splitlines()
        self.assertEqual(csv.status_code, 200)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[1].startswith('2026-10-02,'))
        self.assertTrue(lines[1].endswith(',2026-09,Bank,230.00'))


    def test_sandwich_disabled_including_old_plan_flags(self):
        self.plan(sandwich_leave=True)
        self.assertEqual(self.post('/workspace/payroll',month='2026-09',action='generate',employee_ids=str(self.e.id)).status_code,302)
        salary=self.m['salary'].query.one();self.assertFalse(salary.detail['plan']['sandwich_leave']);self.assertEqual(salary.net,1000000)
        self.assertNotIn(b'name="sandwich_leave"',self.client.get('/workspace/salary-plans').data)
    def test_exam_maximum_marks_blank_and_user_defined(self):
        html=self.client.get('/workspace/examination/awards').data.decode();self.assertIn('name="total" type="number" min="0.01" step="0.01" value=""',html)
        args=dict(name='Variable marks',subject=['Math','English','Science'],exam_date=['2026-09-01']*3,test_type=['Written']*3,total=['20','30','50'])
        self.assertEqual(self.post('/workspace/examination/awards',**args).status_code,302)
        w=self.m['workflow'].query.filter_by(kind='awards').one();self.assertEqual([p['total'] for p in w.data['papers']],[20,30,50])
        args.update(name='Missing marks',total=['20','30']);self.assertEqual(self.post('/workspace/examination/awards',**args).status_code,422)
        self.assertEqual(self.m['workflow'].query.filter_by(kind='awards').count(),1)

if __name__=='__main__':unittest.main()

