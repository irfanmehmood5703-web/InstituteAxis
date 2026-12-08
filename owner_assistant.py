"""Open-ended, read-only Owner App planning over the real software catalogue.

The optional inference process is local (Unix socket only). It proposes a
small JSON plan, never calls data tools, generates SQL, or receives results.
The app validates the plan and uses its existing authenticated report engines.
"""
import json
import math
from collections import Counter
import re
import socket
import stat
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from flask import url_for

from owner_report_intents import ALIASES, BREAKDOWNS, STATUS_WORDS, has, period_in, resolve_intent, words
from owner_report_questions import REPORT_LINKS, SPOKEN_REPORTS, GUIDE_MARKERS, report_name, report_selection, spoken_report
from whatsapp_reports import SUMMARIES
from how_to import SEARCH_ALIASES, search_articles

NATIVE_LABELS = {
    **{key: config[1] for key,config in SUMMARIES.items() if key in ALIASES},
    'salary-payments': 'Actual salary payments by payment date (not payroll month)',
}
NATIVE_BASIS = {
    'fee-received': 'Actual nonvoid receipts by payment date, collected money and separately recorded discounts',
    'fee-due': 'Current unpaid balances of generated challans by billing month',
    'admissions-count': 'Saved student admission dates; waiting applications excluded',
    'student-attendance': 'Recorded daily student attendance marks including absences',
    'staff-attendance': 'Recorded daily employee attendance marks including absences',
    'income-expense': 'Actual ledger postings by date; income, expense and net',
    'salary-due': 'Generated salary by payroll month and remaining balance',
    'salary-payments': 'Saved salary actually paid, by payment date',
}
MAX_ACTIONS = 3
MAX_WIRE = 64_000
MAX_RESULT = 8_000
MODEL_GUIDES = 9
MODEL_REPORTS = 10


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
    result={token for token in raw if len(token)>1 and token not in STOP}
    for token in list(result):
        if expand:
            result.update(TOPICS.get(token,'').split())
        if len(token)>4 and token.endswith('s'):
            result.add(token[:-1])
    if expand:
        for phrase,tokens in TOPICS.items():
            if ' ' in phrase and has(' '.join(raw),(phrase,)):
                result.update(tokens.split())
    return result


def model_inventory(app, full, question):
    """Search all registered content, then send the relevant short list."""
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
        return [key for _,key in sorted(scored,key=lambda row:(-row[0],row[1]))[:count]]

    selected_guides=choose(definitions_guides,MODEL_GUIDES)
    selected_reports=choose(definitions_reports,MODEL_REPORTS)
    if full['previous'] and full['previous']['key'] in full['reports']:
        selected_reports.append(full['previous']['key'])
    return {
        'previous':full['previous'],
        'datasets':full['datasets'],
        'guides':{key:full['guides'][key]['title'] for key in selected_guides},
        'reports':{key:full['reports'][key]['title'] for key in selected_reports},
    }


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


def validate(raw, inventory, *, today, previous):
    """Fail closed on every unexpected field, URL, catalogue id and filter."""
    if not isinstance(raw,dict) or set(raw) != {'actions'}:
        return []
    actions = raw['actions']
    if not isinstance(actions,list) or not 1 <= len(actions) <= MAX_ACTIONS:
        return []
    out=[]
    for row in actions:
        if not isinstance(row,dict) or set(row)-{'kind','key','relative','date_from','date_to','breakdown','status'}:
            return []
        if not all(isinstance(x,str) for x in row.values()):
            return []
        kind,key = row.get('kind'), row.get('key')
        if kind == 'guide':
            if set(row) != {'kind','key'} or key not in inventory['guides']:
                return []
            out.append(Action(kind,key))
            continue
        if kind not in ('dataset','report') or key not in inventory['datasets' if kind=='dataset' else 'reports']:
            return []
        status, breakdown = row.get('status',''),row.get('breakdown','')
        if kind == 'report' and (status or breakdown):
            return []
        if kind == 'dataset':
            if breakdown and breakdown not in BREAKDOWNS[key]:
                return []
            if status and (status not in STATUS_WORDS or not key.endswith('-attendance')):
                return []
        dates = [row.get('date_from',''), row.get('date_to','')]
        rel = row.get('relative','')
        period = None
        if any(dates):
            if rel or not all(len(x)==10 and x[4]=='-' and x[7]=='-' for x in dates):
                return []
            try:
                period=tuple(date.fromisoformat(x) for x in dates)
            except ValueError:
                return []
        elif rel:
            period=_relative(rel,today,previous)
            if not period:
                return []
        elif kind == 'dataset':
            # Numeric requests always have an explicit, auditable period.
            return []
        if period and not (period[0]<=period[1]<=today and (period[1]-period[0]).days<366):
            return []
        out.append(Action(kind,key,period,breakdown,status))
    return list(dict.fromkeys(out))


def ask_local(path, request):
    """No HTTP, DNS, remote origin, database results or connection fallback."""
    if not isinstance(path,str) or not path or not Path(path).is_absolute():
        return None
    payload=(json.dumps(request,ensure_ascii=False,separators=(',',':'))+'\n').encode()
    if len(payload)>MAX_WIRE:
        return None
    try:
        if not stat.S_ISSOCK(Path(path).stat().st_mode):
            return None
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as peer:
            peer.settimeout(16)
            peer.connect(path)
            peer.sendall(payload)
            peer.shutdown(socket.SHUT_WR)
            with peer.makefile('rb') as response:
                raw=response.readline(MAX_RESULT+1)
        if len(raw)>MAX_RESULT:
            return None
        return json.loads(raw)
    except (OSError, UnicodeError, ValueError, TypeError):
        return None


def planned(app, question, *, today, previous):
    path=app.config.get('OWNER_ASSISTANT_SOCKET','')
    if not path:
        return []
    # The optional worker sees question text and static names only. Keep explicit
    # campus/class/account/section filters in the locally validated direct path,
    # rather than accept an inference that might broaden a requested scope.
    text=words(question)
    if has(text,('campus','کیمپس','class','کلاس','جماعت','section','سیکشن',
                 'account','اکاؤنٹ','only','صرف','exactly','صرف یہی')):
        return []
    full=catalogue(app,question,previous)
    inventory=model_inventory(app,full,question)
    raw=ask_local(path, {'question':question,'today':str(today),**inventory})
    actions=validate(raw,inventory,today=today,previous=previous)
    # A question with an explicit invalid date never executes a suggested total.
    asked,provided=period_in(question,today)
    if asked and provided is None and any(a.kind!='guide' for a in actions):
        return []
    if asked and provided and len(actions)==1 and actions[0].kind!='guide':
        action=actions[0]
        # Reliable local date parsing outranks a model's guess.
        return [Action(action.kind,action.key,provided,action.breakdown,action.status)] if action.period==provided or not action.period else []
    return actions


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
        r'[;؛؟?]|\b(?:and also|plus also|also tell me|aur saath)\b|(?:اور ساتھ|ساتھ ہی)',
        question,flags=re.IGNORECASE) if part.strip()]


def compound(question, *, today, selected_month):
    """Run independently understood clauses even with no local model installed."""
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
        intent=resolve_intent(part,today,None,named or key,selected_month)
        if intent and intent.period:
            result.append(Action('dataset',intent.key,intent.period,intent.breakdown,intent.status))
        elif named or (key in REPORT_LINKS and not summary):
            detected,period=period_in(part,today)
            if detected and not period:
                return []
            result.append(Action('report',named or key,period))
        else:
            return []  # Never quietly omit a requested clause.
    return list(dict.fromkeys(result)) if len(set(result))>1 else []
