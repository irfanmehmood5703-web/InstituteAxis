"""Owner report intent and follow-ups. Only known report keys reach data queries."""
from dataclasses import dataclass
from datetime import date, timedelta
import re
import unicodedata

from whatsapp_reports import normalized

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
        'kitne dakhle', 'naye dakhilay', 'داخلے', 'داخلہ', 'داخل ہوئے', 'داخلہ ہوا',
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
        'income expenses', 'profit and loss', 'how much did we spend',
        'total expenses', 'total income', 'kitna kharcha', 'kitni amadni',
        'kharchay', 'آمدنی اور اخراجات', 'کتنا خرچ', 'کل اخراجات', 'کل آمدنی',
    ),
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
    'income-expense': ('days',), 'salary-due': ('people',), 'salary-payments': ('people','days'),
}
MONTHLY = frozenset(('fee-due', 'salary-due'))
STATUS_WORDS = {
    'Absent': ('absent', 'absents', 'ghair hazir', 'ghairhazir', 'غیر حاضر', 'غیرحاضر',
               'ابسنٹ', 'ایبسنٹ', 'ابسینٹ'),
    'Present': ('present', 'hazir', 'حاضر', 'پریزنٹ', 'پریزینٹ', 'پرزنٹ'),
    'Late': ('late', 'تاخیر'),
}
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
    r'(?:aik|ek|yak|pehli|pehlee|1|1st)(?:\s+(?:tareekh|tarikh))?\s+'
    r'(?:se|say)\s+(?:(?:le\s*kar|lekar)\s+)?(?:aaj|ab)\s+(?:tak|tk)|'
    r'(?:یکم|ایکم|ایک|پہلی|1)(?:\s+تاریخ)?\s+سے\s+(?:لے\s+کر\s+)?(?:آج|اج|اب)\s+تک|'
    r'(?:एकम|एक|1)\s+से\s+(?:लेकर\s+)?आज\s+तक)'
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
    if has(text, YESTERDAY):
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
    return ''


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


def resolve_intent(question, today, previous=None, selected_key='', selected_month=None):
    text = words(question)
    if not text:
        return None
    detected, period = period_in(question, today)
    explicit_breakdown = breakdown_in(question)
    matched = [(len(words(phrase)), key) for key, phrases in ALIASES.items() for phrase in phrases
               if has(text, (phrase,))]
    key = max(matched)[1] if matched else selected_key if selected_key in ALIASES else ''
    status = next((status for status, options in STATUS_WORDS.items() if has(text, options)), '')
    # Ordinary words used together in Urdu/Roman Urdu are more flexible than
    # exact English titles, but are still restricted to known report intents.
    if status:
        if has(text, ('staff', 'employee', 'employees', 'teacher', 'teachers', 'استاد', 'اساتذہ',
                      'اساتذہ', 'اسٹاف', 'سٹاف', 'ملازم', 'ملازمین', 'ٹیچر', 'ٹیچرز')):
            key = 'staff-attendance'
        if has(text, ('student', 'students', 'children', 'bache', 'bachay', 'bachon',
                      'بچے', 'بچوں', 'طلبہ', 'طلبا', 'اسٹوڈنٹس')):
            key = 'student-attendance'
    if not key and has(text, ('fee', 'fees', 'فیس')):
        if has(text, ('unpaid', 'outstanding', 'dues', 'pending', 'baqi', 'baqaya', 'بقایا', 'باقی', 'نادہندگان')):
            key = 'fee-due'
        elif has(text, ('received', 'collected', 'paid', 'receipt', 'aayi', 'aai', 'ayi', 'ai',
                        'جمع', 'وصول', 'آئی', 'ائی', 'موصول', 'ملی')):
            key = 'fee-received'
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
    if not key and follow:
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
