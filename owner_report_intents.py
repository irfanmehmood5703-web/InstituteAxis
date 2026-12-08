"""Owner report intent and follow-ups. Only known report keys reach data queries."""
from dataclasses import dataclass
from datetime import date, timedelta
import re
import unicodedata

from whatsapp_reports import normalized

# Urdu / Hindi speech engines often transcribe the English loanword rather
# than the Urdu "داخلہ". Treat spelling variants as the same topic.
ADMISSION_TERMS = (
    'admission','admissions','admitted','enrolment','enrollment','enrolled','dakhla','dakhila',
    'dakhle','dakhilay','داخلہ','داخلے','داخل ہوئے','داخلہ ہوا','داخلوں','نو داخل',
    'ایڈمیشن','ایڈمیشنز','ایڈمشن','ایڈمشنز','ایڈ مشن','ایڈ میشن','اڈمیشن','ادمیشن',
    'ایڈمیش ن','ایڈمیشنس','ایڈمیشَن','एडमिशन','एडमीशन','एडमिशन्स','दाखिला','दाखिले',
)
ADMISSION_OTHER = (
    'admission fee','admission fees','admission inquiries','admission enquiries','admission queries',
    'admission approvals','admission approval','admission capacity','re admission','re enrolment',
    'فیس','فیسوں','فیسیں','درخواست','درخواستیں','انکوائری','انکوائریز','گنجائش','نشستیں','فارم',
    'انتظار','منظوری','ری ایڈمیشن','دوبارہ داخلہ','pending','waiting','inquiry','inquiries','enquiry',
    'forms','form','seats','fee','fees','approval','approvals','फीस','आवेदन',
)


def admission_count_topic(text):
    return has(text,ADMISSION_TERMS) and not has(text,ADMISSION_OTHER)


# Urdu speech often transcribes the English loanword, not "خرچ".
EXPENSE_TERMS = (
    'expense', 'expenses', 'expenditure', 'spending', 'spent', 'did we spend',
    'kharch', 'kharcha', 'kharchay', 'kharche', 'kharca', 'akhrajat',
    'خرچ', 'خرچہ', 'خرچے', 'اخراجات', 'خرچوں',
    'ایکسپینس', 'ایکسپینسز', 'ایکسپنس', 'ایکسپنسز', 'اکسپینس', 'اکسپنس',
    'ایکس پینس', 'ایکس پنس', 'खर्च', 'खर्चा', 'एक्सपेंस', 'एक्सपेंसेस',
)
INCOME_TERMS = ('income', 'revenue', 'earnings', 'earn', 'earned', 'profit', 'loss', 'آمدنی', 'امدنی',
                'نفع', 'منافع', 'نقصان', 'aamdani', 'amadni', 'nafa', 'munafa', 'आमदनी', 'आय')

# Subjects, actions and measures are independent of the sentence.
FEE_TERMS = ('fee','fees','feez','fais','فیس','فیسیں','فیسوں','فیز','फीस','फ़ीस')
COLLECTION_TERMS = (
    'collect','collected','collection','collections','received','receive','receipt','receipts',
    'paid','payments','settled','came in','taken in','brought in','deposited','chukayi',
    'jama','jamaa','wasool','wasul','vasool','mili','milin','aai','ai','aayi','ayi','aain',
    'ikathi','ikatthi','ikatti','ikatha','ikkathi','iggathi',
    'آئی','ائی','آئیں','آیی','ملی','ملیں','موصول','وصول','وصولی','جمع','اکٹھی','اکٹھا','اکھٹی',
    'ادا','ادائیگی','رسید','رسیدیں','کلیکشن','कलेक्शन','आई','आयी','जमा','वसूल','इकट्ठी','इकट्ठा','मिली','प्राप्त',
)
DUE_TERMS = ('unpaid','not paid','haven t paid','didn t pay','has not paid','outstanding','dues','due',
             'remaining','overdue','owes','still owe','balance','arrears','pending','defaulters',
             'baaqi','baqi','baqaya','baqayaa','بقایا','بقایا جات','بقایاجات','باقی','واجب الادا',
             'واجب الاداء','نادہندگان','بقیہ','ادا نہیں','جمع نہیں','बकाया','बाकी')
STUDENT_TERMS = ('pupil','pupils','student','students','schoolchildren','kids','children','learner','learners',
                 'bachay','bache','bachon','bachoun','talba','بچے','بچوں','بچہ','بچی','بچیاں','طلبہ','طلبا',
                 'طالب علم','طالبات','اسٹوڈنٹس','سٹوڈنٹس','سٹودنٹس','बच्चे','बच्चों','विद्यार्थी','छात्र')
STAFF_TERMS = ('staff','teacher','teachers','employee','employees','personnel','teaching staff',
               'asatza','ustad','mullazim','mulazmeen','اساتذہ','استاد','ملازم','ملازمین','عملہ','عملے',
               'سٹاف','اسٹاف','ٹیچر','ٹیچرز','اساتزہ','कर्मचारी','शिक्षक')
PAYROLL_TERMS = ('salary','salaries','payroll','wage','wages','tankhwa','tankhwah','tankha','maash',
                 'تنخواہ','تنخواہیں','تنخواہوں','پے رول','سیلری','اجرت','वेतन','सैलरी')
PAYROLL_PAID = ('paid','paid out','payment','payments','disburse','disbursed','disbursement','credited','transferred',
                 'issued','ada','adaigi','di','de di','di gayi','تنخواہ دی','دی گئی','دیں','ادا','ادائیگی',
                 'ادائیگیاں','ادا شدہ','جاری','भुगतान','दी गई')
ROSTER_TERMS = ('student strength','school strength','total students','how many students enrolled',
                'currently enrolled','enrolled in total','کل طلبہ','کل بچے','مجموعی تعداد','تمام طلبہ')
FEE_OTHER = ('fee refund','fees refunded','refunded fees','refund of fees','fee concessions','fee discounts only',
             'فیس کی واپسی','فیس واپس','فیس میں رعایت','فیس کے چالان بنے','fee forecast','اگلے مہینے کی فیس')
QUANTITY_TERMS = ('how much','total','kitni','kitna','کتنی','کتنا','کل رقم','कितनी')

# Shared keys use the existing report catalogue. Explicit interpretations here
# handle real conversational phrasing before the catalogue's title matching.
ALIASES = {
    'fee-received': (
        'kitni fee', 'kitni fees', 'fee kitni', 'fees kitni', 'fee jama', 'fees jama',
        'fee ai', 'fee aai', 'fee ayi', 'fee aayi', 'fees ayi', 'fees aayi',
        'fees came in', 'fee came in', 'fee was collected', 'fees were collected',
        'fees did we collect', 'fee did we collect', 'fee received', 'fees received',
        'fee collected', 'fees collected', 'fee receipts', 'fee collection',
        'which students paid', 'who paid', 'فیس آئی', 'فیس ائی', 'کتنی فیس',
        'فیس کتنی', 'فیس جمع', 'فیس وصول', 'وصول شدہ فیس', 'فیس ملی',
    ),
    'fee-due': (
        'fees unpaid', 'unpaid fees', 'remaining fees', 'fee outstanding',
        'outstanding fees', 'fee dues', 'fee defaulters', 'who owes fees',
        'fee baqaya', 'baqaya fees', 'baqaya fee', 'kitni fee baqi',
        'فیس بقایا', 'بقایا فیس', 'فیس باقی', 'فیس نادہندگان',
        'بچوں کی بقایا فیس', 'فیس کے بقایا جات',
    ),
    'admissions-count': (
        'new admissions', 'new admission', 'admission count', 'admissions',
        'kitne admission', 'kitne admissions', 'nay dakhle', 'naye dakhle',
        'kitne dakhle', 'naye dakhilay', *ADMISSION_TERMS,
    ),
    'staff-attendance': (
        'staff attendance', 'employee attendance', 'teacher attendance',
        'teachers absent', 'staff absent', 'staff hazri', 'teachers hazir',
        'staff ghair hazir', 'ملازمین کی حاضری', 'عملے کی حاضری',
        'اسٹاف کی حاضری', 'سٹاف کی حاضری', 'اساتذہ کی حاضری',
        'اساتذہ غیر حاضر', 'ملازمین غیر حاضر', 'ٹیچر غیر حاضر',
    ),
    'student-attendance': (
        'student attendance', 'students attendance', 'student hazri',
        'bachon ki hazri', 'bachoun ki hazri', 'kids absent', 'students absent',
        'bachay hazir', 'bachay ghair hazir', 'طلبہ کی حاضری',
        'بچوں کی حاضری', 'بچے غیر حاضر', 'بچے حاضر',
        'بچے پریزنٹ', 'بچے ابسنٹ', 'بچے ایبسنٹ',
    ),
    'income-expense': (
        'income and expenses', 'income and expense', 'income expense',
        'income expenses', 'profit and loss', 'total income', 'kitni amadni',
        'آمدنی اور اخراجات', 'کل آمدنی',
    ),
    'expense-total': EXPENSE_TERMS,
    'salary-payments': (
        'salaries paid', 'salary paid', 'salary was paid', 'salaries were paid', 'salary payments', 'payroll payments',
        'paid out in salaries', 'salary kitni ada', 'tanakhwa di', 'تنخواہ ادا',
        'ادا کی گئی تنخواہ', 'تنخواہوں کی ادائیگی',
    ),
    'salary-due': (
        'salary summary', 'payroll summary', 'salaries due', 'salary due',
        'how much salary', 'payroll status',
        'kitni salary', 'kitni tankhwa', 'kitni tankhwah', 'tankhwa kitni',
        'تنخواہوں کا خلاصہ', 'تنخواہ کا خلاصہ', 'کتنی تنخواہ', 'تنخواہ کتنی',
        'تنخواہ باقی', 'پے رول خلاصہ',
    ),
}
BREAKDOWNS = {
    'fee-received': ('students', 'accounts', 'days'),
    'fee-due': ('students',), 'admissions-count': ('students',),
    'student-attendance': ('people',), 'staff-attendance': ('people',),
    'income-expense': ('days',), 'expense-total': ('days',), 'salary-due': ('people',), 'salary-payments': ('people','days'),
}
MONTHLY = frozenset(('fee-due', 'salary-due'))
STATUS_WORDS = {
    'Absent': ('absent', 'absents', 'ghair hazir', 'ghairhazir', 'غیر حاضر', 'غیرحاضر',
               'ابسنٹ', 'ایبسنٹ', 'ابسینٹ'),
    'Present': ('present', 'hazir', 'حاضر', 'پریزنٹ', 'پریزینٹ', 'پرزنٹ'),
    'Late': ('late', 'tardy', 'dair se', 'der se', 'تاخیر', 'دیر سے'),
}
ATTENDANCE_TERMS = ('attendance','attended','missing','absences','on duty','haazri','hazri','حاضری',
                    'غیر حاضری','غیر حاضرین','غیر حاضریاں','present marks','उपस्थिति','हाज़िरी')
ATTENDANCE_MEASURES = ATTENDANCE_TERMS+tuple(word for group in STATUS_WORDS.values() for word in group)
DIGITS = dict(zip(map(ord, '۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩'), '01234567890123456789'))
MONTH_NAMES = {
    'january': 1, 'جنوری': 1, 'february': 2, 'فروری': 2, 'march': 3,
    'مارچ': 3, 'april': 4, 'اپریل': 4, 'may': 5, 'مئی': 5, 'june': 6,
    'جون': 6, 'july': 7, 'جولائی': 7, 'august': 8, 'اگست': 8,
    'september': 9, 'ستمبر': 9, 'october': 10, 'اکتوبر': 10,
    'november': 11, 'نومبر': 11, 'december': 12, 'دسمبر': 12,
    'ڈسمبر': 12,
}
MONTHLY_ALIASES = {
    'this': ('this month', 'current month', 'is mahine', 'iss maheenay', 'is mahinay',
             'اس ماہ', 'اس مہینے', 'رواں ماہ'),
    'last': ('last month', 'previous month', 'pichle mahine', 'pichlay mahinay',
             'پچھلے مہینے', 'گزشتہ ماہ', 'گزشتہ مہینے'),
}
FIRST_TO_NOW = (
    r'(?:(?:from\s+)?(?:the\s+)?(?:first|1st|1)\s+(?:of (?:this|the) month\s+)?'
    r'(?:to|until|through)\s+(?:today|now)|month to date|mtd|'
    r'(?:aik|ek|yak|yakum|yakam|yakm|pehli|pehlee|1|1st)(?:\s+(?:tareekh|tarikh|tarik))?\s+'
    r'(?:se|say|سے|से)\s+(?:(?:l[ae]y?\s*(?:kar|ker|ke)|lekar|سے|لے\s*(?:کر|کے)|ले\s*कर)\s+)?(?:aaj|aj|ab|آج|اج|आज)\s+(?:tak|tk|تک|तक)|'
    r'(?:یکم|ایکم|ایک|پہلی|एकम|एक|1)(?:\s+(?:تاریخ|tareekh|तारीख))?\s+(?:سے|से|se|say)\s+'
    r'(?:(?:لے\s*(?:کر|کے)|لیکر|لےکر|ले\s*कर|le\s*(?:kar|ker|ke))\s+)?(?:آج|اج|اب|आज|aaj|ab)'
    r'(?:\s+(?:کی تاریخ|ki tareekh|की तारीख))?\s+(?:تک|तक|tak|tk))'
)
YESTERDAY = ('yesterday', 'kal', 'گزشتہ روز', 'کل', 'कल')
TODAY = ('today', 'aaj', 'aj', 'آج', 'اج', 'आज')
NOW_RANGE = ('this year', 'year to date', 'is saal', 'اس سال', 'رواں سال')


@dataclass(frozen=True)
class Intent:
    key: str
    period: tuple | None
    breakdown: str = ''
    status: str = ''
    used_context: bool = False
    class_name: str = ''


def words(value):
    value = unicodedata.normalize('NFKC', value).translate(DIGITS)
    # Speech engines vary in how they encode optional Urdu vowel marks.
    return normalized(''.join(c for c in value if not unicodedata.combining(c)))


def has(text, phrases):
    return any(f' {words(phrase)} ' in f' {text} ' for phrase in phrases)


def speech_is_roman_urdu(question):
    tokens = set(words(question).split())
    return bool(re.search(r'[ऀ-ॿ]',question) or tokens & {'aaj', 'aj', 'aayi', 'kitni', 'kitne', 'mahine', 'mahinay',
                          'bachay', 'bachon', 'bachoun', 'batao', 'bataen', 'baqaya', 'kharcha',
                          'tankhwa', 'tankhwah', 'hazri', 'pichlay', 'mujhe', 'dakhle'})


def mentioned_label(question, markers, choices):
    """Return a validated catalogue label; never infer a partial label."""
    text = words(question)
    mentions = []
    requested = any(has(text,(marker,)) for marker in markers)
    for label in choices:
        name = words(label)
        if not name:
            continue
        for marker in markers:
            for phrase in (f'{marker} {name}', f'{name} {marker}'):
                mentions += [(m.start(),m.end(),label) for m in re.finditer(
                    r'(?<!\S)'+re.escape(words(phrase))+r'(?!\S)',text)]
    # Remove nested shorter matches only; two distinct mentions are ambiguous.
    matches = {label for start,end,label in mentions if not any(
        a<=start and end<=b and (a<start or end<b) for a,b,_ in mentions)}
    return requested, next(iter(matches)) if len(matches) == 1 else None


CLASS_MARKERS = ('class','grade','کلاس','جماعت','क्लास','कक्षा')
_CLASS_NUMBER_GROUPS = (
    '1 one first 1st i aik ek ایک ون पहली एक',
    '2 two second 2nd ii do دو ٹو टू दो',
    '3 three third 3rd iii teen tin تین تھری تری थ्री तीन',
    '4 four fourth 4th iv chaar char چار فور फ़ोर चार',
    '5 five fifth 5th v paanch panch پانچ فائیو فایو فائیف फाइव पांच',
    '6 six sixth 6th vi cheh chhe چھ چھے سکس सिक्स छह',
    '7 seven seventh 7th vii saat sat سات سیون सेवन सात',
    '8 eight eighth 8th viii aath ath آٹھ اٹھ ایٹ एट आठ',
    '9 nine ninth 9th ix nau نو نائن नाइन नौ',
    '10 ten tenth 10th x das دس ٹین ٹن टेन दस',
    '11 eleven eleventh 11th xi gyarah گیارہ الیون इलेवन ग्यारह',
    '12 twelve twelfth 12th xii barah بارہ ٹویلو ٹویلیو ट्वेल्व बारह',
)
_CLASS_NUMBER = {words(variant): number for number, variants in enumerate(_CLASS_NUMBER_GROUPS, 1)
                 for variant in variants.split()}


def mentioned_class(question, choices):
    """Match a configured class by name or an unambiguous spoken grade number."""
    text = words(question)
    requested, exact = mentioned_label(question, CLASS_MARKERS, choices)
    if not requested:
        return None
    markers = '|'.join(map(re.escape, map(words, CLASS_MARKERS)))
    # Treat the number as a class only adjacent to its marker, never as a date.
    refs = list(re.finditer(r'(?<!\S)(?:'+markers+r')(?!\S)', text))
    if len(refs) != 1:
        return None  # Do not turn a comparison into a single-class total.
    marker = refs[0]
    before, after = text[:marker.start()].split(), text[marker.end():].split()
    # An adjacent section letter is not a request for the whole grade.
    if (len(after) > 1 and _CLASS_NUMBER.get(after[0]) and re.fullmatch(r'[a-z]',after[1])
            and (not exact or re.fullmatch(r'(?:'+markers+r' )?'+re.escape(after[0]),words(exact)))):
        return None
    if not exact:
        full = {label for label in choices if has(text,(label,)) and has(words(label),CLASS_MARKERS)}
        if len(full) == 1:
            exact = full.pop()
        elif full:
            return None
    if exact:
        return exact
    spoken_number = _CLASS_NUMBER.get(after[0]) if after else None
    if spoken_number is None and before:
        spoken_number = _CLASS_NUMBER.get(before[-1])
    if spoken_number is None:
        return None
    equivalent = set()
    marker_tokens = set(map(words,CLASS_MARKERS))
    for label in choices:
        tokens = [token for token in words(label).split() if token not in marker_tokens]
        if len(tokens) == 1 and _CLASS_NUMBER.get(tokens[0]) == spoken_number:
            equivalent.add(label)
    return next(iter(equivalent)) if len(equivalent) == 1 else None


_DAY_GROUPS = [
    'one first 1st yakum yakam aik ek یکم ایکم ایک پہلی एक',
    'two second 2nd do دو دوسری दो',
    'three third 3rd teen تین تیسری तीन',
    'four fourth 4th char chaar چار چاروں चार',
    'five fifth 5th paanch panch پانچ پانچویں पांच',
    'six sixth 6th cheh chhe چھ چھے छह',
    'seven seventh 7th saat sat سات ساتویں सात',
    'eight eighth 8th aath ath آٹھ اٹھ आठ',
    'nine ninth 9th nau نو नौ',
    'ten tenth 10th das دس दस',
]
_DAYS = {label:n for n,labels in enumerate(_DAY_GROUPS,1) for label in labels.split()}
_SPOKEN_YEARS = {
    'bees':2020,'ikkees':2021,'baees':2022,'teis':2023,'chaubis':2024,
    'pachis':2025,'pachees':2025,'chhabis':2026,'chabbis':2026,'chhabbis':2026,'satais':2027,
    'بیس':2020,'اکیس':2021,'بائیس':2022,'تیئیس':2023,'چوبیس':2024,
    'پچیس':2025,'چھبیس':2026,'ستائیس':2027,
}
_DAY_TOKEN = r'(?:[0-9]{1,2}(?:st|nd|rd|th)?|'+ '|'.join(map(re.escape,_DAYS))+')'
_MONTH_TOKEN = r'(?:'+'|'.join(map(re.escape,MONTH_NAMES))+')'
_FIRST_TOKEN = r'(?:the\s+first|first|1st|1|یکم|ایکم|ایک|پہلی|yakum|yakam|yakm|aik|ek|एकम|एक)'
_CONNECT = r'(?:سے|से|se|say|until|through|to)(?:\s+(?:لے\s*(?:کر|کے)|لیکر|ले\s*कर|l[ae]y?\s*(?:kar|ker|ke)|lekar))?'
_DATE_WORD = r'(?:تاریخ|تاریک|tareekh|tarikh|tarik|date|تار یخ|तारीख)'
_TODAY_TOKEN = r'(?:today|now|آج|اج|अब|आज|aaj|aj|اب|ab)'
_TAK = r'(?:تک|तक|tak|tk)'


def _day_value(value):
    return _DAYS.get(value) or int(re.sub(r'[a-z]+$','',value))


def spoken_today_conflict(question,today):
    """Keep a spoken 'today, the 7th' distinct from the server's 8th."""
    text=words(question)
    match=re.search(r'(?<!\S)'+_TODAY_TOKEN+r'\s+('+_DAY_TOKEN+r')\s+(?:'+_DATE_WORD+'|'+_MONTH_TOKEN+r')(?!\S)',text)
    if not match:
        return False
    day=_day_value(match[1])
    return not 1<=day<=31 or day!=today.day


def _first_through(question_words,today):
    # Support complete repeated dictation (“since first December, I mean
    # first December …”) by using the last complete start plus connector.
    year_token=(r'(?:[12][0-9]{3}|(?:do\s+hazaa?r|دو\s+ہزار)\s+'
                r'(?:'+'|'.join(map(re.escape,_SPOKEN_YEARS))+r'))')
    starts=list(re.finditer(r'(?<!\S)'+_FIRST_TOKEN+r'(?:\s+'+_DATE_WORD+r')?'
        +r'(?:\s+('+_MONTH_TOKEN+r'))?(?:\s+('+year_token+r'))?'
        +r'\s+'+_CONNECT+r'\s+',question_words))
    if not starts:
        return False,None
    for match in reversed(starts):
        tail=question_words[match.end():]
        now=re.match(_TODAY_TOKEN+r'(?!\S)',tail)
        endpoint=re.match(r'('+_DAY_TOKEN+r')(?:\s+'+_DATE_WORD+r')?(?:\s+('+_MONTH_TOKEN+r'))?'
                          r'(?:\s+([12][0-9]{3}))?(?:\s+'+_TAK+r'|$)',tail)
        if not now and not endpoint:
            continue
        month=MONTH_NAMES.get(match[1],today.month)
        year_text=match[2]
        year=(int(year_text) if year_text and year_text.isdecimal()
              else _SPOKEN_YEARS[year_text.split()[-1]] if year_text
              else today.year-int(month>today.month))
        try:
            start=date(year,month,1)
            end=today if now else date(int(endpoint[3]) if endpoint[3] else year,
                                      MONTH_NAMES.get(endpoint[2],month),_day_value(endpoint[1]))
        except ValueError:
            return True,None
        return True,(start,end) if start<=end<=today and (end-start).days<366 else None
    return False,None


def period_in(question, today):
    """Return (a time was requested, validated period or None)."""
    raw = unicodedata.normalize('NFKC', question).translate(DIGITS)
    text = words(raw)
    # Accept spoken separators / phone-friendly day/month/year, never use US month/day.
    iso = re.findall(r'(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)', raw)
    dmy = re.findall(r'(?<![\d/])([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})(?![\d/])', raw)
    if iso or dmy:
        try:
            values = [date.fromisoformat(s) for s in iso] + [
                date(int(y), int(m), int(d)) for d, m, y in dmy]
        except ValueError:
            return True, None
        start, end = values[0], values[-1]
        if len(values) > 2 or (iso and dmy) or not start <= end <= today or (end-start).days >= 366:
            return True, None
        return True, (start, end)
    if spoken_today_conflict(question,today):
        return True,None
    found,spoken=_first_through(text,today)
    if found:
        return True,spoken
    if re.search(FIRST_TO_NOW, text):
        return True, (today.replace(day=1), today)
    if has(text, MONTHLY_ALIASES['last']):
        end = today.replace(day=1)-timedelta(days=1)
        return True, (end.replace(day=1), end)
    if has(text, MONTHLY_ALIASES['this']):
        return True, (today.replace(day=1), today)
    if has(text, NOW_RANGE):
        return True, (today.replace(month=1, day=1), today)
    if today.year > 1 and has(text, ('last year','previous year','pichlay saal','گزشتہ سال','پچھلے سال')):
        return True, (date(today.year-1,1,1), date(today.year-1,12,31))
    length = re.search(r'\b(?:last|past|previous|pichle|pichlay|پچھلے|گزشتہ)\s+([1-9][0-9]{0,2})\s+'
                       r'(?:days?|din|دن)\b', text)
    if length:
        count = int(length[1])
        return True, (today-timedelta(days=count-1), today) if count <= 366 else None
    monday = today-timedelta(days=today.weekday())
    if has(text, ('last week', 'previous week', 'pichlay haftay', 'گزشتہ ہفتے', 'پچھلے ہفتے')):
        return True, (monday-timedelta(days=7), monday-timedelta(days=1))
    if has(text, ('this week', 'is haftay', 'اس ہفتے', 'رواں ہفتے')):
        return True, (monday, today)
    named = [(name, m) for name,m in MONTH_NAMES.items() if (
        has(text, (name,)) and (name != 'may' or re.search(r'\b(?:in|during|since) may\b|\bmay [0-9]', text))
    )]
    if named and len(named) == 1 and not re.search(r'\b(?:from|between|since|last|next)\b', text):
        month_name, m = named[0]
        years = re.findall(r'\b[0-9]{4}\b', text)
        # A day number with a month name is not a whole-month query.
        if len(years)>1 or re.search(r'\b[0-9]{1,3}\b', text):
            return True, None
        year = int(years[0]) if years else today.year - int(m > today.month)
        if not 1 <= year < 9999:
            return True, None
        start = date(year,m,1)
        end = min(today,(start.replace(day=28)+timedelta(days=4)).replace(day=1)-timedelta(days=1))
        return True, (start,end) if start <= end else None
    if named or has(text, ('tomorrow', 'next week', 'next month', 'آئندہ', 'اگلے ہفتے', 'اگلے مہینے',
                           'last friday', 'last saturday', 'last sunday', 'last monday', 'last tuesday',
                           'last wednesday', 'last thursday')):
        return True, None
    # Urdu کُل (total) and کل (yesterday) normalize to the same word.
    # In an explicitly today's question, a known total-amount phrase is
    # not a second date. Other competing dates need one chosen period.
    day_text=text
    if has(text,TODAY):
        day_text=re.sub(r'(?<!\S)کل (?=(?:رقم|آمدنی|اخراجات|نفع|منافع|حاصل)(?!\S))','',text)
        if has(day_text,YESTERDAY):
            return True,None
    if has(day_text, YESTERDAY):
        yesterday = today-timedelta(days=1)
        return True, (yesterday,yesterday)
    if has(text, TODAY):
        return True, (today,today)
    if re.search(r'\b(?:from|between|since|last|past|previous|next)\s+(?:[0-9]|week|year|month)', text):
        return True, None
    if re.search(r'\b[0-9]{4}[-/]\d|\d/\d', raw):
        return True, None
    return False, None


def breakdown_in(question):
    text = words(question)
    if has(text, ('total only', 'just the total', 'just total', 'sirf total', 'صرف کل رقم', 'صرف ٹوٹل')):
        return 'total'
    if has(text, ('by account', 'account wise', 'accounts breakdown', 'اکاؤنٹ وار', 'اکاؤنٹ کے حساب سے')):
        return 'accounts'
    if has(text, ('day wise', 'day by day', 'daily breakdown', 'by day', 'rozana', 'روزانہ', 'تاریخ وار')):
        return 'days'
    if (has(text, ('name', 'names', 'which students', 'which children', 'who paid',
                   'student wise', 'by student', 'students who paid', 'student names',
                   'kis kis', 'kon kon', 'kaun kaun', 'kin kin', 'naam', 'kis ne',
                   'کن کن', 'کن بچوں', 'کون کون', 'کس کس', 'کس نے', 'نام', 'فہرست', 'किन किन', 'किस किस', 'बच्चों के नाम',
                   'which staff', 'which teachers', 'who was absent', 'individuals'))
            or re.search(r'\b(?:list|details|breakdown|tafseel|تفصیل)\b', text)):
        return 'people'
    if has(text,('who','which','کون سے','کن','کس نے','kis','kon','kaun')) and has(text,STUDENT_TERMS+STAFF_TERMS):
        return 'people'
    return ''


def dataset_candidates(question):
    """Interpret field concepts without guessing unknown or competing topics."""
    text = words(question)
    fee = has(text,FEE_TERMS)
    salary = has(text,PAYROLL_TERMS)
    due = has(text,DUE_TERMS)
    attendance = has(text,ATTENDANCE_MEASURES)
    candidates = set()
    if fee and not has(text,FEE_OTHER):
        if due:
            candidates.add('fee-due')
            if has(text,('collected and','received and','وصول اور','جمع اور','wasool aur','jama aur')):
                candidates.add('fee-received')
        elif has(text,COLLECTION_TERMS+QUANTITY_TERMS):
            candidates.add('fee-received')
    elif not fee and not salary and has(text,('which students paid','who paid')):
        candidates.add('fee-received')
    if not has(text,ROSTER_TERMS+ADMISSION_OTHER) and has(
        text,ADMISSION_TERMS+('new intake','new registrations','new pupils','new students joined',
                              'نئے بچے داخل','نئے طلبہ','naye bachay dakhil')
    ):
        candidates.add('admissions-count')
    if attendance:
        if has(text,STUDENT_TERMS): candidates.add('student-attendance')
        if has(text,STAFF_TERMS): candidates.add('staff-attendance')
    if salary:
        if due or has(text,('generated','summary','status','خلاصہ','بن گئی','تیار','تیار شدہ','بنا')):
            candidates.add('salary-due')
        elif has(text,PAYROLL_PAID):
            candidates.add('salary-payments')
        elif not has(text,EXPENSE_TERMS) and has(text,QUANTITY_TERMS):
            candidates.add('salary-due')
    if has(text,INCOME_TERMS+('turnover','munafaa','revenues')):
        candidates.add('income-expense')
    elif has(text,EXPENSE_TERMS) and not salary:
        candidates.add('expense-total')
    if not candidates:
        # Preserve registered short names, not full question templates.
        for key, phrases in ALIASES.items():
            if key.startswith('fee-') and (has(text,FEE_OTHER) or salary): continue
            if key == 'admissions-count' and has(text,ADMISSION_OTHER+ROSTER_TERMS): continue
            if key == 'expense-total' and salary: continue
            if has(text,phrases): candidates.add(key)
    return frozenset(candidates)


def continuation(question, has_period, breakdown):
    text = words(question)
    if breakdown or has(text, ('same period', 'same dates', 'same range', 'is arsay', 'اسی مدت', 'انہی تاریخوں')):
        return True
    if not has_period:
        return False
    return bool(re.match(r'^(?:and\b|aur\b|ab\b|what about\b|how about\b|from\b|between\b|'
                         r'today\b|yesterday\b|this (?:week|month|year)\b|last (?:week|month)\b|'
                         r'(?:aaj|aj|kal|pichle|pichlay|is mahine)\b|'
                         r'اور\b|اب\b|کل\b|آج\b|اج\b|گزشتہ\b|پچھلے\b|اس مہینے\b|'
                         r'یکم\b|ایکم\b|پہلی\b|[0-9]{1,4}\b)', text) or re.search(FIRST_TO_NOW, text))


# A date alone does not authorize repeating the previous dataset. Only a
# question made exclusively of known follow-up words can inherit that topic.
_FOLLOWUP_WORDS = frozenset(words('''
    and or now please tell show give me again same for the from between in on
    it this that these those of to through until about what how much many also
    was were is are did do using use during by day days dated date wise
    week month year weekly monthly yearly 1st first second third fourth
    last past earlier current previous next only just total amount figure
    breakdown details detail list table names name students children kids
    pupils staff employees teachers people account accounts period range
    which who paid dates school class grade since ending starting as at a an
    today yesterday tomorrow latest prior
    aur ab isi is us se say ko ki ke ka batao bataen bataein dikhao mujhe
    sirf bas aj aaj kal pichlay pichle mahinay mahine mahena saal hafta haftay
    tak tk tareekh tarikh tarik le lay kar ker lekar din total naam tafseel arsay hazaar hazar
    tafsil rozana kitne kitna kitni kis kin kon kaun wali wala hui hua hai
    skool school mein main men
    اور اب مجھے دکھائیں دکھاؤ بتاؤ بتائیں پھر دوبارہ اسی انھی انہی پچھلی
    پچھلے گزشتہ اس آج اج کل یکم ایکم ایک پہلی ہفتے ہفتہ مہینہ مہینے ماہ سال
    تاریخ مدت دن سے تک لے لیکر کر کے دو ہزار اور کی کا میں پر سمیت صرف ٹوٹل کل رقم
    تفصیل فہرست نام اکاونٹ اکاؤنٹ وار تاریخوار روزانہ والے والی والا بتا دیں
    کتنے کتنا کتنی کیا ہوئے ہوا ہوئی ہے ہیں کس کن کون بچے بچوں طلبہ طالب علم
    ملازمین اساتذہ اسکول سکول کلاس جماعت کیمپس
    और अब आज कल इस उसी से तक लेकर ले कर पिछले महीने वर्ष दिन तारीख
    बताओ बताइए दिखाओ कितने कितना कितनी सिर्फ कुल नाम सूची स्कूल में के की
    का कि है हैं था थे कौन किन बच्चे बच्चों कर्मचारी कक्षा क्लास
''').split()) | frozenset(MONTH_NAMES) | frozenset(_DAYS) | frozenset(_CLASS_NUMBER) | frozenset(_SPOKEN_YEARS)


def previous_topic_follow_up(question, has_period, breakdown):
    if not continuation(question, has_period, breakdown):
        return False
    tokens = words(question).split()
    return bool(tokens) and all(
        token in _FOLLOWUP_WORDS or (has_period and re.fullmatch(r'[0-9]{1,4}(?:st|nd|rd|th)?', token))
        for token in tokens
    )


def resolve_intent(question, today, previous=None, selected_key='', selected_month=None):
    text = words(question)
    if not text:
        return None
    detected, period = period_in(question, today)
    explicit_breakdown = breakdown_in(question)
    candidates = dataset_candidates(question)
    if len(candidates)>1:
        return None
    key = next(iter(candidates),selected_key if selected_key in ALIASES else '')
    if key.startswith('fee-') and has(text,FEE_OTHER):
        return None
    # An absence such as "غیر حاضر" contains the positive word "حاضر".
    negative = [phrase for phrase in STATUS_WORDS['Absent'] if has(text,(phrase,))]
    status_text = text
    for phrase in negative:
        status_text = re.sub(r'(?<!\S)'+re.escape(words(phrase))+r'(?!\S)',' ',status_text)
    statuses = {name for name, options in STATUS_WORDS.items() if has(words(status_text),options)}
    if negative: statuses.add('Absent')
    status = next(iter(statuses)) if len(statuses)==1 else ''
    if key=='admissions-count' and not admission_count_topic(text) and has(text,ADMISSION_OTHER):
        return None
    if not key and selected_key and selected_key != 'catalogue':
        return None
    # These identify a different report, not a generic list of the previous
    # result. The curated catalogue handles its proper access and filters.
    if not key and has(text, ('exam','exams','results','grades','sms','ledger','requisition',
                              'diary','birthday','leave','marks','نتائج','امتحان','رزلٹ','کھاتہ',
                              'چھٹی','ڈائری','سالگرہ','نمبرات')):
        return None
    follow = bool(previous and continuation(question, detected, explicit_breakdown))
    # Only a short/referring follow-up or a same-topic explicit question
    # inherits; switching domain must not silently inherit another period.
    if not key and follow and previous_topic_follow_up(question, detected, explicit_breakdown):
        key = previous.key
    if key not in ALIASES:
        return None
    carry = follow and previous.key == key
    if not detected:
        if carry:
            period = previous.period
        elif key in MONTHLY:
            start = selected_month if selected_month and selected_month <= today else today.replace(day=1)
            end = min(today, (start.replace(day=28)+timedelta(days=4)).replace(day=1)-timedelta(days=1))
            period = (start, end)
        else:
            period = (today, today)
    breakdown = explicit_breakdown or (previous.breakdown if carry else '')
    if breakdown == 'total':
        breakdown = ''
    if breakdown == 'people' and key in ('fee-received','fee-due','admissions-count'):
        breakdown = 'students'
    if breakdown not in BREAKDOWNS[key]:
        breakdown = ''
    status = (status or (previous.status if carry else '')) if key.endswith('-attendance') else ''
    return Intent(key, period, breakdown, status, carry and not detected)
