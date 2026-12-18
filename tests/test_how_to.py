"""Menu coverage, real destinations, category search and private help boundaries."""
import os
import unittest
from urllib.parse import urlsplit
from flask import g

os.environ['DATABASE_URL'] = 'sqlite:///:memory:'
from app import app, db
from module_catalog import MENUS, SIDEBAR_TOOLS
from how_to_content import GUIDES, SETTINGS, UTILITY_GUIDES, TOOLS_GUIDES


class HowToTests(unittest.TestCase):
    def setUp(self):
        app.config.update(TESTING=True, IDENTITY_ENFORCE_IN_TESTS=False)
        self.ctx = app.app_context(); self.ctx.push()
        db.drop_all(); db.create_all()
        self.client = app.test_client()

    def tearDown(self):
        db.session.remove(); db.drop_all(); self.ctx.pop()
        app.config['IDENTITY_ENFORCE_IN_TESTS'] = False

    def test_every_current_menu_has_a_guide_and_real_destination(self):
        keys = {key for groups in MENUS.values() for _, items in groups for _, key in items}
        keys.update(key for _, key in SIDEBAR_TOOLS)
        self.assertEqual(set(GUIDES), keys)
        with app.test_request_context('/workspace/how-to'):
            g.school_identity = dict(scope='fictional', demo=False)
            from flask import session
            session['owner_id'] = 1
            articles = app.extensions['how_to_catalogue']()
            self.assertEqual(len(articles), len(keys)+len(SETTINGS)+len(UTILITY_GUIDES)+len(TOOLS_GUIDES)+1)
            self.assertEqual(len({a['slug'] for a in articles}), len(articles))
            for article in articles:
                rule, _ = app.url_map.bind('localhost').match(urlsplit(article['target']).path)
                self.assertNotEqual(rule, 'ops.entry', article['slug'])
                self.assertTrue(article['steps'], article['slug'])

    def test_admission_letter_search_and_old_link_use_consolidated_guide(self):
        route = '/workspace/how-to/certificates'
        results = self.client.get('/workspace/how-to', query_string={
            'q': 'Admission Letter', 'category': 'Admissions', 'fragment': 'results',
        })
        self.assertEqual(results.status_code, 200)
        self.assertIn(route.encode(), results.data)
        old = self.client.get('/workspace/how-to/admission-letter')
        self.assertEqual(old.location, route)
        guide = self.client.get(route)
        self.assertIn(b'For an Admission Letter, open its tab', guide.data)
        self.assertIn(b'/workspace/certificates', guide.data)

    def test_category_filter_search_empty_state_and_escaped_input(self):
        page = self.client.get('/workspace/how-to?category=Finance')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'Help Center', page.data)
        self.assertIn(b'Requisition Approvals', page.data)
        self.assertNotIn(b'Write separate Classwork', page.data)
        page = self.client.get('/workspace/how-to?q=Classwork')
        self.assertIn(b'Student Diary', page.data)
        self.assertNotIn(b'Read school summaries', page.data)
        page = self.client.get('/workspace/how-to', query_string={'q': '<xqzunknowntag>vzxunmatched</xqzunknowntag>'})
        self.assertIn(b'No matching guides', page.data)
        self.assertNotIn(b'<xqzunknowntag>', page.data)
        self.assertEqual(self.client.get('/workspace/how-to?category=Front%20Desk').status_code, 404)

    def test_keyword_search_ranks_migration_and_falls_back_to_matching_words(self):
        for query in ('Student migration', 'SCHOOL MIGRATION', 'migration student',
                      'migration xqzunknown', 'student migra', 'مائیگریشن'):
            with self.subTest(query=query):
                page = self.client.get('/workspace/how-to', query_string={'q': query, 'fragment': 'results'})
                self.assertEqual(page.status_code, 200)
                self.assertNotIn(b'<!doctype', page.data)
                first = page.data.split(b'<article class="help-card">', 1)[1].split(b'</article>', 1)[0]
                self.assertIn(b'/workspace/how-to/school-migration', first)
                self.assertEqual(page.headers['Cache-Control'], 'no-store')

    def test_live_fragment_respects_category_and_login(self):
        params = {'q': 'migration', 'category': 'Finance', 'fragment': 'results'}
        page = self.client.get('/workspace/how-to', query_string=params)
        self.assertNotIn(b'/workspace/how-to/school-migration', page.data)
        app.config['IDENTITY_ENFORCE_IN_TESTS'] = True
        self.assertEqual(self.client.get('/workspace/how-to', query_string=params).status_code, 302)

    def test_sidebar_tool_guides_are_searchable_and_open_the_correct_screen(self):
        for query, slug, endpoint, detail in (
            ('Class Cover', 'class-cover', 'class_cover.index', b'Teacher App'),
            ('Student Follow-up', 'student-follow-up', 'student_follow_up.index', b'Call again'),
            ('One-Click Reports', 'one-click-reports', 'ops.dashboard', b'Total collected'.lower()),
        ):
            with self.subTest(guide=slug):
                path = '/workspace/how-to/' + slug
                results = self.client.get('/workspace/how-to', query_string={'q': query})
                self.assertIn(f'href="{path}"'.encode(), results.data)
                guide = self.client.get(path)
                self.assertEqual(guide.status_code, 200)
                self.assertIn(detail, guide.data)
                destination = app.url_map.bind('localhost').build(endpoint)
                self.assertIn(f'class="button" href="{destination}"'.encode(), guide.data)

    def test_all_visible_articles_open_and_excluded_features_stay_out(self):
        with app.test_request_context('/workspace/how-to'):
            articles = app.extensions['how_to_catalogue']()
        for article in articles:
            page = self.client.get('/workspace/how-to/'+article['slug'])
            self.assertEqual(page.status_code, 200, article['slug'])
            self.assertIn(b'Step by step', page.data)
            self.assertIn(article['target'].encode().replace(b'&', b'&amp;'), page.data)
        page = self.client.get('/workspace/how-to')
        for title in (b'Front Desk', b'Student 360', b'Canteen', b'School Shop'):
            self.assertNotIn(title, page.data)
        for slug in ('general-library', 'general-feedback', 'general-leaves', 'unknown', 'student-360'):
            self.assertEqual(self.client.get('/workspace/how-to/'+slug).status_code, 404)
        self.assertEqual(self.client.post('/workspace/how-to', data={}).status_code, 405)

    def test_authentication_required_for_index_and_reader(self):
        app.config['IDENTITY_ENFORCE_IN_TESTS'] = True
        for path in ('/workspace/how-to', '/workspace/how-to/students'):
            page = self.client.get(path)
            self.assertEqual(page.status_code, 302)
            self.assertIn('/auth/institute', page.location)

