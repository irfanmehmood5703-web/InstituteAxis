"""Read-only answers rendered inside the authenticated Owner App."""
from datetime import timedelta
import re

from flask import url_for

from whatsapp_report_names import URDU_REPORT_TITLES
from whatsapp_reports import (
    REPORTS, SUMMARIES, WEB_REPORTS, dates, normalized, pkr, prefers_urdu,
    report_target, select_report,
)


QUICK_QUESTIONS = (
    'How much fee was collected today?',
    'How many admissions this month?',
    'Student attendance today',
    'Staff attendance today',
)
SUMMARY_KEYS = {'fee-received', 'admissions-count', 'student-attendance', 'staff-attendance'}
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
    chosen = select_report(question)
    if not chosen or chosen[0] == 'catalogue':
        return '', False, None
    key, summary = chosen
    period = question_period(question, today) if summary and key in SUMMARY_KEYS else None
    return key, summary, period


def answer_report(app, key, summary, period, urdu, campus):
    if not key:
        return dict(urdu=urdu, message=localized(
            urdu,
            'Try a suggested question or enter the name of a report.',
            'نیچے دی گئی مثالوں میں سے ایک منتخب کریں یا رپورٹ کا نام لکھیں۔',
        ))

    target = SUMMARIES[key][2] if summary else key
    if not summary or key not in SUMMARY_KEYS:
        english_title = SUMMARIES[key][1] if summary else WEB_REPORTS.get(key, REPORTS.get(key, key))
        title = URDU_REPORT_TITLES.get(target, english_title) if urdu else english_title
        url = report_target(app, target, None)
        if target in REPORTS and target not in WEB_REPORTS:
            url = url_for('owner_app.report', key=target, campus=campus)
        return dict(urdu=urdu, title=title, url=url, message=localized(
            urdu,
            'Open the report to review its available date and campus filters.',
            'تاریخ اور کیمپس کے دستیاب فلٹر دیکھنے کے لیے رپورٹ کھولیں۔',
        ))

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
    else:
        kind = 'student' if key == 'student-attendance' else 'staff'
        counts = helpers['attendance_counts'](kind, start, end, campus)
        result['rows'] = [(ATTENDANCE_URDU.get(status, status) if urdu else status, count)
                          for status, count in counts.items()]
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
