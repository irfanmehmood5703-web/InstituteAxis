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
    'qiF8FRp-yZc': 'share online admission application form parent link; send public admission inquiry form to parents; parent form ka link share; والدین کو داخلہ فارم کا لنک بھیجیں؛ آن لائن داخلہ انکوائری فارم',
    'YJRoMXYbpa0': 'add amount in generated challan; increase generated challan fee; challan me amount barhana; جاری چالان کی رقم بڑھائیں',
    'wUXX14rmFgg': 'approve fee payment; fee approve kaise karain; fee payment approval; فیس ادائیگی منظور کریں',
    'zDA_FU4Xvwg': 'issue special fee voucher and receipt; trip fee separate receipt; special fee voucher banayen; اضافی فیس کا واؤچر اور رسید',
    'IfTiroUa3JA': 'make a fee notice; print fee payment notice; school day payment notice; فیس کا نوٹس؛ فیس نوٹس پرنٹ',
    'o-ebuOYdZWE': 'pay siblings challans together; collect family fee; sibling fees record; ایک خاندان کی فیس وصول کریں',
    'rnXNEeTgw1U': 'split a fee into installments; fee ki qist banayen; فیس کی قسط بنائیں',
    'VdNW3G75YeQ': 'undo fee receipt reverse payment discount; cancel fee receipt; فیس رسید واپس کریں',
    'bCWDQt8j-UE': 'cancel freeze unfreeze unpaid bill; unpaid challan delete; بقایا چالان منجمد یا حذف کریں',
    '-OiEwDbFRBo': 'add employee; create employee profile; add new staff record; mulazim add kaise karain; naya mulazim shamil karein; نیا ملازم شامل کریں؛ ملازم کا ریکارڈ بنائیں',
    'M_D1VBaw4Og': 'update employee; change staff record; edit employee profile; mulazim ka record update; ملازم کا ریکارڈ تبدیل کریں',
    'sYF79Qn-Mwo': 'void posted journal entry; correct transaction in ledger; journal entry reverse; جرنل اندراج درست کریں',
    '1EPV6kP-t2g': 'search guided videos; find a training tutorial; video guide kaise dhoondhain; رہنمائی کی ویڈیو تلاش کریں',
    'HmtzkjhJoN8': 'change my password; set my grid columns; password change kaise; اپنا پاس ورڈ تبدیل کریں',
    'HlaNrRNOn20': 'create employee login; add employee login; create staff username; create teacher login and permissions; mulazim ka login banayen; ملازم کا لاگ ان بنائیں',
    'B8t3lC2x7_s': 'owner app ask for a report by voice; ask ai owner mobile reporting; owner app report voice se; اونر ایپ میں آواز سے رپورٹ پوچھیں',
}

FILLER = frozenset('''
a an and can do for from how i in is it me my new of on or please show the to using want way what when with
guide guided help instituteaxis learn steps tutorial video videos
hame hamen hai hain ho hon hoga ka kai kaise kaisy kaisay kese kesay kar karain kare karein karen
karna karne karnay karo kro krna krain kren ke ki ko main mein men mujhe naya pe par per se say tareeqa tarika ye
آپ اور یہ وہ کو ہے ہیں کے کی کا پر میں سے کیسے کس کب کیا مجھے کریں کرو کرنا کرناہے بتائیں طریقہ نیا نئی
'''.split())

SYNONYMS = {
    'student': 'students pupil pupils learner learners child children bacha bache bachon طالب طلبہ طالبعلم بچہ بچے بچوں اسٹوڈنٹ سٹوڈنٹ',
    'employee': 'employees mulazim mulazimeen ملازم ملازمین',
    'teacher': 'teachers ustad اساتذہ استاد ٹیچر',
    'add': 'adding added include shamil dakhil شامل داخل ایڈ',
    'update': 'updates updating edit edits editing change changes correct correction modify badal badalna tabdeel تبدیلی تبدیل اپڈیٹ',
    'record': 'records information info data detail details maloomat کوائف معلومات ریکارڈ',
    'find': 'search searchfor locate dhoond dhoondna dhoondein تلاش',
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
    text = re.sub(r'\bstaff\s+members?\b', 'employee', text)
    # Keep the name of the Guided Videos feature intact; the individual
    # words are normally filler in a request for some other video.
    text = re.sub(r'\b(?:guided\s+videos?|رہنمائی\s+کی\s+ویڈیوز?)\b',
                  ' guidedvideolibrary ', text)
    return tuple(VOCABULARY.get(word, word) for word in WORD.findall(text) if word not in STOP)


INDEX = tuple((video, terms(video.title), terms(ALIASES.get(video.id, '')), terms(video.playlist.name))
              for video in VIDEOS)
INDEX_WORDS = {word for _, title, aliases, group in INDEX for words in (title, aliases, group) for word in words}
GENERIC = frozenset('add apply approve change check create enter find generate make manage mark open print read '
                    'record review save set show start update use verify view'.split())


def one_typo(a, b):
    """One inserted, omitted, swapped or mistyped letter, never a substring guess."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            if len(a) < len(b):
                return a[i:] == b[i+1:]
            return (a[i+1:] == b[i+1:] or
                    (a[i:i+2] == b[i:i+2][::-1] and a[i+2:] == b[i+2:]))
    return True


def employee_onboarding(tokens):
    return 'employee' in tokens and not {'student', 'salary'} & set(tokens) and any(
        verb in tokens for verb in ('add', 'create', 'register'))


def rank_videos(query, *, live=False):
    """Return strong matches and, only if there are none, closely related lessons."""
    keywords = tuple(dict.fromkeys(terms(query)))
    if not keywords or len(keywords) > 15:
        return [], []
    phrase = ' '.join(keywords)
    typo = {}
    prefix = {}
    active_word = keywords[-1] if live and not query[-1:].isspace() else None
    for word in keywords:
        if len(word) >= (3 if word == active_word else 4):
            prefix[word] = {candidate for candidate in INDEX_WORDS if candidate.startswith(word)}
        if len(word) >= 5 and word.isascii() and word.isalpha() and word not in INDEX_WORDS:
            typo[word] = {candidate for candidate in INDEX_WORDS if candidate.isascii()
                          and len(candidate) >= 5 and one_typo(word, candidate)}

    strong, loose = [], []
    for video, title, aliases, group in INDEX:
        score, hits, content_hits, topical = 0, 0, 0, 0
        for word in keywords:
            if word in title:
                weight, is_topic = 14, True
            elif word in aliases:
                weight, is_topic = 10, True
            elif word in group:
                weight, is_topic = 5, False
            else:
                near = prefix.get(word, set()) | typo.get(word, set())
                if near.intersection(title):
                    weight, is_topic = 7, True
                elif near.intersection(aliases):
                    weight, is_topic = 5, True
                elif near.intersection(group):
                    weight, is_topic = 2, False
                else:
                    continue
            hits += 1
            score += weight
            content_hits += is_topic
            if is_topic and word not in GENERIC:
                topical += 1
        if hits == len(keywords):
            if len(keywords) > 1 and any(f' {phrase} ' in f' {" ".join(words)} ' for words in (title, aliases)):
                score += 9
            strong.append(((score,), video))
        elif topical and content_hits * 2 >= len(keywords) and len(keywords) > 1:
            # A shared action ("add", "print") alone is not a related result.
            # Within equal topical coverage, prefer a general record guide to
            # a narrower lesson about one aspect like employee payroll.
            loose.append(((hits, topical, score, -len(title)), video))

    def ordered(rows):
        seen = set()
        videos = []
        for _, video in sorted(rows, key=lambda row: row[0], reverse=True):
            if video.id not in seen:
                seen.add(video.id)
                videos.append(video)
        return videos

    if strong:
        matches = ordered(strong)
        login_words = {'login', 'log', 'account', 'username', 'password', 'access', 'permission', 'لاگ', 'اکاؤنٹ'}
        if matches[0].id == '-OiEwDbFRBo' and employee_onboarding(keywords) and not login_words.intersection(keywords):
            matches = [v for v in matches if v.id != 'HlaNrRNOn20']
        return matches, []
    if employee_onboarding(keywords):
        return [], [VIDEO_BY_ID['lGEFgACINLU']]
    return [], ordered(loose)[:4]


def search_videos(query):
    return rank_videos(query)[0]


def written_fallback(query, matches):
    # Do not label the existing employee lookup lesson as an onboarding video.
    if not matches and employee_onboarding(terms(query)):
        return 'employees', 'Add an employee: written guide'
