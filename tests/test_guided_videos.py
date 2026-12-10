"""Public video catalogue, natural search examples and workspace navigation."""
import re
import unittest
from urllib.parse import urlsplit

from tests import test_how_to as fixture
from guided_videos import FEATURED, PLAYLISTS, VIDEOS, one_typo, rank_videos, search_videos


PATH = '/workspace/how-to/videos'
MANAGE_STUDENTS = 'https://www.youtube.com/watch?v=6q5zaDrC2QU'


class VideoIndexTests(unittest.TestCase):
    def test_expected_playlists_and_safe_official_link_shapes(self):
        self.assertEqual(len(PLAYLISTS), 10)
        self.assertGreaterEqual(len(VIDEOS), 204)
        self.assertTrue(all(any(v.playlist == p for v in VIDEOS) for p in PLAYLISTS))
        self.assertEqual(len({(v.id, v.playlist.id) for v in VIDEOS}), len(VIDEOS))
        self.assertEqual(len(FEATURED), 4)
        for playlist in PLAYLISTS:
            u = urlsplit(playlist.url)
            self.assertEqual((u.scheme,u.netloc,u.path), ('https','www.youtube.com','/playlist'))
            self.assertEqual(u.query, 'list=' + playlist.id)
        for video in VIDEOS:
            u = urlsplit(video.url)
            self.assertEqual((u.scheme,u.netloc,u.path), ('https','www.youtube.com','/watch'))
            self.assertEqual(u.query, 'v=' + video.id)

    def test_intent_queries_in_english_urdu_and_roman_urdu(self):
        samples = {
            'How do I add a new student?': '6q5zaDrC2QU',
            'student mein add kaise karna hai': '6q5zaDrC2QU',
            'Student ko update kaisy karna hai': '6q5zaDrC2QU',
            'طالبِ علم کا ریکارڈ کیسے تبدیل کریں؟': '6q5zaDrC2QU',
            'طالب علم میں ایڈ کیسے کرنا ہے؟': '6q5zaDrC2QU',
            'ماہانہ فیس چالان بنائیں': 'bPNWIR-OwTk',
            'فیس چالان پرنٹ': 'idlu9UcbD_4',
            'student migration': '4BHI4AZ1FTg',
            'حاضری کیسے لگائیں': 'NXdMeVeuQ14',
            'exam date sheet': 'uDBjgirL0nE',
            'student result card print': 'eP-vnSUAVBY',
        }
        for phrase, video_id in samples.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(search_videos(phrase)[0].id,video_id)
        self.assertFalse(search_videos('unknown sales tax e-bike'))
        self.assertFalse(search_videos('how do I'))

    def test_typing_prefixes_and_ordinary_typos_return_a_relevant_lesson(self):
        for phrase, video_id in (
            ('add stu', '6q5zaDrC2QU'),
            ('student ko edit kaisy krna hai', '6q5zaDrC2QU'),
            ('modify stdent record', '6q5zaDrC2QU'),
            ('how to creat monthly fee challn', 'bPNWIR-OwTk'),
            ('فیس چالان پرنٹ', 'idlu9UcbD_4'),
        ):
            with self.subTest(phrase=phrase):
                matches, related = rank_videos(phrase, live=True)
                self.assertEqual(matches[0].id, video_id)
                self.assertFalse(related)
        self.assertTrue(one_typo('stdent', 'student'))
        self.assertTrue(one_typo('feeclreks', 'feeclerks'))
        self.assertFalse(one_typo('fee', 'receipts'))
        self.assertEqual(rank_videos('pizza update',live=True),([], []))


class GuidedVideoRoutes(unittest.TestCase):
    setUp = fixture.HowToTests.setUp
    tearDown = fixture.HowToTests.tearDown

    def test_home_shows_playlist_names_and_four_videos_only(self):
        response = self.client.get(PATH)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data.count(b'https://www.youtube.com/watch?v='), 4)
        self.assertEqual(response.data.count(b'https://www.youtube.com/playlist?list='), 10)
        self.assertIn(MANAGE_STUDENTS.encode(), response.data)
        self.assertIn(b'target="_blank" rel="noopener noreferrer"', response.data)
        self.assertNotIn(b'Resolve Fee Schedule Pending After Student Import', response.data)
        self.assertNotIn(b'<iframe', response.data)
        for menu in ('/workspace/dashboard', '/workspace/how-to'):
            self.assertIn(f'href="{PATH}"'.encode(), self.client.get(menu).data)

    def test_results_are_video_links_and_replace_the_home_sections(self):
        for query in ('student ko update kaise karna hai', 'طالب علم شامل کریں', 'add or update student'):
            with self.subTest(query=query):
                response = self.client.get(PATH,query_string={'q':query})
                self.assertIn(b'Search results', response.data)
                first = re.search(rb'class="guide-lesson" href="([^"]+)"', response.data)
                self.assertEqual(first[1].decode(), MANAGE_STUDENTS)
                self.assertNotIn(b'id="guide-playlists"', response.data)
                self.assertNotIn(b'id="guide-featured"', response.data)
        query = '<script>alert(42)</script>'
        response = self.client.get(PATH,query_string={'q':query})
        self.assertIn(b'0 videos', response.data)
        self.assertIn(b'&lt;script&gt;', response.data)
        self.assertNotIn(query.encode(), response.data)

    def test_workspace_access_and_paged_broad_search(self):
        first = self.client.get(PATH,query_string={'q':'Admissions'})
        second = self.client.get(PATH,query_string={'q':'Admissions','page':2})
        self.assertIn(b'Page 1 of 2', first.data)
        self.assertIn(b'Page 2 of 2', second.data)
        self.assertNotIn(MANAGE_STUDENTS.encode(), second.data)
        self.assertEqual(self.client.post(PATH).status_code, 405)
        fixture.app.config['IDENTITY_ENFORCE_IN_TESTS'] = True
        anonymous = self.client.get(PATH)
        self.assertEqual(anonymous.status_code, 302)
        self.assertIn('/auth/institute', anonymous.location)

    def test_suggestion_route_ranks_limits_and_preserves_safe_access(self):
        path = PATH + '/suggestions'
        response = self.client.get(path,query_string={'q':'add stu'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        data = response.get_json()
        self.assertFalse(data['related'])
        self.assertIsNone(data['guide'])
        self.assertEqual(data['matches'][0]['url'],MANAGE_STUDENTS)
        self.assertLessEqual(len(self.client.get(path,query_string={'q':'admissions'}).get_json()['matches']),5)
        self.assertEqual(self.client.get(path,query_string={'q':'xyz pizza'}).get_json()['matches'],[])
        fixture.app.config['IDENTITY_ENFORCE_IN_TESTS'] = True
        self.assertEqual(self.client.get(path,query_string={'q':'add student'}).status_code,302)

    def test_new_public_lessons_resolve_to_the_exact_match_in_both_search_modes(self):
        for query,video_id in (
            ('How to add a employee','-OiEwDbFRBo'),
            ('naya mulazim shamil karein','-OiEwDbFRBo'),
            ('نیا ملازم شامل کریں','-OiEwDbFRBo'),
            ('create employee login','HlaNrRNOn20'),
            ('ملازم کا لاگ ان بنائیں','HlaNrRNOn20'),
            ('update employee','M_D1VBaw4Og'),
            ('Share the Online Parent Inquiry Form','qiF8FRp-yZc'),
            ('اضافی فیس کا واؤچر اور رسید','zDA_FU4Xvwg'),
            ('search guided videos','1EPV6kP-t2g'),
            ('رہنمائی کی ویڈیو تلاش کریں','1EPV6kP-t2g'),
            ('Owner App report voice se','B8t3lC2x7_s'),
            ('challan me amount barhana','YJRoMXYbpa0'),
            ('فیس ادائیگی منظور کریں','wUXX14rmFgg'),
        ):
            with self.subTest(query=query):
                expected=f'https://www.youtube.com/watch?v={video_id}'
                result=self.client.get(PATH+'/suggestions',query_string={'q':query}).get_json()
                self.assertFalse(result['related'])
                self.assertIsNone(result['guide'])
                self.assertEqual(result['matches'][0]['url'],expected)
                if video_id=='-OiEwDbFRBo':
                    self.assertFalse(any(item['url'].endswith('HlaNrRNOn20') for item in result['matches']))
                submitted=self.client.get(PATH,query_string={'q':query})
                self.assertEqual(submitted.status_code,200)
                first=re.search(rb'class="guide-lesson" href="([^"]+)"',submitted.data)
                self.assertIsNotNone(first)
                self.assertEqual(first[1].decode(),expected)
