"""Read-only report requests from a verified institute WhatsApp link."""
import re
import unicodedata
from datetime import date, timedelta
from urllib.parse import urlencode

from flask import g, url_for

from module_catalog import TITLES
from owner_app import EXTRA_REPORTS
from school_clock import school_today
from widget_catalog import WIDGETS
from whatsapp_report_names import URDU_REPORT_TITLES


REPORTS = {key: title for key, _, title, *_ in (*WIDGETS, *EXTRA_REPORTS)}
WEB_REPORTS = {
    key: TITLES[key] for key in (
        'fee-report', 'daily-fees', 'class-fees', 'fee-sheet', 'student-fees', 'defaulters',
        'family-defaulters', 'monthly-defaulters', 'payment-history', 'combined-attendance',
        'daily-attendance', 'individual-attendance', 'attendance-summary', 'absentees',
        'attendance-sheet', 'staff-attendance-report', 'salary-report', 'lecture-report',
        'awards', 'teacher-performance', 'date-sheets', 'roll-slips', 'finance-journal-inquiry',
        'finance-general-ledger', 'finance-daily-profit', 'finance-cash', 'finance-snapshots',
        'req-reports', 'finance-fee-audit', 'finance-voided', 'finance-voided-challans',
        'sms-report', 'family-sms', 'staff-sms', 'notifications',
    )
}
WEB_REPORTS.update({
    'ledger-trial': 'Trial Balance',
    'ledger-profit': 'Profit and Loss Statement',
    'ledger-balance': 'Balance Sheet',
    'ledger-inquiry': 'GL Inquiry',
})
SUMMARIES = {
    'fee-received': ('وصول شدہ فیس', 'Fee collection', 'daily-fees'),
    'admissions-count': ('نئے داخلے', 'New admissions', 'new-admissions'),
    'student-attendance': ('طلبہ کی حاضری', 'Student attendance', 'attendance-summary'),
    'staff-attendance': ('ملازمین کی حاضری', 'Staff attendance', 'staff-attendance-report'),
    'income-expense': ('آمدنی اور اخراجات', 'Income and expenses', 'finance-daily-profit'),
    'salary-due': ('تنخواہوں کا خلاصہ', 'Payroll summary', 'salary-report'),
    'fee-due': ('فیس اور بقایا جات', 'Fee dues', 'monthly-defaulters'),
    'fee-forecast': ('اگلے مہینے کی فیس کا اندازہ', 'Next month’s fee forecast', 'monthly-defaulters'),
}
ALIASES = {
    'fee-received': ('fee collection','fees received','fee received','fee collected','fees collected','fee receipts','fee was collected','fees were collected','fee did we collect','fees did we collect','fees came in','fee came in','fees today','fee today',
                     'کتنی فیس','فیس کتنی','فیس آئی','فیس وصول','فیس کی وصولی','وصول شدہ فیس','fees aayi','fees ayi','fee ai','fee aayi','fee kitni','kitni fee','kitni fees','कितनी फीस','फीस कितनी'),
    'admissions-count': ('new admissions','admissions today','admission today','today admissions','how many admissions','admission count','کتنے داخلے','داخلے کتنے','نئے داخلے','داخلے ہوئے',
                         'داخلہ ہوا','kitne admissions','koi admission','कितने एडमिशन','कोई एडमिशन'),
    'student-attendance': ('student attendance','طلبہ کی حاضری','بچوں کی حاضری','student hazri','छात्र उपस्थिति'),
    'staff-attendance': ('staff attendance','employee attendance','ملازمین کی حاضری','سٹاف کی حاضری','staff hazri'),
    'income-expense': ('income and expenses','income expense','income expenses','profit and loss','آمدنی اور اخراجات'),
    'salary-due': ('salary summary','payroll summary','تنخواہوں کا خلاصہ','تنخواہ کا خلاصہ'),
    'fee-due': ('fee outstanding','outstanding fees','fee dues','فیس بقایا','بقایا فیس'),
    'fee-forecast': ('fee forecast','اگلے مہینے کی فیس'),
}
DETAIL_WORDS = ('campus','class','section','account','names','individual','کیمپس','کلاس','سیکشن','فرد','نام')
ORIGIN = 'https://schoolflow-phase1.onrender.com'


def normalized(value):
    return ' '.join(''.join(c if unicodedata.category(c)[0] in 'LNM' else ' '
                            for c in unicodedata.normalize('NFKC', value).casefold()).split())


def select_report(question):
    text = normalized(question)
    terms = ' ' + text + ' '
    if any(' '+phrase+' ' in terms for phrase in ('how to', 'kaise', 'kayse', 'کیسے', 'कैसे', 'not showing', 'not working', 'نظر نہیں', 'error')):
        return None
    if text in ('report','reports','رپورٹ','رپورٹس','تمام رپورٹیں','تمام رپورٹس','रिपोर्ट','all reports'):
        return 'catalogue', False
    candidates = []
    for key, words in ALIASES.items():
        for label in words:
            phrase = normalized(label)
            if ' '+phrase+' ' in terms:
                candidates.append((len(phrase), 1, key, True))
    for catalogue in (REPORTS, WEB_REPORTS, URDU_REPORT_TITLES):
        for key, title in catalogue.items():
            phrase = normalized(title)
            if len(phrase) > 3 and ' '+phrase+' ' in terms:
                candidates.append((len(phrase), 0, key, False))
    if candidates:
        _, _, key, summary = max(candidates)
        if summary and any(' '+w+' ' in terms for w in DETAIL_WORDS):
            return SUMMARIES[key][2], False
        return key, summary
    if any(' '+w+' ' in terms for w in ('report','reports','رپورٹ','رپورٹس','रिपोर्ट')):
        return 'catalogue', False
    return None


def dates(question, today=None):
    today = today or school_today()
    text = ' '+normalized(question)+' '
    explicit = re.findall(r'\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b',question)
    if explicit:
        try:
            values = [date.fromisoformat(value) for value in explicit]
        except ValueError:
            return None
        start,end = values[0],values[-1]
        return (start,end) if len(values)<=2 and start<=end<=today and (end-start).days<366 else None
    if any(' '+term+' ' in text for term in ('last month','previous month','پچھلے مہینے','گزشتہ ماہ','pichle mahine')):
        end = today.replace(day=1)-timedelta(days=1)
        return end.replace(day=1),end
    if any(' '+term+' ' in text for term in ('this month','current month','اس مہینے','اس ماہ','is mahine')):
        return today.replace(day=1),today
    if any(' '+term+' ' in text for term in ('yesterday','گزشتہ روز','کل','kal','कल')):
        day = today-timedelta(days=1)
        return day,day
    if re.search(r'\d', text) or any(' '+term+' ' in text for term in ('week','year','tomorrow','اگلے ہفتے','ہفتہ')):
        return None
    return today,today


def report_link(key, period=None):
    filters = {'date_from':str(period[0]),'date_to':str(period[1])} if period else {}
    return ORIGIN+url_for('owner_app.whatsapp_report',key=key,**filters)


def report_target(app, key, period):
    if key=='catalogue':
        return url_for('owner_app.reports')
    if key in WEB_REPORTS:
        path=app.extensions['workspace_menu_url'](key)
        if period:
            path+=('&' if '?' in path else '?')+urlencode({'from':period[0],'to':period[1]})
        return path
    if key in REPORTS:
        return url_for('owner_app.report',key=key,**({'month':period[1].strftime('%Y-%m')} if period else {}))
    return None


def answer(app, school_id, question, chosen, day):
    key, summary = chosen
    period = dates(question, day)
    urdu = prefers_urdu(question)
    if not summary:
        if key=='catalogue':
            hint = ('رپورٹ کا نام لکھ کر بھیجیں، مثلاً آج کتنی فیس آئی یا ملازمین کی حاضری۔ دستیاب رپورٹیں یہاں دیکھیں۔'
                    if urdu else 'Send a report name or ask a question, such as how much fee was collected today. Browse reports here.')
            return hint+'\n'+report_link(key)
        english_title = WEB_REPORTS.get(key, REPORTS.get(key, key))
        title = URDU_REPORT_TITLES.get(key, english_title) if urdu else english_title
        hint = 'تفصیلی رپورٹ اپنے اکاؤنٹ میں دیکھیں۔' if urdu else 'Sign in to view the detailed report.'
        return title+'\n'+hint+'\n'+report_link(key,period)
    urdu_title, english_title, target = SUMMARIES[key]
    title = urdu_title if urdu else english_title
    if not period:
        hint = 'مطلوبہ مدت منتخب کرنے کے لیے رپورٹ کھولیں۔' if urdu else 'Open the report to select a date range.'
        return hint+'\n'+report_link(target)
    start,end = period
    if key in ('salary-due','fee-forecast') and start.strftime('%Y-%m')!=end.strftime('%Y-%m'):
        hint = 'مطلوبہ مہینہ رپورٹ میں منتخب کریں۔' if urdu else 'Select the report month after signing in.'
        return title+'\n'+hint+'\n'+report_link(target)
    engine = app.extensions['identity_helpers']['engine'](school_id)
    if engine is None:
        raise RuntimeError('Institute report engine is unavailable.')
    # Isolate the control transaction from the tenant ORM identity map.
    with app.app_context(), app.test_request_context('/internal/whatsapp-report'):
        g.institute_engine = engine
        helpers = app.extensions['automatic_report_helpers']
        if key=='admissions-count':
            count = helpers['admission_count'](start,end)
            result = ('کل داخلے: ' if urdu else 'Total admissions: ')+str(count)
        elif key=='fee-received':
            amount,discount,count = helpers['fee_totals'](start,end)
            if urdu:
                result = f'وصولی: {pkr(amount,urdu)}\nرعایت: {pkr(discount,urdu)}\nرسیدیں: {count}'
            else:
                result = f'Received: {pkr(amount,urdu)}\nDiscounts: {pkr(discount,urdu)}\nReceipts: {count}'
        else:
            result = helpers['summary'](key,start,end)
    label = end.strftime('%Y-%m') if key=='salary-due' else str(start) if start==end else f'{start} {"تا" if urdu else "to"} {end}'
    campuses, detail = ('تمام کیمپس', 'تفصیلی رپورٹ') if urdu else ('All campuses', 'Detailed report')
    return f'{title} — {label}\n{campuses}\n{result}\n\n{detail}: {report_link(target,period)}'


def prefers_urdu(question):
    return bool(re.search(r'[\u0600-\u06ff\u0750-\u077f\u0900-\u097f]', question))


def pkr(paisa, urdu):
    # PostgreSQL sums BIGINT as NUMERIC (Decimal via psycopg2), while
    # SQLite returns an int. Normalize whole paisa without rounding.
    whole_paisa = int(paisa)
    if whole_paisa != paisa:
        raise ValueError('Expected a whole number of paisa.')
    rupees, remainder = divmod(abs(whole_paisa),100)
    amount = f'{"-" if whole_paisa<0 else ""}{rupees:,}.{remainder:02d}'
    return amount+' روپے' if urdu else 'PKR '+amount
