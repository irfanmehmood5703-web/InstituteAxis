"""Use real owner sign-in and two separately provisioned fictional schools."""
import json
import os
import re
import tempfile
import unittest
from html import unescape
from urllib.parse import unquote, urlsplit

from flask import g
from sqlalchemy import func
from werkzeug.security import generate_password_hash
from school_clock import school_today

os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
from app import Employee, Student, app, db
from public_admission import choice_key

PASSWORD = 'Fictional-application-password'
REGISTER = '/workspace/register/queries'
MANAGE = '/workspace/admission-inquiry-link'


class PublicAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        new_settings = dict(TESTING=True, IDENTITY_ENFORCE_IN_TESTS=True,
                            INSTITUTE_DATABASE_DIR=self.tmp.name, PUBLIC_ADMISSION_ORIGIN=None)
        self.original = {key: app.config.get(key) for key in new_settings}
        app.config.update(new_settings)
        self.addCleanup(lambda: app.config.update(self.original))
        self.ctx = app.app_context()
        self.ctx.push()
        self.addCleanup(self.ctx.pop)
        db.session.remove()
        db.drop_all()
        db.create_all()
        self.addCleanup(db.drop_all)
        self.addCleanup(db.session.remove)
        provision = app.extensions['identity_helpers']['provision']
        self.school_a = provision('FICT-A', 'Fictional School A', 'owner@example.invalid', PASSWORD).id
        self.school_b = provision('FICT-B', 'Fictional School B', 'owner@example.invalid', PASSWORD).id
        self.a, self.b, self.parent = (app.test_client() for _ in range(3))
        self.login(self.a, 'FICT-A')
        self.login(self.b, 'FICT-B')
        self.seed(self.school_a, 'East', 'West', 'School A Class')
        self.seed(self.school_b, 'North', 'South', 'School B Class')

    def seed(self, sid, campus, other, name):
        with app.test_request_context('/'):
            g.institute_engine = app.extensions['identity_helpers']['engine'](sid)
            settings = app.extensions['record_models']['settings']
            setup = app.extensions['institute_setup_models']
            for label in [campus, other, 'Closed Campus']:
                db.session.add(settings(category='campus', value=label, class_name=''))
            for label in [name, 'Shared Catalog Class']:
                db.session.add(settings(category='class_name', value=label, class_name=''))
            db.session.add(setup['campus'](name='Closed Campus', active=False))
            db.session.add(setup['mapping'](campus=campus, class_name=name, active=True, data={}))
            db.session.add(setup['mapping'](campus=campus, class_name='Closed Class', active=False, data={}))
            db.session.commit()
            db.session.remove()

    def login(self, client, code):
        client.get('/auth/institute')
        self.assertEqual(client.post('/auth/institute', data={'_csrf': self.csrf(client), 'code': code}).status_code, 302)
        self.assertEqual(client.post('/auth/login', data={'_csrf': self.csrf(client), 'email': 'owner@example.invalid',
                                                        'password': PASSWORD}).status_code, 302)

    @staticmethod
    def csrf(client):
        with client.session_transaction() as browser:
            return browser['record_csrf']

    @staticmethod
    def extract(page, attr, value):
        return unescape(re.search(rf'{attr}="{value}"[^>]*?value="([^"]+)"', page).group(1))

    def enable(self, client):
        self.assertEqual(client.post(MANAGE, data={'_csrf': self.csrf(client), 'action': 'enable'}).status_code, 303)
        return urlsplit(self.extract(client.get(REGISTER).get_data(as_text=True), 'id', 'parent-inquiry-url')).path

    def submit(self, url, client=None, **updates):
        client = client or self.parent
        token = self.extract(client.get(url).get_data(as_text=True), 'name', '_form_token')
        data = {'_form_token': token, 'name': 'Fictional Learner', 'father': 'Fictional Guardian',
                'phone': '0300 000 0000', 'selection': choice_key('East', 'School A Class'),
                'notes': 'When can we visit?'}
        return client.post(url, data={**data, **updates})

    def state(self, sid):
        with app.test_request_context('/'):
            g.institute_engine = app.extensions['identity_helpers']['engine'](sid)
            ops = app.extensions['ops_models']
            table = ops['workflow']
            queries = [(row.status, dict(row.data)) for row in table.query.filter_by(kind='queries').all()]
            result = queries, db.session.query(func.count()).select_from(Student).scalar(), table.query.filter_by(kind='message').count()
            db.session.remove()
            return result

    def inquiry_notices(self, client):
        response = client.get('/workspace/notifications')
        self.assertEqual(response.status_code, 200, response.data[:400])
        return [e for e in response.json['events'] if e['key'].startswith('online-inquiry:')]

    def test_one_parent_submission_notifies_web_owner_app_and_native_feed_privately(self):
        link = self.enable(self.a)
        with app.test_request_context('/'):
            g.institute_engine = app.extensions['identity_helpers']['engine'](self.school_a)
            W = app.extensions['ops_models']['workflow']
            db.session.add(W(kind='queries', status='Active', data={'online_parent_form': True,
                           'source': 'Online parent form', 'name': 'Existing pre-release inquiry', 'campus': 'East'}))
            db.session.commit()
            db.session.remove()
        self.assertEqual(self.inquiry_notices(self.a), [])
        self.assertEqual(self.submit(link, phone='invalid').status_code, 422)
        self.assertEqual(self.inquiry_notices(self.a), [])
        self.assertEqual(self.submit(link, name='Private Fictional Name').status_code, 303)
        self.assertEqual(self.submit(link, name='Private Fictional Name', phone='+92 300 000 0000').status_code, 303)
        web, = self.inquiry_notices(self.a)
        self.assertFalse(web['read'])
        self.assertEqual(self.inquiry_notices(self.b), [])
        query_id = web['key'].split(':')[1]
        self.assertEqual(web['url'], f'{REGISTER}?sid={query_id}')
        self.assertNotIn('Private Fictional Name', json.dumps(web))
        self.assertNotIn('923000000000', json.dumps(web))
        target = self.a.get(web['url'])
        self.assertIn(b'Private Fictional Name', target.data)
        self.assertNotIn(b'Existing pre-release inquiry', target.data)
        screen = self.a.get('/owner-app/notifications?campus=East')
        self.assertIn(b'New online admission inquiry', screen.data)
        self.assertIn(f'/owner-app/open/admission-queries?sid={query_id}'.encode(), screen.data)
        self.assertNotIn(b'New online admission inquiry', self.a.get('/owner-app/notifications?campus=West').data)
        owner_tool = self.a.get(f'/owner-app/open/admission-queries?sid={query_id}')
        self.assertIn(f'{REGISTER}?sid={query_id}&amp;owner_embed=1'.encode(), owner_tool.data)
        self.assertEqual(self.a.get('/owner-app/open/admission-queries?sid=invalid').status_code, 404)
        def mobile(client):
            response = client.get('/owner-app/notification-feed?campus=West' if client == self.a
                                  else '/owner-app/notification-feed')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
            return [e for e in response.json['events'] if e['title'] == web['title']]
        native, = mobile(self.a)
        self.assertRegex(native['id'], r'^[a-f0-9]{64}$')
        self.assertEqual(mobile(self.a), [native])
        self.assertEqual(mobile(self.b), [])
        self.assertNotIn('Private Fictional Name', native['body'])
        self.assertNotIn('923000000000', native['body'])
        result = self.a.post('/workspace/notifications/read', data={'_csrf': self.csrf(self.a),
                             'key': web['key'], 'revision': web['revision']})
        self.assertEqual(result.status_code, 204)
        self.assertTrue(self.inquiry_notices(self.a)[0]['read'])
        self.assertEqual(mobile(self.a), [])
        self.assertEqual(self.a.post(REGISTER, data={'_csrf': self.csrf(self.a),
                         'query_id': query_id, 'action': 'delete_query'}).status_code, 302)
        self.assertEqual(self.inquiry_notices(self.a), [])
        self.assertEqual(self.a.post(REGISTER, data={'_csrf': self.csrf(self.a),
                         'query_id': query_id, 'action': 'restore_query'}).status_code, 302)
        self.assertTrue(self.inquiry_notices(self.a)[0]['read'])
        self.assertEqual(mobile(self.a), [])

    def test_parent_referral_is_validated_and_visible_to_the_school(self):
        link = self.enable(self.a)
        self.assertIn(b'name="referral"', self.parent.get(link).data)
        self.assertIn('حوالہ کس کا ہے؟'.encode(), self.parent.get(link+'?lang=ur').data)
        self.assertEqual(self.submit(link, referral='x'*121).status_code, 422)
        self.assertEqual(self.submit(link, referral='  Teacher   Fictional Name  ').status_code, 303)
        queries, _, _ = self.state(self.school_a)
        self.assertEqual(queries[0][1]['referral'], 'Teacher Fictional Name')
        page = self.a.get(REGISTER).data
        self.assertIn(b'Referral: Teacher Fictional Name', page)
        query_id = re.search(rb'id="query-edit-(\d+)"', page).group(1).decode()
        response = self.a.post(REGISTER, data={
            '_csrf': self.csrf(self.a), 'action': 'update_query', 'query_id': query_id,
            'name': 'Fictional Learner', 'phone': '03000000000',
        })
        self.assertEqual(response.status_code, 302)
        queries, _, _ = self.state(self.school_a)
        self.assertEqual(queries[0][1]['referral'], 'Teacher Fictional Name')

    def test_shareable_form_saves_only_one_inquiry_in_linked_school(self):
        self.assertIn(b'Create parent link', self.a.get(REGISTER).data)
        link = self.enable(self.a)
        page = self.parent.get(link)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers['Cache-Control'], 'no-store')
        self.assertIn('noindex', page.headers['X-Robots-Tag'])
        self.assertIn(b'Fictional School A', page.data)
        self.assertNotIn(b'Fictional School B', page.data)
        self.assertNotIn(b'Closed Campus', page.data)
        self.assertNotIn(b'Closed Class', page.data)
        self.assertIn('داخلے کی انکوائری', self.parent.get(link+'?lang=ur').get_data(as_text=True))
        # Opening and submitting the link while signed into School B must still
        # target A, and must not change the existing signed-in scope.
        result = self.submit(link, self.b, status='Converted', student_id='123', sms_consent='on', institute_id=str(self.school_b))
        self.assertEqual(result.status_code, 303)
        self.assertIn(b'The school has received your inquiry.', self.b.get(result.location).data)
        self.assertNotIn(b'Fictional Learner', self.b.get(REGISTER).data)
        self.assertEqual(self.state(self.school_b), ([], 0, 0))
        self.assertEqual(self.submit(link, phone='+92 (300) 000-0000').status_code, 303)
        records, students, messages = self.state(self.school_a)
        self.assertEqual((len(records), students, messages), (1, 0, 0))
        status, data = records[0]
        self.assertEqual((status, data['name'], data['campus'], data['class_name'], data['phone']),
                         ('Active', 'Fictional Learner', 'East', 'School A Class', '+923000000000'))
        self.assertEqual(data['query_date'], school_today().isoformat())
        self.assertFalse(data['sms_consent'])
        self.assertNotIn('student_id', data)
        self.assertNotIn('institute_id', data)
        page = self.a.get(REGISTER).data
        self.assertIn(b'Fictional Learner', page)
        self.assertIn(b'Online parent form', page)
        self.assertNotIn(b'Fictional Learner', self.parent.get(link).data)

    def test_control_requires_owner_and_csrf_and_revokes_old_links(self):
        self.assertEqual(self.parent.post(MANAGE, data={'action': 'enable'}).status_code, 302)
        self.assertEqual(self.a.post(MANAGE, data={'action': 'enable'}).status_code, 400)
        link = self.enable(self.a)
        self.assertEqual(self.enable(self.a), link)
        b_link = self.enable(self.b)
        self.assertNotEqual(link, b_link)
        self.assertEqual(self.submit(link).status_code, 303)
        self.assertEqual(self.a.post(MANAGE, data={'action': 'disable', '_csrf': self.csrf(self.a)}).status_code, 303)
        self.assertEqual(self.parent.get(link).status_code, 404)
        self.assertEqual(self.parent.get(b_link).status_code, 200)
        self.assertEqual(len(self.state(self.school_a)[0]), 1)
        self.assertNotEqual(self.enable(self.a), link)
        self.assertEqual(self.parent.get(link).status_code, 404)
        institute = app.extensions['identity_models']['institute']
        db.session.get(institute, self.school_b).active = False
        db.session.commit()
        self.assertEqual(self.parent.get(b_link).status_code, 404)

    def test_invalid_cross_school_class_and_csrf_do_not_write(self):
        link = self.enable(self.a)
        b_link = self.enable(self.b)
        token_b = self.extract(self.parent.get(b_link).get_data(as_text=True), 'name', '_form_token')
        self.assertEqual(self.submit(link, _form_token=token_b).status_code, 400)
        self.assertEqual(self.submit(link, selection=choice_key('North', 'School B Class')).status_code, 422)
        self.assertEqual(self.submit(link, selection=choice_key('East', 'Closed Class')).status_code, 422)
        self.assertEqual(self.submit(link, phone='not a number').status_code, 422)
        self.assertEqual(self.submit(link, name='é'*121).status_code, 422)
        self.assertEqual(self.submit(link, notes='x'*9000).status_code, 413)
        self.assertEqual(self.state(self.school_a), ([], 0, 0))
        self.assertEqual(self.state(self.school_b), ([], 0, 0))

    def test_rate_limit_is_persistent_but_does_not_block_another_school(self):
        link = self.enable(self.a)
        b_link = self.enable(self.b)
        for i in range(10):
            self.assertEqual(self.submit(link, name=f'Example Learner {i}').status_code, 303)
        self.assertEqual(self.submit(link, name='Example Learner 10').status_code, 429)
        self.assertEqual(self.submit(b_link, selection=choice_key('North', 'School B Class')).status_code, 303)
        self.assertEqual(len(self.state(self.school_a)[0]), 10)
        self.assertEqual(len(self.state(self.school_b)[0]), 1)

    def test_campus_limited_clerk_sees_only_own_campus_and_cannot_manage_link(self):
        link = self.enable(self.a)
        self.assertEqual(self.submit(link, name='Only East sibling').status_code, 303)
        self.assertEqual(self.submit(link, name='Only West sibling',
                                     selection=choice_key('West', 'Shared Catalog Class')).status_code, 303)
        self.assertEqual(len(self.state(self.school_a)[0]), 2)
        with app.test_request_context('/'):
            g.institute_engine = app.extensions['identity_helpers']['engine'](self.school_a)
            e = Employee(employee_no='CLERK-1', name='Fictional admissions clerk', role='Staff', status='Active')
            db.session.add(e)
            db.session.flush()
            staff = app.extensions['staff_account_model']
            db.session.add(staff(employee_id=e.id, username='clerk.east', password_hash=generate_password_hash(PASSWORD),
                                 active=True, data={'role': 'Staff', 'campuses': ['East'],
                                                    'permissions': {'hrm.view': ['East'], 'admissions.view': ['East']}}))
            db.session.commit()
            db.session.remove()
        clerk = app.test_client()
        clerk.get('/auth/institute')
        clerk.post('/auth/institute', data={'_csrf': self.csrf(clerk), 'code': 'FICT-A'})
        self.assertEqual(clerk.post('/auth/login', data={'_csrf': self.csrf(clerk),
                                                        'email': 'clerk.east', 'password': PASSWORD}).status_code, 302)
        listing = clerk.get(REGISTER)
        self.assertEqual(listing.status_code, 200)
        self.assertIn(b'Only East sibling', listing.data)
        self.assertNotIn(b'Only West sibling', listing.data)
        self.assertNotIn(b'parent-inquiry-url', listing.data)
        self.assertEqual(clerk.post(MANAGE, data={'_csrf': self.csrf(clerk), 'action': 'disable'}).status_code, 403)
        notice, = self.inquiry_notices(clerk)
        latest = clerk.get(notice['url'])
        self.assertEqual(latest.status_code, 200, latest.data[:400])
        self.assertIn(b'Only East sibling', latest.data)
        self.assertNotIn(b'Only West sibling', latest.data)

    def rename_school(self, sid, name):
        with app.test_request_context('/'):
            g.institute_engine = app.extensions['identity_helpers']['engine'](sid)
            profile = db.session.get(app.extensions['institute_setup_models']['profile'], 1)
            profile.data = {**profile.data, 'name': name}
            db.session.commit()
            db.session.remove()

    def test_copied_url_names_its_school_and_old_urls_still_submit(self):
        a_link = self.enable(self.a)
        b_link = self.enable(self.b)
        self.assertRegex(a_link, r'^/apply/fictional-school-a/[a-f0-9]{48}$')
        self.assertRegex(b_link, r'^/apply/fictional-school-b/[a-f0-9]{48}$')
        self.assertIn(b'Link for parents', self.a.get(REGISTER).data)
        legacy = '/apply/' + a_link.rsplit('/', 1)[1]
        self.assertIn(b'Fictional School A', self.parent.get(legacy).data)
        self.assertEqual(self.submit(legacy).status_code, 303)
        self.assertEqual(len(self.state(self.school_a)[0]), 1)
        self.assertEqual(self.state(self.school_b), ([], 0, 0))

    def test_renamed_school_keeps_links_and_uses_readable_urdu(self):
        old = self.enable(self.a)
        new_name = 'نمونہ اسکول / کیمپس'
        self.rename_school(self.school_a, new_name)
        page = self.a.get(REGISTER).get_data(as_text=True)
        actual_link = self.extract(page, 'id', 'parent-inquiry-url')
        self.assertIn('Link for parents · ' + new_name, page)
        self.assertIn('/apply/نمونہ-اسکول-کیمپس/', actual_link)
        self.assertEqual(old.rsplit('/', 1)[1], actual_link.rsplit('/', 1)[1])
        result = self.parent.get(old+'?lang=ur')
        self.assertEqual(result.status_code, 302)
        self.assertIn('/apply/نمونہ-اسکول-کیمپس/', unquote(result.location))
        new_page = self.parent.get(result.location).get_data(as_text=True)
        self.assertIn(new_name, new_page)
        self.assertIn('lang="ur"', new_page)
        response = self.submit(urlsplit(actual_link).path)
        self.assertEqual(response.status_code, 303)
        self.assertIn(b'The school has received your inquiry.', self.parent.get(response.location).data)

    def test_wrong_school_label_resolves_only_to_the_token_owners_name(self):
        a_link = self.enable(self.a)
        b_link = self.enable(self.b)
        wrong = a_link.replace('fictional-school-a', 'fictional-school-b')
        result = self.parent.get(wrong)
        self.assertEqual(result.status_code, 302)
        self.assertEqual(urlsplit(result.location).path, a_link)
        self.assertNotEqual(urlsplit(result.location).path, b_link)
        self.assertIn(b'Fictional School A', self.parent.get(result.location).data)
        self.assertEqual(self.parent.get('/apply/fictional-school-a/' + '0'*48).status_code, 404)

    def test_fake_success_url_cannot_show_a_receipt_to_new_visitor(self):
        link = self.enable(self.a)
        self.assertIn(b'Send inquiry', self.parent.get(link+'?saved=1').data)
        self.assertEqual(self.submit(link, _website='spam').status_code, 400)
        self.assertEqual(self.state(self.school_a), ([], 0, 0))
