"""Dashboard layout persistence, isolation, stale saves and live-data links."""
import os
import re
import unittest
from datetime import date,timedelta
from unittest.mock import patch
from werkzeug.datastructures import MultiDict
os.environ['DATABASE_URL']='sqlite:///:memory:'
from app import app,db,Student
from dashboard import KEYS, WIDGETS, SUMMARY_KEYS
from school_clock import school_today


class DashboardTests(unittest.TestCase):
    def setUp(self):
        app.config.update(TESTING=True,SECRET_KEY='dashboard-fictional',IDENTITY_ENFORCE_IN_TESTS=False)
        self.ctx=app.app_context();self.ctx.push();db.drop_all();db.create_all()
        self.model=app.extensions['dashboard_preference_model']
        self.c=app.test_client();self.c.get('/workspace/dashboard')
        with self.c.session_transaction() as sess:self.csrf=sess['record_csrf']

    def tearDown(self):
        db.session.remove();db.drop_all();self.ctx.pop()

    def payload(self,**changes):
        data=dict(_csrf=self.csrf,widgets=list(KEYS),order=list(KEYS),mode='widgets',columns='3',quick='on',version='0',action='apply')
        data.update(changes)
        return MultiDict((key,value) for key,values in data.items() for value in (values if isinstance(values,list) else [values]))

    def post(self,**changes):
        return self.c.post('/workspace/dashboard/layout',data=self.payload(**changes))

    def owner(self,id=41,client=None):
        with (client or self.c).session_transaction() as sess:
            sess['owner_id']=id;sess.pop('demo',None)
            sess.pop('dashboard_layout',None);sess.pop('dashboard_default',None)

    def test_get_has_controls_and_does_not_write_a_default(self):
        response=self.c.get('/workspace/dashboard')
        self.assertEqual(response.status_code,200)
        for label in [b'Add Widgets',b'Customise',b'Make this my default dashboard',b'Simple Dashboard',b'Advanced settings']:
            self.assertIn(label,response.data)
        self.assertEqual(response.data.count(b'data-dashboard-widget='),len(KEYS))
        self.assertEqual(self.model.query.count(),0)

    def test_apply_preserves_selection_order_and_appearance_until_restore(self):
        order=list(reversed(KEYS))
        self.assertEqual(self.post(widgets=['active','queries'],order=order,columns='1',compact='on',quick='').status_code,302)
        page=self.c.get('/workspace/dashboard').data
        self.assertEqual(page.count(b'data-dashboard-widget='),2)
        self.assertLess(page.index(b'data-dashboard-widget="active"'),page.index(b'data-dashboard-widget="queries"'))
        self.assertIn(b'columns-1 compact',page)
        self.assertNotIn(b'ACTIVE EMPLOYEES',page)
        self.assertEqual(self.model.query.count(),0)
        self.post(action='restore')
        self.assertEqual(self.c.get('/workspace/dashboard').data.count(b'data-dashboard-widget='),len(KEYS))

    def test_owner_default_survives_a_new_session_and_other_owner_is_independent(self):
        self.owner()
        self.assertEqual(self.post(action='default',widgets=['due'],columns='2').status_code,302)
        self.assertEqual(self.model.query.one().owner_key,'owner:41')
        other=app.test_client();self.owner(client=other)
        self.assertEqual(other.get('/workspace/dashboard').data.count(b'data-dashboard-widget='),1)
        self.owner(42,other)
        self.assertEqual(other.get('/workspace/dashboard').data.count(b'data-dashboard-widget='),len(KEYS))

    def test_pinned_widgets_are_saved_above_overview_in_widget_order(self):
        self.owner()
        self.assertEqual(self.post(action='default', widgets=['active', 'queries', 'unpaid'],
                                   order=['unpaid', 'queries', 'active'],
                                   pinned=['active', 'unpaid']).status_code, 302)
        other = app.test_client()
        self.owner(client=other)
        page = other.get('/workspace/dashboard').data
        unpaid = b'data-dashboard-widget="unpaid"'
        active = b'data-dashboard-widget="active"'
        overview = b'id="dashboard-overview-title"'
        self.assertLess(page.index(unpaid), page.index(active))
        self.assertLess(page.index(active), page.index(overview))
        self.assertLess(page.index(overview), page.index(b'data-dashboard-widget="queries"'))
        self.assertEqual(page.count(unpaid), 1)
        self.assertEqual(page.count(active), 1)

    def test_demo_default_is_session_only_not_shared(self):
        with self.c.session_transaction() as sess:sess['demo']=True
        self.post(action='default',widgets=['active'])
        self.assertEqual(self.c.get('/workspace/dashboard').data.count(b'data-dashboard-widget='),1)
        self.assertEqual(app.test_client().get('/workspace/dashboard').data.count(b'data-dashboard-widget='),len(KEYS))
        self.assertEqual(self.model.query.count(),0)

    def test_owner_autosave_syncs_settings_in_both_directions(self):
        self.owner()
        mobile = app.test_client()
        self.owner(client=mobile)
        mobile.get('/workspace/dashboard')
        with mobile.session_transaction() as sess:
            mobile_csrf = sess['record_csrf']
        response = self.post(action='autosave', widgets=['collected', 'due'],
                             order=['due', 'collected'], pinned=['due'], quick='')
        self.assertEqual(response.status_code, 200)
        version = response.get_json()['version']
        page = mobile.get('/workspace/dashboard').data
        self.assertNotIn(b'id="dashboard-overview-title"', page)
        self.assertLess(page.index(b'data-dashboard-widget="due"'),
                        page.index(b'data-dashboard-widget="collected"'))
        self.assertNotIn(b'Make this my default dashboard', page)

        response = mobile.post('/workspace/dashboard/layout', data=self.payload(
            _csrf=mobile_csrf, action='autosave', version=version, widgets=['active'],
            pinned=['active'], quick='on', columns='2'))
        self.assertEqual(response.status_code, 200)
        page = self.c.get('/workspace/dashboard').data
        self.assertNotIn(b'data-dashboard-widget="collected"', page)
        self.assertLess(page.index(b'data-dashboard-widget="active"'),
                        page.index(b'id="dashboard-overview-title"'))
        self.assertIn(b'personal-dashboard columns-2', page)
        self.assertEqual(self.post(action='autosave', version=version).status_code, 422)

    def test_owner_dashboard_mode_is_shared_across_sessions(self):
        self.owner()
        self.assertEqual(self.post(action='simple').status_code, 302)
        other = app.test_client()
        self.owner(client=other)
        self.assertIn(b'Your daily workspace', other.get('/workspace/dashboard').data)

    def test_summary_order_autosaves_both_directions_and_retains_widget_order(self):
        self.owner()
        mobile = app.test_client(); self.owner(client=mobile)
        mobile.get('/workspace/dashboard')
        with mobile.session_transaction() as sess: token = sess['record_csrf']
        order = list(reversed(SUMMARY_KEYS))
        widget_order = ['due', 'queries', 'active'] + [k for k in KEYS if k not in ('due','queries','active')]
        response = self.post(action='autosave', summary_order=order, widgets=['active','due'],
                             order=widget_order, pinned=['due'])
        version = response.json['version']
        page = mobile.get('/workspace/dashboard').get_data(as_text=True)
        self.assertEqual(re.findall(r'data-summary-card="([^"]+)"',page), order)
        self.assertEqual(re.findall(r'name="order" value="([^"]+)"',page), widget_order)
        self.assertEqual(re.findall(r'name="summary_order" value="([^"]+)"',page), order)
        self.assertLess(page.index('data-dashboard-widget="due"'), page.index('data-summary-card='))
        new_order = order[1:] + order[:1]
        response = mobile.post('/workspace/dashboard/layout',data=self.payload(
            _csrf=token,action='autosave',version=version,summary_order=new_order,
            widgets=['queries','active','due'],order=widget_order,pinned=['due']))
        self.assertEqual(response.status_code,200)
        page = self.c.get('/workspace/dashboard').get_data(as_text=True)
        self.assertEqual(re.findall(r'data-summary-card="([^"]+)"',page),new_order)
        self.assertLess(page.index('data-dashboard-widget="queries"'),page.index('data-dashboard-widget="active"'))
        self.assertEqual(self.post(action='autosave',version=version,summary_order=order).status_code,422)
        self.assertEqual(self.model.query.one().layout['summary_order'],new_order)

    def test_existing_saved_layout_and_older_posts_are_compatible(self):
        self.owner()
        old = dict(widgets=['due','active'],mode='widgets',columns=2,compact=False,quick=True)
        db.session.add(self.model(owner_key='owner:41',layout=old)); db.session.commit()
        page = self.c.get('/workspace/dashboard').get_data(as_text=True)
        self.assertEqual(re.findall(r'data-summary-card="([^"]+)"',page), SUMMARY_KEYS)
        self.assertEqual(re.findall(r'data-dashboard-widget="([^"]+)"',page),['due','active'])
        self.assertEqual(self.model.query.one().layout,old)
        order = list(reversed(SUMMARY_KEYS))
        self.assertEqual(self.post(action='autosave',version='1',summary_order=order).status_code,200)
        self.assertEqual(self.post(action='autosave',version='2',quick='').status_code,200)
        self.assertEqual(self.model.query.one().layout['summary_order'],order)
        self.assertEqual(self.post(action='simple').status_code,302)
        page = self.c.get('/workspace/dashboard').get_data(as_text=True)
        self.assertEqual(re.findall(r'data-summary-card="([^"]+)"',page),order)

    def test_summary_permissions_apply_to_cards_and_picker(self):
        self.owner()
        order = list(reversed(SUMMARY_KEYS))
        self.assertEqual(self.post(action='autosave',summary_order=order).status_code,200)
        with patch.dict(app.extensions['general_tools_helpers'], allowed=lambda:['active-students']):
            page = self.c.get('/workspace/dashboard').get_data(as_text=True)
        visible = ['waiting','inactive','active','students']
        self.assertEqual(re.findall(r'data-summary-card="([^"]+)"',page),visible)
        self.assertEqual(re.findall(r'name="summary_order" value="([^"]+)"',page),visible)
        self.assertEqual(self.model.query.one().layout['summary_order'],order)

    def test_stale_default_save_fails_without_overwriting(self):
        self.owner();self.post(action='default',widgets=['active'])
        self.assertEqual(self.post(action='default',widgets=['due'],version='1').status_code,302)
        self.assertEqual(self.post(action='default',widgets=['queries'],version='1').status_code,422)
        self.assertEqual(self.model.query.one().layout['widgets'],['due'])

    def test_simple_mode_preserves_widgets_and_empty_selection_is_usable(self):
        self.post(widgets=['active'],action='apply')
        self.post(action='simple')
        page=self.c.get('/workspace/dashboard').data
        self.assertIn(b'Your daily workspace',page);self.assertNotIn(b'data-dashboard-widget=',page)
        self.post(action='widgets')
        self.assertEqual(self.c.get('/workspace/dashboard').data.count(b'data-dashboard-widget='),1)
        self.post(widgets=[])
        self.assertIn(b'No widgets selected',self.c.get('/workspace/dashboard').data)

    def test_csrf_and_invalid_payloads_do_not_mutate_default(self):
        self.owner()
        self.assertEqual(self.c.post('/workspace/dashboard/layout',data={'action':'restore'}).status_code,400)
        for changes in [dict(widgets=['unknown']),dict(widgets=['active','active']),dict(order=['active']),dict(columns='4'),dict(mode='unknown'),dict(action='unknown'),dict(action='default',version='bad'),dict(summary_order=['unknown']),dict(summary_order=['students','students'])]:
            self.assertEqual(self.post(**changes).status_code,422,changes)
        self.assertEqual(self.model.query.count(),0)

    def test_widget_reports_are_real_pages_and_counts_read_saved_records(self):
        db.session.add(Student(admission_no='TEST-DASH-01',name='Fictional Dashboard Pupil',status='Active'));db.session.commit()
        self.assertEqual(app.extensions['operation_helpers']['dashboard']()['active'],1)
        for widget in WIDGETS:
            self.assertEqual(self.c.get(widget[5]).status_code,200,widget[5])
            self.assertNotIn(b'Reference pending',self.c.get(widget[5]).data,widget[5])

    def test_dashboard_summary_keeps_month_session_and_all_time_balances_distinct(self):
        today = school_today()
        first_of_month = today.replace(day=1)
        last_month = first_of_month - timedelta(days=1)
        older_month = last_month.replace(day=1) - timedelta(days=1)
        next_month = (first_of_month + timedelta(days=32)).replace(day=1)
        models = app.extensions['ops_models']
        profile = app.extensions['institute_setup_models']['profile']
        student = Student(admission_no='DASH-DUES', name='Fictional Pupil', status='Active')
        db.session.add(student)
        db.session.flush()
        db.session.add(profile(id=1, data={
            'current_session':'Fixture Session', 'year_start':last_month.replace(day=1).isoformat(),
            'year_end':(next_month - timedelta(days=1)).isoformat(),
        }))
        for billing_day, amount, paid, discount in [
            (today, 140000, 30000, 10000),
            (last_month, 250000, 50000, 0),
            (older_month, 400000, 0, 0),
            (next_month, 800000, 0, 0),
        ]:
            bill = models['bill'](student_id=student.id, month=billing_day.strftime('%Y-%m'), due=billing_day,
                                  lines=[{'amount':amount}], paid=paid, discount=discount)
            db.session.add(bill)
            db.session.flush()
            if paid:
                db.session.add(models['receipt'](student_id=student.id, bill_id=bill.id, amount=paid,
                                                day=today, account='Cash', token=billing_day.isoformat(), voided=False))
        db.session.commit()

        page = self.c.get('/workspace/dashboard').get_data(as_text=True)
        cards = page.split('<section class="dashboard-overview"', 1)[1].split('</section>', 1)[0]
        self.assertEqual(cards.count('class="dashboard-metric"'), 7)
        for label in ('TOTAL STUDENTS','ACTIVE STUDENTS','INACTIVE STUDENTS','WAITING STUDENTS'):
            self.assertIn(f'>{label}<',cards)
        self.assertIn('THIS MONTH COLLECTED', cards); self.assertIn('Rs. 800', cards)
        self.assertIn('This month’s challans remaining', cards); self.assertIn('Rs. 1,000', cards)
        self.assertIn('SESSION REMAINING', cards); self.assertIn('Rs. 3,000', cards)
        self.assertIn('TOTAL DUES', cards); self.assertIn('Rs. 15,000', cards)
        self.assertNotIn('PRESENT TODAY', cards)
        self.assertNotIn('ACTIVE EMPLOYEES', cards)
        self.assertRegex(page, rf'{today:%b %Y}</td><td[^>]*>800</td>')

        with patch.dict(app.extensions['general_tools_helpers'], allowed=lambda:['active-students','fee-collection']):
            limited = self.c.get('/workspace/dashboard').get_data(as_text=True)
        self.assertIn('THIS MONTH COLLECTED', limited)
        self.assertNotIn('This month’s challans remaining', limited)
        self.assertNotIn('SESSION REMAINING', limited)
        self.assertNotIn('TOTAL DUES', limited)

    def test_expired_academic_year_uses_current_calendar_year_and_keeps_saved_dates(self):
        report_date = date(2026, 11, 25)
        profile = app.extensions['institute_setup_models']['profile']
        db.session.add(profile(id=1, data={'current_session':'2025','year_start':'2025-01-01','year_end':'2025-12-31'}))
        student = Student(admission_no='DASH-EXPIRED', name='Fictional Pupil', status='Active')
        db.session.add(student)
        db.session.flush()
        bill = app.extensions['ops_models']['bill']
        for month, amount in [('2025-12', 90000), ('2026-11', 500000), ('2027-01', 70000)]:
            db.session.add(bill(student_id=student.id, month=month, due=report_date, lines=[{'amount':amount}]))
        db.session.commit()
        self.owner()

        with patch('dashboard.school_today', return_value=report_date):
            page = self.c.get('/workspace/dashboard').get_data(as_text=True)
        self.assertIn('YEAR REMAINING', page)
        self.assertIn('Rs. 5,000', page)
        self.assertIn('Showing the 2026 calendar year.', page)
        self.assertIn('The saved academic year ended 31 Dec 2025.', page)
        self.assertIn('from=2026-01&amp;to=2026-12', page)
        self.assertIn('#academic-year', page)
        self.assertEqual(db.session.get(profile, 1).data['year_end'], '2025-12-31')

    def test_pending_report_and_staff_month_ignore_future_attendance(self):
        models=app.extensions['ops_models'];today=date.today()
        db.session.add_all([
            models['workflow'](kind='advances',status='Pending',data={}),
            models['workflow'](kind='leave-approvals',status='Pending',data={}),
            models['workflow'](kind='increments',status='Approved',data={}),
            models['daily'](kind='staff',person_id=1,day=today,status='Present'),
            models['daily'](kind='staff',person_id=1,day=today+timedelta(days=32),status='Absent'),
        ]);db.session.commit()
        stats=app.extensions['operation_helpers']['dashboard']()
        self.assertEqual(stats['pending'],2);self.assertEqual(dict(stats['staff_counts']),{'Present':1})
        page=self.c.get('/workspace/dashboard/pending')
        self.assertEqual(page.status_code,200)
        self.assertIn(b'2 pending records',page.data);self.assertNotIn(b'Approved',page.data)
        self.assertIn(b'/workspace/register/advances',page.data)


if __name__=='__main__':unittest.main()
