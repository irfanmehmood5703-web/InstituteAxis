"""Report calculations must reflect receipt dates and never invent allocations."""
import os,unittest
from datetime import date
os.environ['DATABASE_URL']='sqlite:///:memory:'
from app import app,db,Student,Employee

class ReportTests(unittest.TestCase):
    def setUp(self):
        app.config.update(TESTING=True,SECRET_KEY='report-test')
        self.ctx=app.app_context();self.ctx.push();db.drop_all();db.create_all();self.m=app.extensions['ops_models'];self.rm=app.extensions['record_models']
        self.s=Student(admission_no='R1',name='Fictional Pupil',father='Fictional Father',class_name='Class One',status='Active');self.empty=Student(admission_no='R2',name='No Challan Pupil',class_name='Class One',status='Active')
        self.e=Employee(employee_no='T1',name='Fictional Teacher',role='Subject Teacher',status='Active');db.session.add_all([self.s,self.empty,self.e]);db.session.flush()
        self.bill=self.m['bill'](student_id=self.s.id,month='2026-09',due=date(2026,9,10),lines=[dict(particular='Tuition',amount=100000)],paid=25000,discount=5000)
        db.session.add(self.bill);db.session.flush();db.session.add(self.m['receipt'](student_id=self.s.id,bill_id=self.bill.id,amount=25000,discount=5000,day=date(2026,10,2),account='Cash',token='fixture-receipt'))
        db.session.commit();self.c=app.test_client()
    def tearDown(self):db.session.remove();db.drop_all();self.ctx.pop()
    def get(self,path):return self.c.get('/workspace/reports/'+path)
    def test_day_wise_filters_receipt_date_not_bill_month(self):
        path='fees/daily-fees?group_by=account&export=csv'
        sep=self.get(path+'&from=2026-09&to=2026-09').data.decode()
        oct=self.get(path+'&from=2026-10&to=2026-10').data.decode()
        self.assertNotIn('2026-10-02,Cash,1,250,50',sep)
        self.assertIn('2026-10-02,Cash,1,250,50',oct)
        self.assertNotIn('2026-10-02,Cash,1,250,50',self.get(path+'&from=2026-10&to=2026-10&account=Bank').data.decode())

    def test_student_lookup_filters_fee_report_rows_totals_and_exports(self):
        other_bill = self.m['bill'](student_id=self.empty.id, month='2026-09',
                                   due=date(2026, 9, 10), lines=[dict(particular='Tuition', amount=90000)],
                                   paid=90000)
        db.session.add(other_bill)
        db.session.flush()
        db.session.add(self.m['receipt'](student_id=self.empty.id, bill_id=other_bill.id,
                       amount=90000, day=date(2026, 10, 2), account='Cash', token='other-pupil'))
        db.session.commit()
        for view in ('student-fees', 'daily-fees', 'fee-report', 'fee-sheet'):
            for lookup in ('  fictional   pupil ', f'#{self.s.id}'):
                with self.subTest(view=view, lookup=lookup):
                    page = self.c.get(f'/workspace/reports/fees/{view}',
                                      query_string={'from': '2026-01', 'to': '2026-12', 'student_name': lookup})
                    self.assertEqual(page.status_code, 200)
                    self.assertIn(b'1 matching rows', page.data)
                    self.assertIn(b'Fictional Pupil', page.data)
                    self.assertNotIn(b'No Challan Pupil', page.data)
        daily = self.get('fees/daily-fees?from=2026-01-01&to=2026-12-19&student_name=Fictional+Pupil')
        self.assertIn(b'Total Fee Collected (Rs.)</span><b>250</b>', daily.data)
        status = self.get('fees/student-fees?from=2026-01&to=2026-12&student_name=Fictional+Pupil')
        self.assertIn(b'Paid</span><b>250</b>', status.data)
        csv = self.get('fees/daily-fees?from=2026-01-01&to=2026-12-19&student_name=Fictional+Pupil&export=csv')
        self.assertIn(b'Total', csv.data)
        self.assertNotIn(b'No Challan Pupil', csv.data)

    def test_family_filter_keeps_matching_household_and_respects_campus(self):
        family = self.rm['family'](number='F-TEST', data={'father': 'Official Guardian'})
        stranger = Student(admission_no='R3', name='Unrelated Pupil', class_name='Class Two', status='Active')
        db.session.add_all([family, stranger])
        db.session.flush()
        db.session.add_all([
            self.rm['student'](student_id=self.s.id, family_id=family.id, data={'campus': 'North'}),
            self.rm['student'](student_id=self.empty.id, family_id=family.id, data={'campus': 'South'}),
            self.rm['student'](student_id=stranger.id, data={'campus': 'North'}),
        ])
        for pupil in (self.empty, stranger):
            db.session.add(self.m['bill'](student_id=pupil.id, month='2026-09', due=date(2026, 9, 10),
                                         lines=[dict(particular='Tuition', amount=30000)]))
        db.session.commit()

        path = 'fees/family-defaulters?from=2026-09&to=2026-09'
        for lookup in ('fictional+pupil', 'official+guardian', 'f-test', f'%23{self.s.id}'):
            with self.subTest(lookup=lookup):
                page = self.get(f'{path}&family_q={lookup}').data
                self.assertIn(b'1 matching rows', page)
                self.assertIn(b'Remaining</span><b>1,000</b>', page)
                self.assertIn(b'No Challan Pupil', page)
                self.assertNotIn(b'Unrelated Pupil', page)
        scoped = self.get(path + '&family_q=f-test&campus=North&export=csv').data.decode()
        self.assertIn('F-TEST,Official Guardian,Fictional Pupil,"1,000",50,250,700', scoped)
        self.assertNotIn('No Challan Pupil', scoped)
        self.assertIn(b'0 matching rows', self.get(path + '&family_q=missing').data)

    def test_class_particular_filter_combines_class_and_fee_head(self):
        self.bill.lines = [dict(particular='Tuition', amount=60000),
                           dict(particular='Tuition — First Time Arrears', amount=20000),
                           dict(particular='Books', amount=20000)]
        self.empty.class_name = 'Class Two'
        db.session.add(self.m['bill'](student_id=self.empty.id, month='2026-09', due=date(2026, 9, 10),
                                     lines=[dict(particular='Tuition', amount=50000)]))
        db.session.commit()
        path = 'fees/class-fees?from=2026-09&to=2026-09&class_name=Class+One'
        exact = self.get(path + '&particular=tuition&export=csv').data
        self.assertIn(b'Class One,Tuition,1,600,Allocation unavailable', exact)
        self.assertNotIn(b'Arrears', exact)
        self.assertNotIn(b'Class Two', exact)
        self.assertIn(b'2 matching rows', self.get(path + '&particular=tuit').data)

    def test_class_fee_post_redirects_to_filtered_get_without_changing_records(self):
        from urllib.parse import parse_qs, urlsplit
        from werkzeug.datastructures import MultiDict
        url='/workspace/reports/fees/class-fees'
        page=self.c.post(url, data=MultiDict([('from','2026-10'),('to','2026-10'),
                       ('period_basis','payment'),('particular','Tuition'),
                       ('class_name','Class One'),('class_name','Class Two'),
                       ('export','csv'),('_csrf','not-in-url'),('next','https://example.com')]))
        self.assertEqual(page.status_code,303)
        target=urlsplit(page.headers['Location'])
        self.assertEqual(target.path,url)
        params=parse_qs(target.query)
        self.assertEqual(params['class_name'],['Class One','Class Two'])
        self.assertNotIn('_csrf',params)
        self.assertNotIn('next',params)
        report=self.c.get(page.headers['Location'])
        self.assertEqual(report.status_code,200)
        self.assertIn(b'Class One,Tuition,1,250,50',report.data)
        self.assertEqual(self.m['receipt'].query.count(),1)
        self.assertEqual(self.c.post('/workspace/reports/fees/student-fees').status_code,405)

    def test_class_particular_payment_month_uses_saved_receipt_allocations(self):
        self.bill.lines = [dict(particular='Tuition', amount=80000),
                           dict(particular='Books', amount=20000)]
        receipt = self.m['receipt'].query.filter_by(token='fixture-receipt').one()
        receipt.notes = '[SF-LINES][[20000,5000],[5000,0]]'
        db.session.add(self.m['receipt'](student_id=self.s.id, bill_id=self.bill.id,
                       amount=9000, day=date(2026, 10, 3), account='Cash', token='voided-head', voided=True))
        db.session.commit()
        path = 'fees/class-fees?period_basis=payment&particular=Books'
        oct_report = self.get(path + '&from=2026-10&to=2026-10&export=csv').data.decode()
        self.assertIn('Class One,Books,1,50,0', oct_report)
        self.assertNotIn('Tuition', oct_report)
        sept_report = self.get(path + '&from=2026-09&to=2026-09&export=csv').data.decode()
        self.assertNotIn('Class One,Books', sept_report)
        page = self.get(path + '&from=2026-10&to=2026-10')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'<select id="particular" name="particular">', page.data)
        self.assertIn(b'Verified Fee Received (Rs.)</span><b>50</b>', page.data)
        receipt.notes = ''
        db.session.commit()
        legacy = self.get(path + '&from=2026-10&to=2026-10&export=csv').data.decode()
        self.assertIn('Allocation unavailable', legacy)
        self.assertIn('Verified total (incomplete)', legacy)

    def test_defaulters_grand_total_matches_filtered_rows_and_exports(self):
        import csv
        from io import StringIO, BytesIO
        from openpyxl import load_workbook
        db.session.add(self.m['bill'](student_id=self.empty.id,month='2026-09',due=date(2026,9,10),
            lines=[dict(particular='Tuition',amount=90000)],paid=10000,discount=2000))
        db.session.commit()
        path='fees/defaulters?from=2026-09&to=2026-09'
        page=self.get(path)
        self.assertIn(b'Grand Total (2 students)',page.data)
        self.assertNotIn(b'defaulter-grand-summary',page.data)
        self.assertEqual(page.data.count(b'class="report-grand-total-row defaulter-total-row"'),1)
        self.assertIn(b'<small class="no-print report-total-caption">Total Payable</small><strong>1,900</strong>',page.data)
        self.assertIn(b'<small class="no-print report-total-caption">Total Discount</small><strong>70</strong>',page.data)
        self.assertIn(b'<small class="no-print report-total-caption">Total Paid</small><strong>350</strong>',page.data)
        self.assertIn(b'<small class="no-print report-total-caption">Total Remaining</small><strong>1,480</strong>',page.data)
        rows=list(csv.reader(StringIO(self.get(path+'&export=csv').data.decode('utf-8-sig'))))
        self.assertEqual(len(rows[-1]),len(rows[0]))
        self.assertEqual(rows[-1][9:],['2','1,900','70','350','1,480','2'])
        self.assertEqual(rows[-1][0],'Grand Total (2 students)')
        filtered=list(csv.reader(StringIO(self.get(path+'&student_name=fictional&export=csv').data.decode('utf-8-sig'))))
        self.assertEqual(filtered[-1][9:],['1','1,000','50','250','700','1'])
        empty=list(csv.reader(StringIO(self.get(path+'&student_name=missing&export=csv').data.decode('utf-8-sig'))))
        self.assertEqual(empty[-1][9:],['0','0','0','0','0','0'])
        workbook=load_workbook(BytesIO(self.get(path+'&export=xlsx').data),read_only=True)
        total=list(workbook['Report'].values)[-1]
        self.assertEqual(total[9:],(2,1900,70,350,1480,2))
        workbook.close()

    def test_family_and_monthly_defaulter_grand_totals_filtered_and_exported(self):
        import csv
        from io import StringIO, BytesIO
        from openpyxl import load_workbook
        # Two students in one family, one student with two pending months.
        family=self.rm['family'](number='TOTAL-FAMILY',data={'father':'Fictional Guardian'})
        db.session.add(family);db.session.flush()
        for student in (self.s,self.empty):
            db.session.add(self.rm['student'](student_id=student.id,family_id=family.id,data={'campus':'North'}))
        db.session.add(self.m['bill'](student_id=self.empty.id,month='2026-09',due=date(2026,9,10),
            lines=[dict(particular='Tuition',amount=90000)],paid=10000,discount=2000))
        db.session.add(self.m['bill'](student_id=self.s.id,month='2026-10',due=date(2026,10,10),
            lines=[dict(particular='Tuition',amount=50000)],paid=5000,discount=1000))
        # Fully settled bill counts in family totals but not monthly defaulter rows.
        db.session.add(self.m['bill'](student_id=self.s.id,month='2026-11',due=date(2026,11,10),
            lines=[dict(particular='Tuition',amount=10000)],paid=10000))
        db.session.commit()
        def get_csv(path):
            return list(csv.reader(StringIO(self.get(path+'&export=csv').data.decode('utf-8-sig'))))
        for view,expected,label,start in (
            ('family-defaulters',['2,500','80','500','1,920'],'Grand Total (1 family)',3),
            ('monthly-defaulters',['2,400','80','400','1,920'],'Grand Total (2 students)',4)):
            path=f'fees/{view}?from=2026-09&to=2026-11'
            page=self.get(path)
            self.assertEqual(page.status_code,200)
            self.assertIn(label.encode(),page.data)
            self.assertNotIn(b'defaulter-grand-summary',page.data)
            self.assertEqual(page.data.count(b'class="report-grand-total-row defaulter-total-row"'),1)
            self.assertIn(b'<small class="no-print report-total-caption">Total Remaining</small><strong>1,920</strong>',page.data)
            self.assertIn(b'wide-fee-report-print',page.data)
            self.assertIn(f'colspan="{start}" scope="row"'.encode(),page.data)
            rows=get_csv(path);self.assertEqual(len(rows[-1]),len(rows[0]))
            self.assertEqual(rows[-1][start:],expected)
            book=load_workbook(BytesIO(self.get(path+'&export=xlsx').data),read_only=True)
            self.assertEqual(list(book['Report'].values)[-1][start:],tuple(int(x.replace(',','')) for x in expected))
            book.close()
        family_path='fees/family-defaulters?from=2026-09&to=2026-11'
        self.assertEqual(get_csv(family_path+'&family_q=missing')[-1][3:],['0','0','0','0'])
        month_path='fees/monthly-defaulters?from=2026-09&to=2026-11'
        self.assertEqual(get_csv(month_path+'&pending_months=2')[-1][4:],['1,500','60','300','1,140'])
        self.assertEqual(get_csv(month_path+'&student_name=missing')[-1][4:],['0','0','0','0'])

    def test_defaulters_search_and_monthly_pending_filter(self):
        path = '?from=2026-09&to=2026-09&student_name='
        for view in ('defaulters', 'monthly-defaulters'):
            with self.subTest(view=view):
                self.assertIn(b'1 matching rows', self.get('fees/' + view + path + f'%23{self.s.id}').data)
                self.assertIn(b'0 matching rows', self.get('fees/' + view + path + 'missing').data)
                self.assertIn(b'0 matching rows',
                              self.get('fees/' + view + path + 'fictional&pending_months=2').data)

    def test_single_student_collection_print_data_has_zero_months_and_saved_fee_heads(self):
        self.bill.lines = [dict(particular='Tuition', amount=80000), dict(particular='Books', amount=20000)]
        receipt = self.m['receipt'].query.filter_by(token='fixture-receipt').one()
        receipt.notes = '[SF-LINES][[20000,5000],[5000,0]]'
        db.session.add(self.m['receipt'](student_id=self.s.id, bill_id=self.bill.id,
                       amount=2000, day=date(2026, 12, 19), account='Cash', token='legacy-payment'))
        db.session.commit()
        page = self.get('fees/daily-fees?from=2026-01-01&to=2026-12-19&student_name=Fictional+Pupil')
        self.assertEqual(page.status_code, 200)
        for detail in (b'January 2026</th><td>0</td><td>0</td>',
                       b'October 2026</th><td>1</td><td>250</td>',
                       b'December 2026</th><td>1</td><td>20</td>',
                       b'Tuition: Rs. 200 received, Rs. 50 discount',
                       b'Books: Rs. 50 received', b'Fee head not recorded',
                       b'Total Fee Collected (Rs.)</span><b>270</b>'):
            self.assertIn(detail, page.data)

    def test_detail_fee_report_includes_empty_months_and_separates_receipt_dates(self):
        from re import search

        db.session.add(self.m['receipt'](student_id=self.s.id, bill_id=self.bill.id,
                       amount=70000, day=date(2026, 8, 1), account='Cash', token='voided',
                       voided=True))
        db.session.commit()
        page = self.get('fees/fee-report?from=2026-08&to=2026-12')
        self.assertEqual(page.status_code, 200)
        expected = {
            '2026-08': ('0', '0', '0', '0', '0'),
            '2026-09': ('1,000', '50', '250', '700', '0'),
            '2026-10': ('0', '0', '0', '0', '250'),
            '2026-11': ('0', '0', '0', '0', '0'),
            '2026-12': ('0', '0', '0', '0', '0'),
        }
        for month, amounts in expected.items():
            row = search(fr'<tr data-report-month="{month}">\s*<th[^>]*>[^<]+</th>\s*((?:<td>[^<]+</td>)+)',
                         page.data.decode())
            self.assertIsNotNone(row, month)
            self.assertEqual(row[1], ''.join(f'<td>{value}</td>' for value in amounts))

    def test_daily_collection_shows_student_totals_and_receiving_details(self):
        import csv
        from io import BytesIO, StringIO
        from openpyxl import load_workbook

        second = Student(admission_no='R3', name='Second Pupil', class_name='Class Two', status='Active')
        db.session.add(second)
        db.session.flush()
        db.session.add(self.rm['student'](student_id=self.s.id, data={
            'family_no':'F-42','campus':'Campus A','roll_no':'0007','section':'A'}))
        second_bill = self.m['bill'](student_id=second.id,month='2026-10',due=date(2026,10,10),
                                     lines=[dict(particular='Tuition',amount=100000)],paid=50000)
        db.session.add(second_bill)
        db.session.flush()
        for bill, amount, day, account, token, voided in (
            (self.bill, 15000, 2, 'Bank', 'second-installment', False),
            (second_bill, 50000, 2, 'Cash', 'other-student', False),
            (second_bill, 99000, 2, 'Cash', 'reversed-payment', True),
            (self.bill, 10000, 3, 'Cash', 'next-day', False),
        ):
            db.session.add(self.m['receipt'](student_id=bill.student_id,bill_id=bill.id,amount=amount,
                day=date(2026,10,day),account=account,token=token,voided=voided))
        db.session.commit()

        path = 'fees/daily-fees?from=2026-10-02&to=2026-10-02'
        html = self.get(path).data
        for value in (b'Fictional Pupil', b'Second Pupil', b'Fictional Father', b'F-42', b'Campus A', b'0007',
                      b'Total Fee Collected (Rs.)</span><b>900</b>', b'<tfoot>'):
            self.assertIn(value, html)
        self.assertNotIn(b'No Challan Pupil', html)

        def csv_rows(path):
            return list(csv.reader(StringIO(self.get(path+'&export=csv').data.decode('utf-8-sig'))))
        headings, first, second, total = csv_rows(path)
        self.assertEqual(headings[-3:], ['Receipts','Collected','Discount'])
        self.assertEqual(first[headings.index('Receiving Account')], 'Bank, Cash')
        self.assertEqual(first[-3:], ['2','400','50'])
        self.assertEqual(second[-3:], ['1','500','0'])
        self.assertEqual(total[-3:], ['3','900','50'])
        bank = csv_rows(path+'&account=Bank')
        self.assertEqual(len(bank), 3)
        self.assertEqual(bank[-1][-3:], ['1','150','0'])
        workbook = load_workbook(BytesIO(self.get(path+'&export=xlsx').data), data_only=True)
        self.assertEqual(list(workbook['Report'].values)[-1][-3:], (3,900,50))

    def test_bill_month_report_and_no_challan_strength(self):
        text=self.get('fees/student-fees?from=2026-09&to=2026-09&export=csv').data.decode()
        self.assertIn('Fictional Pupil',text);self.assertIn(',700,',text);self.assertIn('No Challan Pupil',text)
        self.assertIn('0,0,0,0,0,0,0,0,0,1',text)
    def test_particular_payments_not_guessed_for_legacy_mixed_bill(self):
        self.bill.lines=[dict(particular='Tuition',amount=80000),dict(particular='Books',amount=20000)];db.session.commit()
        text=self.get('fees/class-fees?from=2026-09&to=2026-09&export=csv').data.decode()
        self.assertIn('Books',text);self.assertIn('Allocation unavailable',text)
        self.assertNotRegex(text,r'(?m)(?:^|,)250(?:,|$)')
    def test_defaulter_reminder_has_only_outstanding_students(self):
        text=self.get('fees/fee-reminder?from=2026-09&to=2026-09').data.decode()
        self.assertIn('Fictional Pupil',text);self.assertNotIn('No Challan Pupil',text);self.assertRegex(text,r'(?<![\d,.])700(?![\d,.])')
        self.assertEqual(self.get('fees/defaulters?from=2026-09&to=2026-09&pending_months=2').status_code,200)
    def test_fee_reminder_filters_and_selective_print(self):
        from werkzeug.datastructures import MultiDict
        # A second pupil has outstanding fees; another student's paid bill is not printable.
        paid=Student(admission_no='PAID-QA',name='Paid Pupil',class_name='Class One',status='Active')
        db.session.add(paid);db.session.flush()
        for student,campus,section in ((self.s,'North','A'),(self.empty,'South','B'),(paid,'North','A')):
            db.session.add(self.rm['student'](student_id=student.id,data={'campus':campus,'section':section}))
        db.session.add(self.m['bill'](student_id=self.empty.id,month='2026-09',due=date(2026,9,10),
            lines=[dict(particular='Tuition',amount=50000)]))
        db.session.add(self.m['bill'](student_id=paid.id,month='2026-09',due=date(2026,9,10),
            lines=[dict(particular='Tuition',amount=10000)],paid=10000))
        db.session.commit()
        path='fees/fee-reminder?from=2026-09&to=2026-09'
        page=self.get(path)
        self.assertEqual(page.status_code,200)
        self.assertIn(b'2 Matching Students',page.data)
        self.assertIn(b'Select All',page.data)
        self.assertIn(b'Preview Selected',page.data)
        self.assertNotIn(b'Paid Pupil',page.data)
        self.assertNotIn(b'data-reminder-student=',page.data)
        filtered=self.get(path+'&campus=North&class_name=Class+One&section=A&student_name=fictional')
        self.assertIn(b'1 Matching Students',filtered.data)
        self.assertNotIn(b'No Challan Pupil',filtered.data)
        one=self.get(path+f'&print_selected=1&student_ids={self.s.id}')
        self.assertEqual(one.status_code,200)
        self.assertIn(b'1 selected reminder',one.data)
        self.assertIn(b'Fictional Pupil',one.data)
        self.assertNotIn(b'No Challan Pupil',one.data)
        self.assertEqual(one.data.count(b'data-reminder-student='),1)
        self.assertIn(b'Back to Selection',one.data)
        self.assertIn(b'onclick="window.print()">Print Selected / PDF',one.data)
        self.assertEqual(one.data.count(b'window.print()'),1)
        # Refreshing the same preview must not trigger the browser print dialog.
        refreshed=self.get(path+f'&print_selected=1&student_ids={self.s.id}')
        self.assertEqual(refreshed.status_code,200)
        self.assertEqual(refreshed.data.count(b'window.print()'),1)
        self.assertNotIn(b"window.addEventListener('load'",refreshed.data)
        two=self.get(path+f'&print_selected=1&student_ids={self.s.id}&student_ids={self.empty.id}')
        self.assertEqual(two.status_code,200)
        self.assertEqual(two.data.count(b'data-reminder-student='),2)
        self.assertEqual(self.get(path+'&print_selected=1').status_code,422)
        self.assertEqual(self.get(path+f'&print_selected=1&student_ids={paid.id}').status_code,422)
        self.assertEqual(self.get(path+f'&campus=North&print_selected=1&student_ids={self.empty.id}').status_code,422)
        self.assertEqual(self.get(path+'&print_selected=1&student_ids=999999').status_code,422)
        self.assertEqual(self.get(path+'&print_selected=1&student_ids=invalid').status_code,422)
        mass=MultiDict([('from','2026-09'),('to','2026-09'),('print_selected','1')]+[('student_ids',str(self.s.id))]*101)
        self.assertEqual(self.c.get('/workspace/reports/fees/fee-reminder',query_string=mass).status_code,422)

    def test_staff_attendance_report_staff_filters_color_totals_and_exports(self):
        from io import StringIO
        import csv
        clerk=Employee(employee_no='A2',name='Fictional Clerk',role='Clerk',status='Active')
        db.session.add(clerk);db.session.flush()
        for employee,department in ((self.e,'Academics'),(clerk,'Administration')):
            db.session.add(self.rm['employee'](employee_id=employee.id,data={'campus':'Campus A','department':department,'gender':'Female'}))
        for category,values in [('campus',['Campus A']),('department',['Academics','Administration']),('designation',['Subject Teacher','Clerk'])]:
            for value in values:db.session.add(self.rm['settings'](category=category,value=value,class_name=''))
        for person,day,state in [(self.e,1,'Present'),(self.e,2,'Late'),(clerk,1,'Absent'),(clerk,2,'Short Leave')]:
            db.session.add(self.m['daily'](kind='staff',person_id=person.id,day=date(2026,9,day),status=state))
        db.session.commit()
        path='attendance/staff-attendance-report?from=2026-09-01&to=2026-09-02'
        page=self.get(path+'&class_name=Old+Class&section=Z&academic_session=obsolete&group_name=old')
        self.assertEqual(page.status_code,200)
        self.assertIn(b'staff-attendance-report',page.data)
        self.assertIn(b'Attendance summary',page.data)
        for key,value in [('employees',2),('marked-days',4),('present',1),('absent',1),('late',1),('leave-days',1),('off-days',0)]:
            self.assertRegex(page.data,rb'data-attendance-status="'+key.encode()+rb'"><span>[^<]+</span><b>'+str(value).encode()+rb'</b>')
        for field in ('class_name','section','academic_session','group_name'):
            self.assertNotIn(('name="'+field+'"').encode(),page.data)
        self.assertIn(b'Active employees only',page.data)
        self.assertNotIn(b'Currently enrolled only',page.data)
        self.assertNotIn(b'Sandwich Leave',page.data)
        self.assertIn(b'Fictional Teacher',page.data)
        self.assertIn(b'Fictional Clerk',page.data)
        filtered=self.get(path+'&department=Academics&designation=Subject+Teacher')
        self.assertIn(b'Fictional Teacher',filtered.data)
        self.assertNotIn(b'Fictional Clerk',filtered.data)
        self.assertIn(b'data-attendance-status="present"><span>Present</span><b>1</b>',filtered.data)
        export=self.get(path+'&department=Academics&designation=Subject+Teacher&export=csv')
        rows=list(csv.reader(StringIO(export.data.decode('utf-8-sig'))))
        self.assertEqual(rows[0][:3],['ID','Name','Designation'])
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[1][1],'Fictional Teacher')
        self.assertEqual(rows[1][-1],'2')
        self.assertEqual(self.get(path+'&export=xlsx').status_code,200)
        # Historical statuses remain available instead of silently losing a marked day.
        db.session.add(self.m['daily'](kind='staff',person_id=self.e.id,day=date(2026,9,3),status='Sandwich Leave'));db.session.commit()
        self.assertIn(b'Sandwich Leave',self.get(path.replace('to=2026-09-02','to=2026-09-03')).data)

    def test_attendance_distinct_reports_and_consecutive_dates(self):
        for d in [1,2,4]:db.session.add(self.m['daily'](kind='student',person_id=self.s.id,day=date(2026,9,d),status='Absent'))
        db.session.commit()
        text=self.get('attendance/absentees?from=2026-09&to=2026-09&absence_count=2&consecutive=1&export=csv').data.decode()
        self.assertIn('3,2,',text)
        text=self.get('attendance/absentees?from=2026-09&to=2026-09&absence_count=3&consecutive=1&export=csv').data.decode();self.assertNotIn('Fictional Pupil',text)
        for view in ['combined-attendance','daily-attendance','individual-attendance','attendance-summary','attendance-sheet','staff-attendance-report']:
            self.assertEqual(self.get(f'attendance/{view}?from=2026-09&to=2026-09').status_code,200,view)
    def test_teacher_performance_excludes_absence_from_average(self):
        w=self.m['workflow'](kind='awards',status='Active',data=dict(papers=[dict(subject='Math',date='2026-09-02',type='Written',total=50,teacher=str(self.e.id))]))
        db.session.add(w);db.session.flush();db.session.add_all([self.m['score'](award_id=w.id,student_id=self.s.id,paper=0,obtained=40,state=''),self.m['score'](award_id=w.id,student_id=self.empty.id,paper=0,state='A')]);db.session.commit()
        text=self.get('teacher-performance?from=2026-09&to=2026-09&pass_mark=50&export=csv').data.decode()
        self.assertIn('Fictional Teacher,1,1,1,0,1,0,80.00%,100.00%',text)
    def test_invalid_dates_and_passmarks_rejected(self):
        for path in ['fees/fee-report?from=bad','fees/fee-report?from=2026-11&to=2026-09','teacher-performance?pass_mark=NaN','attendance/absentees?absence_count=-1']:
            self.assertEqual(self.get(path).status_code,422,path)

    def test_excel_export_uses_identical_filtered_rows_numeric_money_and_safe_strings(self):
        import io
        from openpyxl import load_workbook
        self.s.name='=HYPERLINK("https://example.invalid","unsafe")';db.session.commit()
        response=self.get('fees/student-fees?from=2026-09&to=2026-09&person_id='+str(self.s.id)+'&export=xlsx')
        self.assertEqual(response.status_code,200);self.assertIn('spreadsheetml',response.mimetype);self.assertEqual(response.headers['Cache-Control'],'no-store')
        book=load_workbook(io.BytesIO(response.data),data_only=False);sheet=book['Report'];headers=[c.value for c in sheet[1]];row=[c.value for c in sheet[2]]
        self.assertEqual(sheet.max_row,3);self.assertEqual(row[headers.index('Student')],self.s.name);self.assertEqual(sheet.cell(2,headers.index('Student')+1).data_type,'s')
        self.assertEqual(row[headers.index('Payable')],1000);self.assertEqual(row[headers.index('Remaining')],700)
        self.assertIn(('person_id',str(self.s.id)),list(book['Filters'].values));self.assertEqual(sheet.freeze_panes,'A2')
    def test_excel_attendance_has_saved_marks_and_unmarked_days(self):
        import io
        from openpyxl import load_workbook
        db.session.add(self.m['daily'](kind='student',person_id=self.s.id,day=date(2026,9,1),status='Present'));db.session.commit()
        response=self.get('attendance/attendance-sheet?from=2026-09-01&to=2026-09-02&export=xlsx');self.assertEqual(response.status_code,200)
        rows=list(load_workbook(io.BytesIO(response.data))['Report'].values);self.assertIn((self.s.id,None,self.s.name,'P','—'),rows)
    def test_individual_attendance_branding_receives_person_campus_and_saved_times(self):
        Item=app.extensions['school_settings_models']['item'];db.session.add(self.rm['employee'](employee_id=self.e.id,data={'campus':'Campus A','bank_info':'Fictional bank'}))
        db.session.add(Item(kind='hrm-branding',scope='Campus A',name='Individual Attendance Report',data=dict(header='[emp_name]|[emp_id]|[date]|[time]|[qr_status]',body='',footer='')))
        db.session.add(self.m['daily'](kind='staff',person_id=self.e.id,day=date(2026,9,1),status='Late',time_in='08:15'));db.session.commit()
        page=self.get('attendance/staff-attendance-report?from=2026-09-01&to=2026-09-01&person_id='+str(self.e.id));self.assertEqual(page.status_code,200)
        self.assertIn(b'Fictional Teacher|T1|2026-09-01|08:15 AM|Late',page.data);self.assertNotIn(b'[emp_name]',page.data)
    def test_student_attendance_branding_uses_actual_details_not_other_pupil(self):
        Item=app.extensions['school_settings_models']['item'];db.session.add(self.rm['student'](student_id=self.s.id,data={'campus':'Campus A','roll_no':'0007','section':'A'}))
        db.session.add(Item(kind='exam-branding',scope='Campus A',name='Individual Attendance Report',data=dict(header='[studentName]|[fatherName]|[rollNo]|[sectionName]|[attendance]',body='',footer='')))
        db.session.add(self.m['daily'](kind='student',person_id=self.s.id,day=date(2026,9,1),status='Absent'));db.session.commit()
        page=self.get('attendance/individual-attendance?from=2026-09&to=2026-09&person_id='+str(self.s.id));self.assertEqual(page.status_code,200);self.assertIn(b'Fictional Pupil|Fictional Father|0007|A|Absent: 1',page.data)

    def test_student_fee_sheet_month_grid_and_exports_use_saved_challan_totals(self):
        import csv,io
        suffix='?from=2026-09&to=2026-10'
        page=self.get('fees/fee-sheet'+suffix);self.assertEqual(page.status_code,200);self.assertIn(b'Sep 2026',page.data);self.assertRegex(page.data,rb'(?<![\d,.])700(?![\d,.])')
        rows=list(csv.reader(io.StringIO(self.get('fees/fee-sheet'+suffix+'&export=csv').data.decode('utf-8-sig'))))
        pupil=next(r for r in rows if 'Fictional Pupil' in r);self.assertEqual(pupil[-3:],['700','—','700'])
        rows=list(csv.reader(io.StringIO(self.get('fees/fee-sheet'+suffix+'&metric=paid&export=csv').data.decode('utf-8-sig'))));self.assertEqual(next(r for r in rows if 'Fictional Pupil' in r)[-3:],['250','—','250'])
        export=self.get('fees/fee-sheet'+suffix+'&export=xlsx');self.assertEqual(export.status_code,200);self.assertTrue(export.data.startswith(b'PK'))
        from openpyxl import load_workbook
        xrows=list(load_workbook(io.BytesIO(export.data))['Report'].values)
        xpupil=next(r for r in xrows if 'Fictional Pupil' in r);self.assertEqual(xpupil[-3:],(700,'—',700))
        only=self.get('fees/fee-sheet'+suffix+'&defaulters=1');self.assertNotIn(b'No Challan Pupil',only.data)
        for q in ['from=2025-01&to=2026-10','from=2026-09&to=2026-10&metric=bad']:
            self.assertEqual(self.get('fees/fee-sheet?'+q).status_code,422)








    def test_remaining_fee_reports_share_full_width_total_rows(self):
        import csv, io
        from openpyxl import load_workbook
        for view, start, expected in (
            ('fee-report',9,['1','1,000','50','250','700','1']),
            ('student-fees',9,['1','1,000','50','250','700','1','0','1','0','1']),
            ('fee-sheet',6,['700','0','700']),
        ):
            path=f'fees/{view}?from=2026-09&to=2026-10'
            with self.subTest(view=view):
                page=self.get(path)
                self.assertEqual(page.status_code,200)
                self.assertIn(f'<th colspan="{start}" scope="row"><span class="report-total-box report-total-label">Grand Total</span>'.encode(),page.data)
                self.assertEqual(page.data.count(b'Grand Total</span>'),1)
                rows=list(csv.reader(io.StringIO(self.get(path+'&export=csv').data.decode('utf-8-sig'))))
                self.assertEqual(len(rows[-1]),len(rows[0]))
                self.assertEqual(rows[-1][start:],expected)
                book=load_workbook(io.BytesIO(self.get(path+'&export=xlsx').data),read_only=True)
                exported=list(book['Report'].values)[-1][start:]
                self.assertEqual(exported,tuple(int(value.replace(',','')) for value in expected))
                book.close()
        filtered=self.get('fees/fee-sheet?from=2026-09&to=2026-10&metric=paid&defaulters=1&export=csv')
        self.assertEqual(list(csv.reader(io.StringIO(filtered.data.decode('utf-8-sig'))))[-1][6:],['250','0','250'])


    def test_defaulter_message_print_is_selected_read_only_get(self):
        import html, re
        path='/workspace/register/auto-reminders'
        first=self.c.get(path)
        self.assertEqual(first.status_code,200)
        with self.c.session_transaction() as sess:
            csrf=sess['record_csrf']
        preview=self.c.post(path,data={'_csrf':csrf,'action':'preview_reminders',
            'reminder_student_ids':str(self.s.id),'reminder_message':'Custom {student_name}: {remaining_fee}'})
        self.assertEqual(preview.status_code,200)
        link=re.search(r'href="([^"]+reminder_print=[^"]+)"',preview.text)
        self.assertIsNotNone(link)
        print_url=html.unescape(link.group(1))
        self.assertNotIn('Custom',print_url)
        for _ in range(2):
            page=self.c.get(print_url)
            self.assertEqual(page.status_code,200)
            self.assertIn(b'Custom Fictional Pupil: 700',page.data)
            self.assertNotIn(b'No Challan Pupil',page.data)
            self.assertEqual(page.data.count(b'data-reminder-message='),1)
            self.assertIn(b'onclick="window.print()"',page.data)
            self.assertNotIn(b'Generate selected reminders',page.data)
            self.assertNotIn(b"window.addEventListener('load'",page.data)
        self.assertEqual(self.c.get(print_url+'tampered').status_code,400)
        other=app.test_client()
        self.assertEqual(other.get(print_url).status_code,400)


    def test_individual_receipt_report_keeps_student_identity_in_exports_and_excludes_wrong_challans(self):
        import csv, io
        from openpyxl import load_workbook
        db.session.add(self.rm['student'](student_id=self.s.id,data={'campus':'North'}))
        other_bill=self.m['bill'](student_id=self.empty.id,month='2026-10',due=date(2026,10,10),
                                  lines=[dict(particular='Books',amount=99999)])
        db.session.add(other_bill);db.session.flush()
        # A malformed legacy receipt points to another pupil's challan; do not count it.
        db.session.add(self.m['receipt'](student_id=self.s.id,bill_id=other_bill.id,amount=99999,
                       day=date(2026,10,2),account='Cash',token='wrong-challan'))
        db.session.commit()
        path=f'fees/daily-fees?from=2026-10-01&to=2026-10-31&person_id={self.s.id}&campus=North'
        page=self.get(path)
        self.assertEqual(page.status_code,200)
        self.assertIn(b'Admission No. R1',page.data)
        self.assertIn(b'Campus: North',page.data)
        self.assertNotIn(b'999.99',page.data)
        rows=list(csv.reader(io.StringIO(self.get(path+'&export=csv').data.decode('utf-8-sig'))))
        headers,receipt,total=rows
        for key,value in {'SID':str(self.s.id),'Admission No.':'R1','Student':'Fictional Pupil','Campus':'North','Collected':'250'}.items():
            self.assertEqual(receipt[headers.index(key)],value)
            self.assertEqual(total[headers.index(key)],value)
        workbook=load_workbook(io.BytesIO(self.get(path+'&export=xlsx').data),read_only=True)
        xrows=list(workbook['Report'].values)
        self.assertEqual(xrows[1][headers.index('SID')],self.s.id)
        self.assertEqual(xrows[1][headers.index('Collected')],250)
        self.assertEqual(xrows[1][headers.index('Student')],'Fictional Pupil')
        workbook.close()
        # A month with no payments still identifies the student on the exported total.
        empty_path=path.replace('2026-10-01','2026-11-01').replace('2026-10-31','2026-11-30')
        rows=list(csv.reader(io.StringIO(self.get(empty_path+'&export=csv').data.decode('utf-8-sig'))))
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[-1][headers.index('Student')],'Fictional Pupil')
        self.assertEqual(rows[-1][headers.index('Collected')],'0')
