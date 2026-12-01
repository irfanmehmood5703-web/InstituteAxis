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
    'fee-received': ('وصول شدہ فیس', 'daily-fees'),
    'admissions-count': ('نئے داخلے', 'new-admissions'),
    'student-attendance': ('طلبہ کی حاضری', 'attendance-summary'),
    'staff-attendance': ('ملازمین کی حاضری', 'staff-attendance-report'),
    'income-expense': ('آمدنی اور اخراجات', 'finance-daily-profit'),
    'salary-due': ('تنخواہوں کا خلاصہ', 'salary-report'),
    'fee-due': ('فیس اور بقایا جات', 'monthly-defaulters'),
    'fee-forecast': ('اگلے مہینے کی فیس کا اندازہ', 'monthly-defaulters'),
}
ALIASES = {
    'fee-received': ('fee collection','fees received','fee received','fee collected','fees collected','fee receipts','fees came in','fee came in','fees today','fee today',
                     'کتنی فیس','فیس کتنی','فیس آئی','فیس وصول','fees aayi','fees ayi','fee ai','fee aayi','fee kitni','कितनी फीस','फीस कितनी'),
    'admissions-count': ('new admissions','admissions today','admission today','today admissions','کتنے داخلے','نئے داخلے','داخلے ہوئے',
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
    for key, title in {**REPORTS, **WEB_REPORTS}.items():
        phrase = normalized(title)
        if len(phrase) > 3 and ' '+phrase+' ' in terms:
            candidates.append((len(phrase), 0, key, False))
    if candidates:
        _, _, key, summary = max(candidates)
        if summary and any(' '+w+' ' in terms for w in DETAIL_WORDS):
            return SUMMARIES[key][1], False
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
            path+=('\\&' if '?' in path else '?')+urlencode({'from':period[0],'to':period[1]})
        return path
    if key in REPORTS:
        return url_for('owner_app.report',key=key,**({'month':period[1].strftime('%Y-%m')} if period else {}))
    return None


def answer(app, school_id, question, chosen, day):
    key, summary = chosen
    period = dates(question, day)
    if not summary:
        if key=='catalogue':
            return 'رپورٹ کا نام لکھ کر بھیجیں، مثلاً آج کتنی فیس آئی یا ملازمین کی حاضری۔ دستیاب رپورٹیں یہاں دیکھیں۔\n'+report_link(key)
        title=WEB_REPORTS.get(key,REPORTS.get(key,key))
        return title+'\nتفصیلی رپورٹ اپنے اکاؤنٹ میں دیکھیں۔\n'+report_link(key,period)
    title, target = SUMMARIES[key]
    if not period:
        return 'مطلوبہ مدت منتخب کرنے کے لیے رپورٹ کھولیں۔\n'+report_link(target)
    start,end = period
    if key in ('salary-due','fee-forecast') and start.strftime('%Y-%m')!=end.strftime('%Y-%m'):
        return title+'\nمطلوبہ مہینہ رپورٹ میں منتخب کریں۔\n'+report_link(target)
    engine = app.extensions['identity_helpers']['engine'](school_id)
    if engine is None:
        raise RuntimeError('Institute report engine is unavailable.')
    # Isolate the control transaction from the tenant ORM identity map.
    with app.app_context(), app.test_request_context('/internal/whatsapp-report'):
        g.institute_engine = engine
        if key=='admissions-count':
            count=app.extensions['automatic_report_helpers']['admission_count'](start,end)
            result='کل داخلے: '+str(count)
        elif key=='fee-received':
            amount,discount,count=app.extensions['automatic_report_helpers']['fee_totals'](start,end)
            result=f'وصولی: {pkr(amount)}\nرعایت: {pkr(discount)}\nرسیدیں: {count}'
        else:
            result=app.extensions['automatic_report_helpers']['summary'](key,start,end)
    label=end.strftime('%Y-%m') if key=='salary-due' else str(start) if start==end else f'{start} تا {end}'
    return f'{title} — {label}\nتمام کیمپس\n{result}\n\nتفصیلی رپورٹ: {report_link(target,period)}'


def pkr(paisa):
    rupees, remainder = divmod(abs(paisa),100)
    return f'{"-" if paisa<0 else ""}{rupees:,}.{remainder:02d} روپے'
