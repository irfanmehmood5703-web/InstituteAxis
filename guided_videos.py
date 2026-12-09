"""A local, read-only index of verified public InstituteAxis video guides."""
from dataclasses import dataclass
from pathlib import Path
import re
from unicodedata import category, normalize


@dataclass(frozen=True)
class Playlist:
    name: str
    id: str

    @property
    def url(self):
        return f'https://www.youtube.com/playlist?list={self.id}'


@dataclass(frozen=True)
class Video:
    title: str
    id: str
    playlist: Playlist

    @property
    def url(self):
        return f'https://www.youtube.com/watch?v={self.id}'


def load_catalogue(path):
    playlists, videos = [], []
    names, playlist_ids, placements = set(), set(), set()
    playlist = None
    for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        header = re.fullmatch(r'\[([^|\[\]]+)\|(PL[A-Za-z0-9_-]{5,48})\]', line)
        if header and header[1] not in names and header[2] not in playlist_ids:
            playlist = Playlist(*header.groups())
            playlists.append(playlist)
            names.add(playlist.name)
            playlist_ids.add(playlist.id)
            continue
        video_id, _, title = line.partition('\t')
        if (not playlist or not re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id)
                or not title or len(title) > 150 or (playlist.id, video_id) in placements):
            raise ValueError(f'Invalid guided video catalogue entry on line {number}.')
        placements.add((playlist.id, video_id))
        videos.append(Video(title, video_id, playlist))
    return tuple(playlists), tuple(videos)


PLAYLISTS, VIDEOS = load_catalogue(Path(__file__).with_suffix('.tsv'))
FEATURED_IDS = ('6q5zaDrC2QU', 'bPNWIR-OwTk', 'NXdMeVeuQ14', 'eP-vnSUAVBY')
VIDEO_BY_ID = {video.id: video for video in VIDEOS}
FEATURED = tuple(VIDEO_BY_ID[video_id] for video_id in FEATURED_IDS)

# Additional task wording, including terms used inside a lesson rather than
# in its YouTube title. Urdu/English spellings have the same search index.
ALIASES = {
    '6q5zaDrC2QU': 'add new student enrol admission register student; edit student information name record details profile; '
                   'student ka naam badalna; نیا طالب علم شامل کریں؛ طالب علم کا نام اور ریکارڈ تبدیل کریں',
    'VxKl-iOTBC4': 'new admission inquiry enquiry prospect admission query lead; داخلہ انکوائری',
    't_ao9iIooZw': 'accept approve student admission accept reject application; داخلہ منظور',
    '4BHI4AZ1FTg': 'student migration bulk import excel spreadsheet opening balance unpaid dues; طلبہ کی مائیگریشن ایکسل',
    '0ptDl4swhyg': 'migration import past paid fees previous payments excel; پرانی ادا شدہ فیس',
    'bPNWIR-OwTk': 'make create monthly fee bill billing; mahana fee ka challan banana; ماہانہ فیس چالان بنائیں',
    'idlu9UcbD_4': 'download fee voucher invoice pdf; فیس چالان پرنٹ',
    'BTqu_wkBp0g': 'collect receive student fee cash fee collection receipt voucher partial payment pay jama; فیس وصولی رسید جمع',
    'H3CrSiahy2w': 'today daily received fees collection report; آج کی فیس وصولی',
    'NXdMeVeuQ14': 'take mark enter register student attendance present absent manual; طلبہ کی حاضری لگائیں',
    'gHohVFjX9pk': 'absent repeated leave class students; بار بار غیر حاضر بچے',
    '75k2BvZTS4c': 'mark teacher employee attendance present absent; اساتذہ کی حاضری',
    'uDBjgirL0nE': 'exam schedule timetable date sheet datesheet paper exam date; امتحان پرچہ تاریخ نامہ ڈیٹ شیٹ',
    'VOPyBg-i0fY': 'roll no roll number examination slip admit card; رول نمبر سلپ',
    'eP-vnSUAVBY': 'student report card exam result card print download marksheet; طلبہ کا نتیجہ رزلٹ کارڈ پرنٹ',
    'TidujulBZAA': 'publish release send exam result parent app parents phone; والدین کو نتیجہ دکھائیں',
    'G0V0ByQ4tNs': 'make create monthly staff salary generate payroll; ماہانہ تنخواہ بنائیں',
    'iNcf5hGrKR8': 'add record school expense ledger expenditure; خرچہ اخراجات درج کریں',
    '8OFoekIN1RU': 'download APK Android install update app link mobile; موبائل ایپ ڈاؤن لوڈ',
}

FILLER = frozenset('''
a an and can do for from how i in is it me my new of on or please show the to using want way what when with
hame hamen hai hain ho hon hoga ka kai kaise kaisy kaisay kese kesay kar karain kare karein karen
karna karne karnay karo kro krna krain kren ke ki ko main mein men mujhe naya pe par per se say tareeqa tarika ye
آپ اور یہ وہ کو ہے ہیں کے کی کا پر میں سے کیسے کس کب کیا مجھے کریں کرو کرنا کرناہے بتائیں طریقہ نیا نئی
'''.split())

SYNONYMS = {
    'student': 'students pupil pupils learner learners child children bacha bache bachon طالب طلبہ طالبعلم بچہ بچے بچوں اسٹوڈنٹ سٹوڈنٹ',
    'employee': 'employees ملازم ملازمین',
    'teacher': 'teachers ustad اساتذہ استاد ٹیچر',
    'add': 'adding added include shamil dakhil شامل داخل ایڈ',
    'update': 'updates updating edit edits editing change changes correct correction modify badal badalna tabdeel تبدیلی تبدیل اپڈیٹ',
    'record': 'records information info data detail details maloomat کوائف معلومات ریکارڈ',
    'fee': 'fees فیس فیسیں',
    'challan': 'challans voucher invoice challaan chalan chalans challaanon چالان چالانوں',
    'create': 'creates creating make making banao banaye banayen banana banane banay بنائیں بنانا بنائے',
    'generate': 'generation generated generating جنریٹ',
    'receipt': 'receipts rasid raseed رسید رسیدیں',
    'payment': 'payments paid ادائیگی ادائیگیاں پیمنٹ',
    'collection': 'collect collecting receive received وصول وصولی',
    'attendance': 'hazri haziri haazri حاضری حاضر',
    'mark': 'marking lagana lagayen lagain لگائیں لگانا',
    'exam': 'exams examination imtihan imtehan امتحان امتحانات',
    'result': 'results resultcard natija nateeja نتیجہ نتائج رزلٹ',
    'paper': 'papers parcha parchay پیپر پرچہ پرچے',
    'datesheet': 'datesheets ڈیٹشیٹ',
    'print': 'prints printing chapain پرنٹ چھاپیں',
    'admission': 'admissions dakhla داخلہ داخلے',
    'inquiry': 'inquiries enquiry enquiries انکوائری درخواست',
    'monthly': 'month mahana ماہانہ',
    'daily': 'today aaj آج روزانہ',
    'salary': 'salaries tankhwa tankhwah تنخواہ پےرول',
    'report': 'reports رپورٹ رپورٹیں',
    'parent': 'parents walidain والدین',
    'app': 'apps ایپ',
    'notice': 'notices اطلاع نوٹس',
    'import': 'imports importing upload درآمد اپلوڈ',
    'transfer': 'transfers migration migrate migrating منتقلی مائیگریشن',
    'setup': 'setting settings configure configuration سیٹنگ ترتیبات',
    'class': 'classes جماعت کلاس',
    'phone': 'phones mobile mobiles موبائل فون',
}
SPELLING = str.maketrans('يكهى', 'یکہی')


def plain(text):
    return ''.join(ch for ch in normalize('NFKC', text).translate(SPELLING).casefold()
                   if category(ch) != 'Mn' and ch != 'ـ')


WORD = re.compile(r'[^\W_]+')
VOCABULARY = {word: root for root, variants in SYNONYMS.items() for word in WORD.findall(plain(variants))}
STOP = frozenset(plain(word) for word in FILLER)


def terms(text):
    text = plain(text)
    text = re.sub(r'\b(?:date[ -]sheet|ڈیٹ\s+شیٹ)\b', 'datesheet', text)
    text = re.sub(r'\bطالب\s+علم\b', 'student', text)
    return tuple(VOCABULARY.get(word, word) for word in WORD.findall(text) if word not in STOP)


INDEX = tuple((video, terms(video.title), terms(ALIASES.get(video.id, '')), terms(video.playlist.name))
              for video in VIDEOS)


def search_videos(query):
    keywords = tuple(dict.fromkeys(terms(query)))
    if not keywords or len(keywords) > 15:
        return []
    phrase = ' '.join(keywords)
    ranked = []
    for video, title, aliases, group in INDEX:
        score = 0
        for word in keywords:
            if word in title:
                score += 12
            elif word in aliases:
                score += 9
            elif word in group:
                score += 5
            elif len(word) >= 4 and any(t.startswith(word) for t in (*title, *aliases, *group)):
                score += 3
            else:
                break
        else:
            if len(keywords) > 1 and any(f' {phrase} ' in f' {" ".join(words)} ' for words in (title, aliases)):
                score += 8
            ranked.append((score, video))
    seen = set()
    hits = []
    for _, video in sorted(ranked, key=lambda row: row[0], reverse=True):
        if video.id not in seen:
            seen.add(video.id)
            hits.append(video)
    return hits
