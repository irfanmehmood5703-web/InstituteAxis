"""Dependency-free question routing for the authenticated Owner App.

Searches the current school software registries and executes only registered,
read-only reports. No external AI, keys, service expiry or runtime network.
"""
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import timedelta

from flask import url_for

from owner_report_intents import ALIASES, BREAKDOWNS, STATUS_WORDS, ADMISSION_TERMS, EXPENSE_TERMS, INCOME_TERMS, admission_count_topic, has, period_in, resolve_intent, words
from owner_report_questions import REPORT_LINKS, SPOKEN_REPORTS, GUIDE_MARKERS, report_name, report_selection, spoken_report
from whatsapp_reports import SUMMARIES
from how_to import SEARCH_ALIASES, search_articles

NATIVE_LABELS = {
    **{key: config[1] for key,config in SUMMARIES.items() if key in ALIASES},
    'expense-total': 'School expenses',
    'salary-payments': 'Actual salary payments by payment date (not payroll month)',
}
NATIVE_BASIS = {
    'fee-received': 'Actual nonvoid receipts by payment date, collected money and separately recorded discounts',
    'fee-due': 'Current unpaid balances of generated challans by billing month',
    'admissions-count': 'Saved student admission dates; waiting applications excluded',
    'student-attendance': 'Recorded daily student attendance marks including absences',
    'staff-attendance': 'Recorded daily employee attendance marks including absences',
    'income-expense': 'Actual ledger postings by date; income, expense and net',
    'expense-total': 'Actual posted expense lines by journal date, net of expense reversals',
    'salary-due': 'Generated salary by payroll month and remaining balance',
    'salary-payments': 'Saved salary actually paid, by payment date',
}
MAX_ACTIONS = 3
MATCHED_GUIDES = 9
MATCHED_REPORTS = 10


@dataclass(frozen=True)
class Action:
    kind: str
    key: str
    period: tuple | None = None
    breakdown: str = ''
    status: str = ''


def catalogue(app, question='', previous=None):
    """The inventory grows with the real report/guide registry, not examples."""
    all_guides = app.extensions['how_to_catalogue']()
    # All published guide titles/categories, plus the most relevant short summaries.
    # No school data, guide contents or previously answered values are exposed.
    ranked = search_articles(all_guides, question)
    focused = {x['slug'] for x in ranked[:10]}
    guides = {x['slug']: {
        'title': x['title'], 'category': x['category'],
        **({'summary': x['summary'][:140]} if x['slug'] in focused else {}),
    } for x in all_guides}
    reports = {key: {'title': report_name(key,False),
                     'urdu_title': report_name(key,True),
                     **({'phrases': list(SPOKEN_REPORTS[key])[:5]} if key in SPOKEN_REPORTS else {})}
               for key in REPORT_LINKS}
    datasets = {key: {'title':NATIVE_LABELS.get(key,key),'basis':basis,
                      'breakdowns':list(BREAKDOWNS[key])} for key,basis in NATIVE_BASIS.items()}
    context = None
    if previous and previous.key in reports.keys() | datasets.keys():
        context={'key':previous.key,'breakdown':previous.breakdown,'status':previous.status,
                 'dates':[str(x) for x in previous.period] if previous.period else []}
    return {'reports':reports,'guides':guides,'datasets':datasets,'previous':context}


# Expand concepts before ranking the entire live catalogue. These are topic
# synonyms, not canned question/answer pairs.
TOPICS = {
    'bring':'import transfer migration', 'migrate':'import transfer migration',
    'moving':'import transfer migration', 'move over':'import transfer migration',
    'old':'previous legacy migration', 'previous':'old past prior',
    'enrolment':'enrollment admissions student import',
    'enrollment':'admission registrations student', 'intake':'admission enrollment student',
    'settled':'fee receipt payment collection', 'counter':'fee payment cash receipts',
    'money':'fee income currency payment cash', 'received':'receipt paid payment collection',
    'books':'ledger accounting finance', 'books check':'trial ledger balance accounting',
    'profit':'income expense net ledger', 'results':'exam examination grades report',
    'marks':'exam grades award results', 'price':'fees challans amount',
    'roll':'exam roll slips', 'recurring':'automatic scheduled recurring',
    'dakhla':'admissions enrollment student', 'dakhilay':'admission admissions students',
    'paison':'fees receipts money payment', 'paisa':'fees receipts money payment',
    'aamdani':'income finance collections', 'nafa':'income profit finance ledger',
    'hazri':'attendance', 'ghairhazir':'absence absent attendance',
    'purane':'migration old records', 'muntaqil':'transfer migrate import',
    'داخلہ':'admission enrollment students', 'داخلے':'admission enrollment students',
    'پرانے':'legacy import migration', 'منتقلی':'migration transfer import',
    'حساب':'ledger accounting finance', 'نفع':'profit net income finance ledger',
    'خرچ':'expenses spending finance ledger', 'خرچہ':'expenses spending finance ledger',
    'ایکسپینس':'expenses spending finance ledger', 'ایکسپنس':'expenses spending finance ledger',
    'اخراجات':'expenses finance ledger', 'آمدنی':'income finance receipts',
    'رسید':'receipt collection paid cash', 'وصول':'received collection fees',
    'فیس':'fee receipt payment challans', 'رقم':'amount cash pay',
    'حاضری':'attendance', 'غیرحاضر':'absent attendance',
    'نمبروں':'marks grades exam', 'نتیجے':'results grades exam',
    'تنخواہ':'salary payroll', 'قسط':'installment payment',
}


def _terms(text, *, expand=True):
    from assistant_service import STOP
    raw=words(text).split()
    filler=STOP|{
        'school','today','yesterday','month','week','year','now','tell','get','show','report','reports','reporting','please','pull','display','open','view','find',
        'school','skool','batao','batayen','bataen','mujhe','tak','lekar','yani','yakum',
        'از','آج','اج','اب','کل','ماہ','مہینے','ہفتے','سال','یکم','ایکم','تک','سے','لے','کر','کے','کی','کا',
        'یہ','وہ','مجھے','یعنی','آپ','اپ','بتائیں','بتاؤ','بتاو','کوئی','کیا','ہے','ہیں','ہوا','ہوئی',
        'ہوئے','میں','سکول','اسکول','رپورٹ','رپورٹس','رپورٹیں','کچھ','وہی','दिखाओ','आज','कल','तक','से','स्कूल',
    }
    result={token for token in raw if len(token)>1 and token not in filler}
    for token in list(result):
        if expand:
            result.update(TOPICS.get(token,'').split())
        if len(token)>4 and token.endswith('s'):
            result.add(token[:-1])
    if expand:
        for phrase,tokens in TOPICS.items():
            if ' ' in phrase and has(' '.join(raw),(phrase,)):
                result.update(tokens.split())
    return result - filler


def ranked_sources(app, full, question):
    """Rank the entire working library by the question’s rare concepts."""
    q=_terms(question)
    actual=_terms(question,expand=False)
    reviews={g['slug']:g for g in app.extensions['how_to_catalogue']()}
    definitions_guides=[]
    definitions_reports=[]
    for key,val in full['guides'].items():
        item=reviews[key]
        alias=SEARCH_ALIASES.get(key,'')
        titles=_terms(' '.join((val['title'],key,alias)),expand=False)
        notes=_terms(item['summary']+' '+' '.join(item['steps'][:3]),expand=False)
        definitions_guides.append((key,titles,notes))
    for key,val in full['reports'].items():
        titles=_terms(' '.join((val['title'],val['urdu_title'],key,*val.get('phrases',[]))),expand=False)
        definitions_reports.append((key,titles,set()))

    def choose(entries, count):
        freq=Counter(term for _,title,body in entries for term in title|body)
        def weight(term):
            return 1+math.log((1+len(entries))/(1+freq[term]))
        scored=[]
        # Rare concepts (e.g. migration or trial balance) rank ahead of
        # ubiquitous words (reports, fees, students) in a multi-part question.
        for key,title,body in entries:
            score=sum(7*weight(t) for t in q & title)+sum(1.5*weight(t) for t in (q & body)-title)
            score+=sum(2*weight(t) for t in actual & title)
            if score:
                scored.append((score,key))
        return sorted(scored,key=lambda row:(-row[0],row[1]))[:count]

    return choose(definitions_reports,MATCHED_REPORTS),choose(definitions_guides,MATCHED_GUIDES)


# Domain vocabulary describes each dataset, not any stored question. A new
# wording works when it expresses a known concept, and a newly registered
# report/guide is indexed by the same generic mechanism.
DATA_TERMS = {
    'fee-received':(
        ('fee','fees','فیس','paisa','rupaye','روپے','counter'),
        ('paid','payment','collected','collection','received','receipt','settled','آئی','جمع','وصول','aayi','aai','diye'),
    ),
    'fee-due':(
        ('fee','fees','fais','فیس','challan','چالان'),
        ('unpaid','outstanding','balance','overdue','dues','owes','بقایا','باقی','baqaya','baqi'),
    ),
    'admissions-count':(ADMISSION_TERMS+('intake','registration'),()),
    'student-attendance':(
        ('pupil','pupils','student','students','kids','children','bachay','bache','بچے','بچوں','طلبہ'),
        ('attendance','absent','present','late','missing','حاضری','غیرحاضر','غیر حاضر','hazri','ghairhazir'),
    ),
    'staff-attendance':(
        ('staff','teacher','teachers','employee','employees','اساتذہ','ملازمین','عملہ','سٹاف','اسٹاف'),
        ('attendance','absent','present','late','missing','حاضری','غیرحاضر','غیر حاضر','hazri','ghairhazir'),
    ),
    'income-expense':(
        (*INCOME_TERMS,'turnover'),
        (),
    ),
    'expense-total': (EXPENSE_TERMS, ()),
    'salary-due':(
        ('salary','salaries','payroll','تنخواہ','تنخواہیں','پے رول','tankhwa','tankhwah'),
        ('due','owed','outstanding','balance','generated','pending','باقی','بقایا','تیار'),
    ),
    'salary-payments':(
        ('salary','salaries','payroll','تنخواہ','تنخواہیں','پے رول','tankhwa','tankhwah'),
        ('paid','disbursed','credited','transferred','ادا','ادائیگی','ادائیگیاں'),
    ),
}


def semantic_dataset(question):
    """Return a clear dataset only, not a guessed answer for ambiguity."""
    text=words(question)
    if has(text, GUIDE_MARKERS+('how should','where can','where do','where is','show me how',
                                'instructions','steps','طریقہ','کس طرح','کہاں','kahan','kaise')):
        return ''
    keys=[]
    for key,(subjects,actions) in DATA_TERMS.items():
        if key=='expense-total' and has(text,INCOME_TERMS):
            continue
        if key=='admissions-count' and has(text,ADMISSION_TERMS) and not admission_count_topic(text):
            continue
        if has(text,subjects) and (not actions or has(text,actions)):
            keys.append(key)
    if len(keys)==1:
        return keys[0]
    return ''


def precise_choice(scores, text):
    if not scores:
        return ''
    score,key=scores[0]
    if has(text,(key,)):
        return key
    # Differences too small for trustworthy routing should lead to a choice.
    return key if score>=19 and (len(scores)==1 or score>=1.24*scores[1][0]) else ''


def library_actions(app, question, *, today):
    """A reliable match anywhere in the live report/guide catalogues."""
    text=words(question)
    period_named, period = period_in(question,today)
    reports,guides=ranked_sources(app,catalogue(app,question),question)
    guide=has(text,GUIDE_MARKERS+('how should','where can','where do','where is',
                                 'where can i find','instructions','طریقہ','کس طرح','kahan'))
    if guide:
        key=precise_choice(guides,text)
        return [Action('guide',key)] if key else []
    if period_named and period is None:
        return []
    # Domain-only requests must show choices, not an unrelated report whose
    # title happens to contain a generic word like "reports".
    subjects=_terms(question,expand=False)
    broad={'fee','fees','فیس','finance','financial','ledger','finances','فنانس',
           'admission','admissions','داخلہ','داخلے','attendance','حاضری','exam',
           'exams','امتحان','payroll','salary','salaries','تنخواہ','staff','students',
           'student','استاد','اساتذہ','طلبہ','بچے'}
    if not subjects or subjects <= broad:
        return []
    key=precise_choice(reports,text)
    return [Action('report',key,period)] if key else []
def _relative(value, today, previous):
    if value == 'previous':
        return previous.period if previous else None
    if value == 'today':
        return today,today
    if value == 'yesterday':
        day=today-timedelta(days=1)
        return day,day
    if value == 'month_to_date':
        return today.replace(day=1),today
    if value == 'previous_month':
        last=today.replace(day=1)-timedelta(days=1)
        return last.replace(day=1),last
    if value == 'week_to_date':
        return today-timedelta(days=today.weekday()),today
    if value == 'previous_week':
        monday=today-timedelta(days=today.weekday())
        return monday-timedelta(days=7),monday-timedelta(days=1)
    if value == 'year_to_date':
        return today.replace(day=1,month=1),today
    return None


def guide_card(app, slug, urdu, related=()):
    entries={item['slug']:item for item in app.extensions['how_to_catalogue']()}
    guide=entries.get(slug)
    if not guide:
        return None
    return dict(urdu=urdu,title='ہیلپ سینٹر کی رہنمائی' if urdu else 'Help Center guidance',
                guide=guide,url=url_for('how_to.article',slug=slug),
                related=[(entries[k]['title'],url_for('how_to.article',slug=k))
                         for k in related if k in entries and k!=slug])


def built_in_guides(app, question, urdu):
    """Retrieve from all maintained modules with conservative, source-backed matches."""
    from assistant_service import words as guide_words
    text=words(question)
    direct_guide=has(text, GUIDE_MARKERS+('how should','where can','where is','i need to',
                                      'kahan','kidhar','کس جگہ','کس طرح','کس طرح سے','طریقہ'))
    if not direct_guide:
        return None
    q=guide_words(text)-{'where','should','how','need','can','me','us','tell','is','وہ','یہ','میں','سے'}
    if not q:
        return None
    articles=app.extensions['how_to_catalogue']()
    enacted={a['slug'] for a in articles}
    alias_hits=[(len(words(phrase)),slug) for slug,phrases in SEARCH_ALIASES.items()
                if slug in enacted for phrase in phrases.split(',') if has(text,(phrase.strip(),))]
    if alias_hits:
        return guide_card(app,max(alias_hits)[1],urdu)
    # Existing curated Urdu synonyms with non-adjacent question filler.
    if has(text,('فیس',)) and has(text,('وصول',)) and 'payments' in enacted:
        return guide_card(app,'payments',urdu)
    candidates=[]
    for entry in articles:
        title=guide_words(f"{entry['title']} {entry['slug']}")
        terms=guide_words(f"{entry['summary']} {' '.join(entry['steps'])}")
        primary=len(q & title); secondary=len(q & terms)
        if primary or secondary>=2:
            coverage=len(q & (title|terms))
            candidates.append((primary*8+secondary*2+coverage,primary,entry))
    if not candidates:
        return None
    candidates.sort(key=lambda x:(x[0],x[1]),reverse=True)
    best,primary,first=candidates[0]
    if best<6 or (not primary and (len(candidates)>1 and candidates[1][0]>=best-1)):
        return None
    return guide_card(app,first['slug'],urdu,[entry['slug'] for _,_,entry in candidates[1:4]])


def clauses(question):
    return [part.strip() for part in re.split(
        r'[;؛؟?]|\b(?:and also|plus also|also tell me|aur saath)\b|(?:اور ساتھ|ساتھ ہی)|'
        r'\b(?:and|also)\s+(?=(?:how much|how many|which|where(?: do| can)|what are)\b)|'
        r'اور\s+(?=کتن[یاے]|کون سے|کہاں|کیسے)',
        question,flags=re.IGNORECASE) if part.strip()]


def time_comparison(question, *, today):
    """Compare two known periods of the same dataset without generative AI."""
    text=words(question)
    if not has(text,('vs','versus','compare','compared to','comparison','موازنہ','کے مقابلے','muqabla')):
        return []
    data=semantic_dataset(question) or report_selection(question,today)[0]
    if data not in BREAKDOWNS:
        return []
    time_aliases={
        'today':('today','آج','aaj'),
        'yesterday':('yesterday','کل','kal'),
        'month_to_date':('this month','current month','اس ماہ','اس مہینے','is mahine'),
        'previous_month':('last month','previous month','پچھلے مہینے','گزشتہ ماہ','pichle mahine'),
        'week_to_date':('this week','اس ہفتے','is haftay'),
        'previous_week':('last week','گزشتہ ہفتے','پچھلے ہفتے','pichle haftay'),
    }
    times=[key for key,aliases in time_aliases.items() if has(text,aliases)]
    if len(times)!=2:
        return []
    return [Action('dataset',data,_relative(relative,today,None)) for relative in times]


def compound(app,question, *, today, selected_month):
    """Run each reliably understood part, but never silently skip one."""
    if has(words(question),('campus','کیمپس','class','جماعت','کلاس','section','سیکشن',
                           'cash','نقد','account','اکاؤنٹ','bank','only','صرف')):
        return []
    parts=clauses(question)
    if not 2<=len(parts)<=MAX_ACTIONS:
        return []
    result=[]
    for part in parts:
        key,summary,_=report_selection(part,today)
        named=spoken_report(part)
        if key=='catalogue':
            return []
        if has(words(part),GUIDE_MARKERS+('where do','where can','instructions','کس طرح','کہاں')):
            part_plan=library_actions(app,part,today=today)
            if len(part_plan)==1:
                result.extend(part_plan)
                continue
            return []
        intent=resolve_intent(part,today,None,semantic_dataset(part) or named or key,selected_month)
        if intent and intent.period:
            result.append(Action('dataset',intent.key,intent.period,intent.breakdown,intent.status))
        elif named or (key in REPORT_LINKS and not summary):
            detected,period=period_in(part,today)
            if detected and not period:
                return []
            result.append(Action('report',named or key,period))
        else:
            part_plan=library_actions(app,part,today=today)
            if len(part_plan)!=1:
                return []
            result.extend(part_plan)
    return list(dict.fromkeys(result)) if len(set(result))>1 else []
