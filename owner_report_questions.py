"""Read-only answers rendered inside the authenticated Owner App."""
from datetime import timedelta
import re

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from flask import url_for

from how_to import search_articles, search_terms
from reports import ATTENDANCE_REPORTS, FEE_REPORTS
from module_catalog import TITLES
from owner_app import EXTRA_REPORTS, OWNER_REPORT_LABELS, TOOLS

from whatsapp_report_names import URDU_REPORT_TITLES
from whatsapp_reports import (
    REPORTS, SUMMARIES, WEB_REPORTS, dates, normalized, pkr, prefers_urdu,
    report_target, select_report,
)


QUICK_QUESTIONS = (
    'How much fee was collected today?',
    'From the 1st to today?',
    'Which students paid?',
    'How many admissions this month?',
    'Student attendance today',
    'Staff attendance today',
    'آج اسکول کا کتنا خرچ ہوا؟',
    'آج کوئی فیس آئی ہے؟',
    'آج کتنے بچے پریزنٹ تھے؟',
)
GUIDE_QUESTIONS = (
    'How do I import students?',
    'How do I set up a campus?',
    'فیس کیسے وصول کریں؟',
)
GUIDE_WORDS = {'how', 'do', 'i', 'can', 'please', 'tell', 'me', 'to', 'way', 'help', 'about', 'question', 'questions',
               'کیسے', 'کریں', 'کرنا', 'کرنی', 'بتائیں', 'طریقہ', 'کیا', 'ہے', 'کا', 'کی'}
GUIDE_MARKERS = (
    'how do', 'how can', 'how to', 'steps to', 'show me how', 'guide for', 'kaise', 'kayse', 'tareeqa',
    'کیسے', 'کہاں', 'طریقہ', 'طریقے', 'رہنمائی', 'کیوں', 'نظر نہیں', 'not showing', 'not working',
)

SUMMARY_KEYS = {'fee-received', 'admissions-count', 'student-attendance', 'staff-attendance'}
REPORT_LINKS = {**REPORTS, **WEB_REPORTS, 'ledger-home': 'Ledger'}
EXTRA_REPORT_PATHS = {key: TOOLS[tool][1] for key, _, _, tool, _ in EXTRA_REPORTS}
for _key in sorted(FEE_REPORTS | ATTENDANCE_REPORTS):
    REPORT_LINKS.setdefault(_key, TITLES.get(_key, _key.replace('-', ' ').title()))

REPORT_KEYWORDS = {
    'fee-reminder': 'fees reminder فیس یاد دہانی بقایاجات کا نوٹس',
    'staff-attendance-sheet': 'staff employee attendance sheet register ملازمین حاضری شیٹ رجسٹر',
    'fee-defaulters': 'fees overdue not paid فیس بقایا نادہندگان',
    'family-defaulters': 'family household unpaid fees خاندان وار بقایا',
    'ledger-trial': 'trial balance ٹرائل بیلنس',
    'finance-cash': 'cash position cash report نقد کیش',
    'performance-bands': 'exam grade bands grades distribution نتائج گریڈ',
    'salary-report': 'payroll wages salaries staff salary report تنخواہ پے رول',
    'roll-slips': 'roll number slip رول نمبر سلپ',
}
REPORT_FILLER = GUIDE_WORDS | {
    'show', 'give', 'need', 'want', 'my', 'our', 'which', 'what', 'list', 'report', 'reports', 'much', 'many', 'please', 'all',
    'today', 'yesterday', 'last', 'previous', 'this', 'current', 'week', 'month', 'for', 'the', 'in', 'on',
    'دکھائیں', 'دکھاؤ', 'دیں', 'مجھے', 'رپورٹ', 'رپورٹس', 'آج', 'اج', 'کل', 'اس', 'پچھلے', 'گزشتہ',
    'ہفتے', 'ماہ', 'مہینے', 'کی', 'کے', 'میں', 'سے', 'تک', 'چاہیے',
}
# Conversational labels for the existing first-party report library. Changes to
# authorization and data access stay in each underlying report endpoint.
SPOKEN_REPORTS = {
    'class-results': ('exam results', 'results by class', 'class marks', 'imtehan ka result', 'امتحانی نتائج', 'رزلٹ کلاس وار'),
    'upcoming-exams': ('upcoming exams', 'next exam', 'next paper', 'agla paper', 'اگلا امتحان', 'اگلا پرچہ'),
    'date-sheets': ('date sheet', 'exam timetable', 'exam schedule', 'exam ki date sheet', 'امتحان کا شیڈول', 'ڈیٹ شیٹ'),
    'roll-slips': ('roll number slips', 'roll no slip', 'roll number cards', 'رول نمبر سلپ'),
    'teacher-performance': ('teacher performance', 'teachers results', 'استاد کی کارکردگی', 'اساتذہ کی کارکردگی'),
    'salary-register': ('salary register', 'salary sheet', 'payroll register', 'تنخواہ رجسٹر', 'سیلری شیٹ'),
    'lecture-report': ('lecture report', 'lecture payments', 'lecture register', 'لیکچر رپورٹ', 'لیکچر ادائیگی'),
    'finance-general-ledger': ('general ledger', 'account ledger', 'لیجر', 'جنرل لیجر'),
    'ledger-trial': ('trial balance', 'ٹرائل بیلنس'),
    'ledger-balance': ('balance sheet', 'بیلنس شیٹ'),
    'finance-fee-audit': ('fee audit', 'fee reconciliation', 'فیس آڈٹ', 'فیس کا آڈٹ'),
    'finance-voided-challans': ('cancelled challans', 'voided challans', 'منسوخ چالان'),
    'finance-voided': ('reversed receipts', 'voided receipts', 'man sookh receipt', 'منسوخ رسیدیں'),
    'fee-sheet': ('student fee sheet', 'fee sheet', 'student fee grid', 'طلبہ کی فیس شیٹ'),
    'family-defaulters': ('family defaulters', 'families with unpaid fees', 'family dues', 'خاندان وار بقایا'),
    'student-overview': ('student 360', 'student profile report', 'طالب علم کا مکمل ریکارڈ'),
    'parent-meetings': ('parent teacher meetings', 'parent meetings', 'ptm', 'والدین کی ملاقاتیں'),
    'parent-adoption': ('parent app activity', 'parent sign ins', 'parent portal activity', 'والدین ایپ کی سرگرمی'),
    'employee-approvals': ('employee approvals', 'staff approvals', 'ملازمین کی منظوری'),
    'staff-leave': ('staff on leave', 'which teachers are on leave', 'staff leave', 'اساتذہ کی چھٹی', 'چھٹی پر ملازمین'),
    'student-strength': ('school strength', 'student strength', 'total students', 'how many students enrolled', 'کل طلبہ', 'کل بچے'),
    'admission-capacity': ('available seats', 'admission capacity', 'how many seats are left', 'خالی نشستیں', 'داخلے کی گنجائش'),
    'admission-queries': ('admission enquiries', 'admission inquiries', 'admission queries', 'داخلے کی پوچھ گچھ'),
    'sms-report': ('school sms report', 'school sms activity', 'اسکول ایس ایم ایس رپورٹ'),
    'staff-sms': ('staff sms report', 'employee sms', 'اسٹاف ایس ایم ایس'),
    'req-reports': ('requisition reports', 'purchase requests report', 'خریداری کی درخواستیں'),
    'complaints': ('complaints and suggestions', 'school feedback', 'شکایات اور تجاویز', 'اسکول کی شکایات'),
    'class-diaries': ('class diaries', 'class diary report', 'جماعت کی ڈائری'),
    'message-history': ('sent messages', 'message history', 'بھیجے گئے پیغامات'),
}


def spoken_report(question):
    text = f' {normalized(question)} '
    if any(f' {marker} ' in text for marker in GUIDE_MARKERS):
        return ''
    known = [(len(normalized(phrase)), key) for key, phrases in SPOKEN_REPORTS.items()
             if key in REPORT_LINKS for phrase in phrases if f' {normalized(phrase)} ' in text]
    if not known:
        return ''
    longest = max(l for l,_ in known)
    keys = {key for l,key in known if l == longest}
    return next(iter(keys)) if len(keys) == 1 else ''


REPORT_PERIOD_WORDS = {
    'today', 'yesterday', 'tomorrow', 'week', 'month', 'year', 'last', 'previous', 'next',
    'آج', 'اج', 'کل', 'گزشتہ', 'پچھلے', 'اگلے', 'ماہ', 'مہینے', 'ہفتے', 'ہفتہ', 'سال',
}

ATTENDANCE_URDU = {
    'Present': 'حاضر',
    'Late': 'تاخیر سے حاضر',
    'Absent': 'غیر حاضر',
    'Leave': 'چھٹی',
    'Short Leave': 'مختصر چھٹی',
    'Off Day': 'تعطیل',
    'Death Leave': 'وفات کی چھٹی',
    'Paper Leave': 'امتحان کی چھٹی',
    'Sandwich Leave': 'درمیانی چھٹی',
}


def question_period(question, today):
    words = f' {normalized(question)} '
    if not re.search(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', question):
        monday = today - timedelta(days=today.weekday())
        if any(term in words for term in (' last week ', ' previous week ', ' گزشتہ ہفتے ', ' پچھلے ہفتے ')):
            return monday - timedelta(days=7), monday - timedelta(days=1)
        if any(term in words for term in (' this week ', ' اس ہفتے ', ' رواں ہفتے ')):
            return monday, today
        if re.search(
            r'\b(?:last|past|previous|next)\s+(?!month\b)\w+|'
            r'\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|'
            r'january|february|march|april|june|july|august|september|october|november|december)\b|'
            r'\b(?:in|during|since) may\b|'
            r'\b(?:اگلے|پچھلے|گزشتہ)\s+(?!روز\b|ماہ\b|مہینے\b)\w+',
            words,
        ):
            return None
    return dates(question, today)


def localized(urdu, english, translation):
    return translation if urdu else english


def report_selection(question, today):
    text = f' {normalized(question)} '
    if any(f' {marker} ' in text for marker in GUIDE_MARKERS):
        return '', False, None

    chosen = select_report(question)
    # The shared WhatsApp selector treats any word "report" as a request for
    # the whole menu. In Owner, let such a question search every actual report.
    if chosen and chosen[0]=='catalogue' and text.strip() not in (
        'report','reports','all reports','show all reports','browse reports','available reports',
        'رپورٹ','رپورٹس','تمام رپورٹیں','تمام رپورٹس','ساری رپورٹس','رپورٹس دکھائیں','دستیاب رپورٹس',
    ):
        chosen = None
    if not chosen or chosen[0] == 'catalogue':
        words = set(text.split())
        fee = words & {'فیس', 'fees', 'fee'}
        receipt = words & {'آئی', 'ائی', 'آیی', 'آی', 'آتا', 'وصول', 'ملی',
                           'جمع', 'موصول', 'آئیں', 'آئی', 'aayi', 'ayi', 'aai',
                           'received', 'collected', 'paid', 'payments', 'receipts'}
        dues = words & {'بقایاجات', 'بقایا', 'نادہندگان', 'due', 'dues', 'outstanding', 'unpaid'}
        attendance = words & {
            'حاضری', 'حاضر', 'غیرحاضر', 'hazri', 'hazir', 'ghairhazir',
            'absent', 'present', 'attendance', 'پریزنٹ', 'پریزینٹ', 'پرزنٹ',
            'ابسنٹ', 'ایبسنٹ', 'ابسینٹ',
        }
        timed_count = words & {'آج', 'اج', 'کل', 'کتنے', 'کتنی', 'today', 'yesterday', 'this', 'many'}
        if fee and receipt and not dues:
            chosen = 'fee-received', True
        elif attendance and words & {'طلبہ', 'طلبا', 'بچے', 'بچوں', 'بچہ', 'بچی', 'بچیاں', 'bache', 'bachay',
                                    'سٹودنٹس', 'سٹوڈنٹس', 'اسٹوڈنٹس', 'student', 'students', 'children'}:
            chosen = 'student-attendance', True
        elif attendance and words & {'ملازمین', 'سٹاف', 'اسٹاف', 'اساتذہ', 'staff', 'teachers', 'employees'}:
            chosen = 'staff-attendance', True
        elif timed_count and words & {'داخلہ', 'داخلے', 'admission', 'admissions'}:
            chosen = 'admissions-count', True
    if not chosen:
        return '', False, None
    key, summary = chosen
    period = question_period(question, today) if summary and key in SUMMARY_KEYS else None
    return key, summary, period


def ambiguous_report_names(question):
    text = f' {normalized(question)} '
    if any(f' {marker} ' in text for marker in GUIDE_MARKERS):
        return []
    matching = [(normalized(title), key) for key, title in REPORT_LINKS.items()
                if len(normalized(title)) > 3 and f' {normalized(title)} ' in text]
    if not matching:
        return []
    longest = max(len(title) for title, _ in matching)
    keys = [key for title, key in matching if len(title) == longest]
    return keys if len(keys) > 1 else []


def report_matches(question):
    query = ' '.join(word for word in search_terms(question)
                     if word not in REPORT_FILLER and not word.isdecimal())
    if not query or any(f' {marker} ' in f' {normalized(question)} ' for marker in GUIDE_MARKERS):
        return []
    catalogue = [
        dict(slug=key,
             title=' '.join(dict.fromkeys((label, OWNER_REPORT_LABELS.get(key, label),
                                           URDU_REPORT_TITLES.get(key, '')))),
             summary=REPORT_KEYWORDS.get(key, ''), location=key.replace('-', ' '), steps=[], fields=[], note='')
        for key, label in REPORT_LINKS.items()
    ]
    return [item['slug'] for item in search_articles(catalogue, query)[:5]]


def requested_report_period(question, today):
    if re.search(r'\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b', question) or (
        set(search_terms(question)) & REPORT_PERIOD_WORDS
    ):
        return question_period(question, today)
    return None


def report_name(key, urdu):
    title = {
        'sms-report': 'School SMS Report',
        'staff-sms': 'Staff SMS Report',
        'finance-daily-profit': 'Day Wise P & L (Ledger)',
    }.get(key, OWNER_REPORT_LABELS.get(key, REPORT_LINKS[key]))
    return URDU_REPORT_TITLES.get(key, title) if urdu else title


def detailed_report_url(app, key, period, campus, month=None):
    if key in FEE_REPORTS | ATTENDANCE_REPORTS:
        endpoint = 'reports.fees' if key in FEE_REPORTS else 'reports.attendance'
        path = url_for(endpoint, view=key)
    elif key in EXTRA_REPORT_PATHS:
        path = EXTRA_REPORT_PATHS[key]
    elif key == 'ledger-home':
        path = app.extensions['workspace_menu_url'](key)
    else:
        path = report_target(app, key, None)
    if not path:
        return None

    parts = urlsplit(path)
    params = dict(parse_qsl(parts.query, keep_blank_values=True))
    params['campus'] = campus
    if month and parts.path.startswith('/owner-app/'):
        params['month'] = month
    if period:
        start, end = period
        if parts.path.startswith('/owner-app/'):
            params['month'] = end.strftime('%Y-%m')
        elif parts.path in ('/workspace/hrm-reports/salary-report', '/workspace/hrm-reports/lecture-report'):
            params.update({'from': start.strftime('%Y-%m'), 'to': end.strftime('%Y-%m')})
        else:
            params.update({'from': start.isoformat(), 'to': end.isoformat()})
    return urlunsplit(parts._replace(query=urlencode(params)))


def guide_answer(app, question, urdu):
    articles = app.extensions['how_to_catalogue']()
    keywords = ' '.join(word for word in search_terms(question) if word not in GUIDE_WORDS)
    guides = search_articles(articles, keywords) if keywords else []
    if not guides:
        return dict(urdu=urdu, message=localized(
            urdu,
            'Try a suggested question, name a report, or tell us which task you need help with.',
            'نیچے سے سوال منتخب کریں، رپورٹ کا نام بتائیں یا وہ کام لکھیں جس کی رہنمائی چاہیے۔',
        ))

    guide, *others = guides[:3]
    return dict(
        urdu=urdu,
        title=localized(urdu, 'Help Center guidance', 'ہیلپ سینٹر کی رہنمائی'),
        guide=guide,
        url=url_for('how_to.article', slug=guide['slug']),
        related=[(item['title'], url_for('how_to.article', slug=item['slug'])) for item in others],
    )


def preview_url(url):
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    return urlunsplit(parts._replace(query=urlencode([*query, ('report_preview', '1')])))


def answer_report(app, key, summary, period, urdu, campus, widget_summary=None, month=None):
    target = SUMMARIES[key][2] if summary else key
    if not summary or key not in SUMMARY_KEYS:
        title = URDU_REPORT_TITLES.get(target, SUMMARIES[key][0]) if summary and urdu else (
            SUMMARIES[key][1] if summary else report_name(target, urdu))
        url = detailed_report_url(app, target, period, campus, month)
        if widget_summary:
            return dict(urdu=urdu, title=title, url=url, widget=widget_summary)
        return dict(urdu=urdu, title=title, url=url, preview_url=preview_url(url) if url else None)

    urdu_title, english_title, _ = SUMMARIES[key]
    result = dict(urdu=urdu, title=localized(urdu, english_title, urdu_title))
    if not period:
        return dict(result, message=localized(
            urdu,
            'Try today, yesterday, this week, this month, or a date such as 2026-12-01. Use two dates for a range.',
            'آج، کل، اس ہفتے، اس مہینے یا 2026-12-01 جیسی تاریخ لکھیں۔ مدت کے لیے دو تاریخیں لکھیں۔',
        ))

    start, end = period
    result.update(
        period=str(start) if start == end else f'{start} {"تا" if urdu else "to"} {end}',
        campus=campus or localized(urdu, 'All campuses', 'تمام کیمپس'),
    )
    helpers = app.extensions['automatic_report_helpers']
    if key == 'admissions-count':
        result['rows'] = [(localized(urdu, 'Total admissions', 'کل داخلے'),
                           helpers['admission_count'](start, end, campus))]
        result['message'] = localized(
            urdu, 'Waiting applicants are excluded.', 'انتظار کی فہرست والے امیدوار شامل نہیں ہیں.',
        )
        return result
    if key == 'fee-received':
        amount, discount, count = helpers['fee_totals'](start, end, campus)
        result['rows'] = [
            (localized(urdu, 'Received', 'وصول شدہ رقم'), pkr(amount, urdu)),
            (localized(urdu, 'Discounts', 'رعایت'), pkr(discount, urdu)),
            (localized(urdu, 'Receipts', 'رسیدیں'), count),
        ]
        if not count:
            result['message'] = localized(
                urdu, 'No fee receipts were recorded in this period.',
                'اس مدت میں فیس کی کوئی رسید درج نہیں ہوئی۔',
            )
    else:
        kind = 'student' if key == 'student-attendance' else 'staff'
        counts = helpers['attendance_counts'](kind, start, end, campus)
        if counts:
            displayed_counts = {status: counts.get(status, 0) for status in ('Present', 'Absent', 'Late')}
            displayed_counts.update(counts)
            result['rows'] = [(localized(urdu, status, ATTENDANCE_URDU.get(status, status)), count)
                              for status, count in displayed_counts.items()]
        result['message'] = localized(
            urdu,
            'Counts reflect saved attendance entries.' if counts else 'No attendance entries were saved for this period.',
            'گنتی درج شدہ حاضری پر مبنی ہے۔' if counts else 'اس مدت کے لیے حاضری درج نہیں ہوئی۔',
        )
    result['url'] = url_for(
        'reports.fees' if key == 'fee-received' else 'reports.attendance',
        view=target, **{'from': start.isoformat(), 'to': end.isoformat(), 'campus': campus},
    )
    return result
