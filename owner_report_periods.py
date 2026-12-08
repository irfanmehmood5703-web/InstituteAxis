"""Date policies for allowlisted report sources, not for utterance strings."""
import calendar
from datetime import date, timedelta
import re
import unicodedata

from owner_report_intents import DIGITS, TODAY, YESTERDAY, has, period_in, words

PERIOD_CAPABILITIES = {'upcoming-exams': 'schedule'}
TOMORROW = ('tomorrow', 'aane wala kal', 'آنے والا کل', 'آنے والے کل', 'اگلے دن')
NEXT_WEEK = ('next week', 'aglay haftay', 'agle hafte', 'اگلے ہفتے', 'آئندہ ہفتے')
THIS_WEEK = ('this week', 'is haftay', 'اس ہفتے', 'رواں ہفتے')
NEXT_MONTH = ('next month', 'aglay mahinay', 'aglay mahine', 'اگلے مہینے', 'آئندہ ماہ')
FUTURE = ('upcoming', 'next', 'agla', 'aglay', 'agley', 'hoga', 'hogi', 'scheduled',
          'coming', 'اگلا', 'اگلے', 'آئندہ', 'ہوگا', 'ہو گا', 'ہو گی', 'ہوں گے', 'ہونے والا')
PAST = ('was', 'were', 'held', 'tha', 'thi', 'thay', 'hua', 'تھا', 'تھی', 'تھے', 'ہوا', 'ہوئی')
AMBIGUOUS_KAL = ('kal', 'کل')
SCHEDULE_PRESENT = ('is', 'are', 'hai', 'hain', 'ہے', 'ہیں')
NAMED_WEEKDAY = ('monday','tuesday','wednesday','thursday','friday','saturday','sunday',
                 'سوموار','منگل','بدھ','جمعرات','جمعہ','ہفتہ','اتوار')


def valid_report_period(source, bounds, today):
    start,end=bounds
    if not start <= end or (end-start).days >= 366:
        return False
    if PERIOD_CAPABILITIES.get(source)=='schedule':
        return abs((start-today).days)<=366 and abs((end-today).days)<=366
    return end<=today


def source_period(source, question, today):
    if PERIOD_CAPABILITIES.get(source)!='schedule':
        return period_in(question,today)
    raw=unicodedata.normalize('NFKC',question).translate(DIGITS)
    text=words(raw)
    iso=re.findall(r'(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)',raw)
    dmy=re.findall(r'(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4})(?![\d/])',raw)
    if iso or dmy:
        try:
            dates=[date.fromisoformat(x) for x in iso]+[date(int(y),int(m),int(d)) for d,m,y in dmy]
        except ValueError:
            return True,None
        if len(dates)>2 or (iso and dmy) or has(text,TODAY+TOMORROW+NEXT_WEEK+THIS_WEEK+NEXT_MONTH):
            return True,None
        bounds=(dates[0],dates[-1])
        return True,bounds if valid_report_period(source,bounds,today) else None

    if has(text,NAMED_WEEKDAY):
        # Don't silently widen “next week on Friday” to the full week.
        return True,None
    day_after=has(text,TOMORROW)
    day_before=has(text,tuple(word for word in YESTERDAY if word not in AMBIGUOUS_KAL))
    if has(text,AMBIGUOUS_KAL) and not (day_after or day_before):
        past=has(text,PAST)
        # In a schedule question the present (“کل کون سا پیپر ہے؟”) asks
        # about tomorrow; explicit past tense (“تھا”) still means yesterday.
        future=has(text,FUTURE) or (not past and has(text,SCHEDULE_PRESENT))
        if past==future:
            return True,None
        day_before,day_after=past,future
    current_day=has(text,TODAY)
    this_week=has(text,THIS_WEEK)
    next_week=has(text,NEXT_WEEK)
    next_month=has(text,NEXT_MONTH)
    selected=(current_day,day_after,day_before,this_week,next_week,next_month)
    if sum(selected)>1:
        return True,None
    if current_day or day_after or day_before:
        day=today+timedelta(days=int(day_after)-int(day_before))
        return True,(day,day)
    if next_week or this_week:
        start=today-timedelta(days=today.weekday())+timedelta(days=7*int(next_week))
        return True,(start,start+timedelta(days=6))
    if next_month:
        start=(today.replace(day=28)+timedelta(days=4)).replace(day=1)
        return True,(start,start.replace(day=calendar.monthrange(start.year,start.month)[1]))
    supplied,bounds=period_in(question,today)
    return supplied,bounds if bounds and valid_report_period(source,bounds,today) else None
