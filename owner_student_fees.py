"""Fail-closed resolution for person-specific Owner App fee questions.

This is deliberately not a fuzzy person search.  An utterance can name one
student by the full saved spelling or by an explicitly labelled identifier.
Reports only query the selected student in the already-authorized workspace.
"""
from dataclasses import dataclass
import re
import unicodedata

from sqlalchemy import func
from record_schema import FORMER_STUDENT_STATUSES

from owner_report_intents import (
    CLASS_MARKERS, COLLECTION_TERMS, DIGITS, DUE_TERMS, EXPENSE_TERMS, FEE_TERMS, MONTH_NAMES,
    PAYROLL_TERMS, QUANTITY_TERMS, STAFF_TERMS, has, mentioned_class, mentioned_label, period_in, words,
)
from owner_report_questions import GUIDE_MARKERS, localized
from whatsapp_reports import pkr


def _text(value):
    value = unicodedata.normalize('NFKC', value or '').translate(DIGITS).casefold()
    # Normalize optional Arabic vowel marks, but keep consonants, scripts and
    # Devanagari vowel signs distinct. Never transliterate or merge name variants.
    value = re.sub(r'[\u064b-\u0652\u0670\u0640\u200c\u200d]', '', value)
    value = value.replace('’', "'").replace('‘', "'").replace('–', '-')
    return ' '.join(value.split())


def name_key(value):
    return ' '.join(''.join(
        c if unicodedata.category(c)[0] in 'LMN' else ' ' for c in _text(value)
    ).split())


FEE = re.compile(r'(?<!\w)(?:'+'|'.join(sorted(map(re.escape, FEE_TERMS),key=len,reverse=True))+r')(?!\w)')
PAYMENT_HISTORY = re.compile(r'(?<!\w)(?:payment history|history of payments|payments? ka record|'
                             r'ادائیگیوں کی تاریخ|ادائیگیوں کا ریکارڈ)(?!\w)')
PERSON_REFERENCE = re.compile(
    r"^(?:(?:and|also|aur|ab|اور|اب)\s+)?"
    r"(?:his|her|their|us ki|us ka|us ke|is ki|is ka|is ke|اس کی|اس کا|اس کے|ان کی|ان کا|ان کے)"
    r"(?=\s|$)"
)
REFERENCE_PAYMENT = re.compile(r'(?<!\w)(?:payments?|receipts?|adaigi|adaayegi|ادائیگی|ادائیگیاں|رسید|رسیدیں)(?!\w)')
ID = re.compile(
    r'(?<!\w)(?P<kind>admission\s*(?:number|no\.?|#)|student\s+id|sid|داخلہ\s+نمبر|'
    r'اسٹوڈنٹ\s+آئی\s+ڈی|سٹوڈنٹ\s+آئی\s+ڈی|एडमिशन\s+नंबर|दाखिला\s+नंबर)'
    r'\s*[:#]?\s*(?P<value>[\w][\w/\-]{0,29})?(?![\w/\-])'
)
SESSION = re.compile(r'(?<!\w)(?:academic session|session|تعلیمی سیشن|سیشن|सेशन)\s*[:#]?\s*'
                     r'(?P<value>\d{4}(?:-\d{2,4})?)?(?![\w\-])')
PRIORITY_TAIL = re.compile(
    r'\s+(?:(?:in|for|at)\s+)?(?:class|grade|campus|academic session|session|section|'
    r'کلاس|جماعت|کیمپس|سیشن|سیکشن|क्लास|कक्षा|कैंपस|सेशन)'
    r'(?=\s|$)|\s+(?:from|since|between|on|during)\s+(?=\d)|'
    r'\s+(?:today|yesterday|this month|last month|this week|last week|this year|'
    r'aaj|aj|kal|آج|اج|کل|اس ماہ|اس مہینے|پچھلے مہینے|گزشتہ ماہ|یکم سے|आज|कल)(?=\s|$)'
)
PREFIX = re.compile(
    r'^(?:(?:please|can you|could you|would you|show(?: me)?|tell(?: me)?|give(?: me)?|'
    r'get(?: me)?|fetch|pull|display|details(?: of)?|records?(?: of)?|how much(?: did)?|'
    r'what(?: is| are)?(?: the)?|i (?:want|need)|for|of|the|student(?: named| called)?|'
    r'pupil(?: named| called)?|mujhe|mujhay|zara(?=\s+(?:batao|batayen|bataen|dikhao|batado|mujhe|mujhay)\b)|please|مجھے|ذر[اہ]|جناب|بتائیں|بتاؤ|'
    r'دکھائیں|دکھاؤ|طالب علم|اسٹوڈنٹ|سٹوڈنٹ|मुझे|ज़रा|जरा|विद्यार्थी|स्टूडेंट|'
    r'today|yesterday|aaj|aj|آج|اج|کل)\s+)+'
)
SUFFIX = re.compile(
    r'(?:\s+(?:کی|کا|کے|की|का|के|ki|ka|kay|ke|ko|نے|ne|ने|'
    r'جو ہے نا|وہ|वो|जो है ना|jo hai na|woh|details?|record|please|'
    r'دکھائیں|دکھاؤ|بتائیں|بتاؤ|دیں|دو|مجھے|बताओ|दो|मुझे|batao|batado|bataen|'
    r'bataiye|batain|chahiye|has paid|paid))+$'
)
LINK = re.compile(
    r'(?:^(?:\s*(?:details?|records?|history|payments?|receipts?|report|dues?|balance|'
    r'particulars?|collected|received|paid|outstanding|was|were)\b)*(?:\s+|^)'
    r'(?:for|of|by|from)\s+|^\s*(?:student|pupil)\s+(?:named|called)\s+)(.+)$'
)
FOLLOW_FEE = re.compile(
    r'^(?:(?:(?:ki|ka|ke|kay|کی|کا|کے|की|का|के)\s+)?'
    r'(?:details?|records?|history|payments?|receipts?|report|dues?|balance|'
    r'particulars?|تفصیل|تفصیلات|ریکارڈ|حساب|رپورٹ|ادائیگی|ڈیٹیل|تفصیلیں|डिटेल|विवरण|रिकॉर्ड|रिपोर्ट)\s+|'
    r'(?:student(?: named| called)?|pupil(?: named| called)?|طالب علم|اسٹوڈنٹ|سٹوڈنٹ|'
    r'for|of|by|کو|کے لیے|کے نام|विद्यार्थी|स्टूडेंट)\s+)+'
)
AGGREGATE = frozenset(name_key(
    'a an the tell show give get my me what is did do does has was were will should please could can how much many '
    'who up take took have still owe owes their any there each maximum minimum across within just are enough audit '
    'to from in for of by at on with only this all our we us school schoolwide today yesterday tomorrow this week '
    'last previous month current year next day date days daily term total totals amount amounts collected collect '
    'collection collections received receipt receipts due dues unpaid paid pay payment payments settled deposit '
    'deposited outstanding remaining accounts account cash fees fee collection report reports records record counter '
    'came come comes has been into history detail details figures compare vs versus and also which student students '
    'pupil pupils children kids the list names name register sheet grid defaulters father guardian all classes '
    'family families admission new advance refund refunded last friday thursday wednesday tuesday monday saturday '
    'sunday first second third fourth fifth sixth seventh eighth ninth tenth last tak din today '
    'jan feb mar apr jun jul aug sep oct nov dec aaj aj kal aai ai aayi ayi aain wasool wasul kitni kitna '
    'kitne jama jamaa le kar lekar se tak day month mtd maah mahina mahinay is iss mujhe btao batao bataen '
    'bachay bache bachon bachoun talba kis kisne konse kaun kon kin ka ki kay ke ne di ada milay mili '
    'par baaqi hain hai huin hue hui jo abhi nahi nahin ye yeh batado batayen batain mein walidain parents '
    'آج اج کل کوئی کتنا کتنی کتنے کیا کتنی ہے ہیں ہوا ہوئی ہوئیں آئی ائی آئیں ادا ادائیگی وصول وصولی '
    'رقم جمع اکٹھی اکٹھا آئی ملی موصول کل کل طلبہ طلبا بچے بچہ بچوں بچی بچیوں والد والدین دو دیں دکھاؤ دکھائیں بتاؤ '
    'بتاو بتائیں نام رپورٹ رپورٹس تفصیل تفصیلات ریکارڈ اسکول سکول کی کے کا نے میں سے لے کر تک مجھے یہ وہ '
    'جو کہ یا نہیں پر ابھی اس ان علم طالب علموں گئی گیا کوئی آیا بتا بارے متعلق جناب والا والی والے کا ڈیٹیل آڈٹ '
    'کون کونسا کن کس ماہ مہینے تاریخ اسی ہر سب تاریخیں بقایا بقایاجات باقی واجب الادا فیسیں فیسوں یکم ایکم پہلی '
    'आज कल कौन कितनी कितना फीस आई जमा हुई के का की बताओ दिखाओ दो मुझे स्कूल बच्चे बच्चों रिकॉर्ड रिपोर्ट नाम'
).split()) | frozenset(name_key(' '.join((*MONTH_NAMES,*COLLECTION_TERMS,*DUE_TERMS,*QUANTITY_TERMS))).split())


def _person_name(segment,campuses=()):
    value = segment.strip(" ,،:;؟?!.\u2019\u2018\"")
    for label in campuses:
        # A typed “in North campus” is a separate scope, not part of a
        # student's name. The reader validates the campus again before query.
        value=re.sub(r'\s+(?:in|at)\s+'+re.escape(_text(label))+r'\s+'
                     r'(?:campus|کیمپس|कैंपस)(?=\s|$).*$', '',value)
    value = PRIORITY_TAIL.split(value, maxsplit=1)[0].strip()
    value = PREFIX.sub('', value)
    value = SUFFIX.sub('', value).strip()
    value = re.sub(r"'s$", '', value).strip()
    return name_key(value)


def _specific(candidate):
    return bool(candidate and any(
        token not in AGGREGATE and not re.fullmatch(r'\d+(?:st|nd|rd|th)?',token) for token in candidate.split()
    ))


@dataclass(frozen=True)
class Subject:
    name: str = ''
    code: str = ''
    sid: bool = False
    ambiguous: bool = False


def person_fee_question(question, campuses=(), *, clarify_reference=False):
    from owner_assistant import clauses
    parts=clauses(question)
    if len(parts)>1:
        # An ordinary multi-report request remains supported. If any part
        # scopes a fee report to a person, don't leak a broad second result
        # or guess how the filters apply across clauses.
        return Subject(ambiguous=True) if any(_person_fee_part(part,campuses) is not None for part in parts) else None
    part = parts[0] if parts else question
    subject = _person_fee_part(part,campuses)
    if subject is not None or not clarify_reference:
        return subject
    # Name lookups never put a pupil in conversational history. A referring
    # payment question without a known context must not offer a broad report
    # as though it would answer for the pupil.
    q = _text(part)
    if (PERSON_REFERENCE.match(q) and (FEE.search(q) or REFERENCE_PAYMENT.search(q))
            and not has(words(q), GUIDE_MARKERS+EXPENSE_TERMS+PAYROLL_TERMS+STAFF_TERMS)):
        return Subject(ambiguous=True)
    return None


def _person_fee_part(question,campuses):
    """Return None for ordinary reports; return a subject or safe clarification."""
    q = _text(question)
    flags=words(question)
    anchor=FEE if FEE.search(q) else PAYMENT_HISTORY
    if not anchor.search(q) or has(flags, GUIDE_MARKERS):
        return None
    if anchor is PAYMENT_HISTORY and has(flags,EXPENSE_TERMS+PAYROLL_TERMS+STAFF_TERMS+('vendor','supplier')):
        return None
    codes = list(ID.finditer(q))
    if len(codes)>1 or (codes and not codes[0]['value']):
        return Subject(ambiguous=True)
    code = codes[0]['value'] if codes else ''
    sid = bool(codes and codes[0]['kind'] in ('sid','student id','اسٹوڈنٹ آئی ڈی','سٹوڈنٹ آئی ڈی'))
    stripped = SESSION.sub(' ',ID.sub(' ',q))
    fee=anchor.search(stripped)
    if not fee:
        return Subject(ambiguous=True)
    before, after = stripped[:fee.start()], stripped[fee.end():]
    if (not code and not _specific(_person_name(before,campuses))
            and has(words(question),('which students','which children','کون کون','کن کن','کس کس','کس نے',
                                     'کلاس وار','جماعت وار','class wise','by class','fee sheet'))):
        return None
    match=LINK.search(after)
    raw_tail=(match[1] if match else FOLLOW_FEE.sub('',after.strip())).strip()
    # Unmarked English "fee record Noor Fatima", Urdu "فیس کا ریکارڈ
    # نور فاطمہ کا دو" and Roman speech can all place the name after “fee”.
    # If a school/campus/class scope is expressed instead, leave it to its
    # already-validated aggregate path; do not treat the name of a campus
    # as a person.
    tail=_person_name(raw_tail,campuses)
    campus_scope=any(re.match(re.escape(_text(label))+r'\s+(?:campus|کیمپس|कैंपस)(?:\s|$)',raw_tail)
                     for label in campuses)
    if campus_scope or re.search(r'^(?:class|grade|campus|school|students|کیمپس|کلاس|جماعت|اسکول)(?:\s|$)|'
                                 r'^\S+\s+(?:campus|school|کیمپس|اسکول)(?:\s|$)',raw_tail):
        tail=''  # Report-scope phrase, not an assumed name.
    front=_person_name(before,campuses)
    if re.search(r'(?:^|\s)(?:campus|school|class|grade|section|کیمپس|اسکول|کلاس|جماعت|سیکشن)$',front):
        front=''
    names={part for part in (front,tail) if _specific(part)}
    personal_only = bool(re.search(r"(?:\bstudent's\s+|\bchild's\s+|طالب علم کی\s+|انفرادی\s+)$",before))
    if not (names or code or personal_only):
        return None
    if len(names)>1:
        return Subject(ambiguous=True)
    name=next(iter(names),'')
    if (name and (len(name.split())<2 or any(token in {'or','and','aur','ya','اور','یا','और','या'} for token in name.split()))
            or sid and not re.fullmatch(r'[1-9][0-9]{0,8}',code)):
        return Subject(ambiguous=True)
    return Subject(name,code,sid)


def answer_student_fees(app, db, Student, subject, question, urdu, campus, campuses, classes, today, default_period):
    tr=lambda en, ur:localized(urdu,en,ur)
    money=lambda amount:pkr(amount,urdu)
    title=tr('Student fee record','طالب علم کا فیس ریکارڈ')

    def clarification(en,ur):
        return dict(urdu=urdu,title=title,message=tr(en,ur))

    if subject.ambiguous or not (subject.name or subject.code):
        return clarification('Enter one student’s exact full name or admission number. No fee record was shown.',
                             'ایک طالب علم کا پورا محفوظ نام یا داخلہ نمبر لکھیں۔ کوئی فیس ریکارڈ نہیں دکھایا گیا۔')
    flags=words(question)
    requested, typed_campus=mentioned_label(question,('campus','کیمپس','कैंपस'),campuses)
    all_campuses=has(flags,('all campuses','تمام کیمپس','sab campus','saare campus'))
    if requested and typed_campus is None and not all_campuses:
        return clarification('Select the exact campus for this student.', 'اس طالب علم کا درست کیمپس منتخب کریں۔')
    campus = '' if all_campuses else typed_campus or campus
    class_name=mentioned_class(question,classes(campus)) if has(flags,CLASS_MARKERS) else ''
    if has(flags,CLASS_MARKERS) and not class_name:
        return clarification('Use the class name saved at that campus.', 'اس کیمپس میں محفوظ جماعت کا پورا نام لکھیں۔')
    sessions=list(SESSION.finditer(_text(question)))
    if len(sessions)>1 or (sessions and not sessions[0]['value']):
        return clarification('Enter one exact academic session, such as Session 2027.',
                             'ایک درست سیشن لکھیں، مثلاً سیشن 2027۔')
    if has(flags,('section','سیکشن','account','اکاؤنٹ','cash','نقد','specific fee head','fee refund','فیس کی واپسی')):
        return clarification('Use Fee Reports for a section, payment-account, fee-head or refund filter.',
                             'سیکشن، ادائیگی اکاؤنٹ، فیس کی مد یا واپسی کے لیے تفصیلی فیس رپورٹس استعمال کریں۔')
    dates=SESSION.sub(' ',ID.sub(' ',_text(question)))
    if class_name:
        for marker in CLASS_MARKERS:
            dates=re.sub(r'(?<!\w)'+re.escape(marker)+r'\s+\d{1,2}(?!\w)',' ',dates)
    dated, period=period_in(dates,today)
    if dated and period is None:
        return clarification('Enter a single date or a valid date range. No fee record was shown.',
                             'ایک درست تاریخ یا مدت لکھیں۔ کوئی فیس ریکارڈ نہیں دکھایا گیا۔')
    start,end=period or default_period
    detail=app.extensions['record_models']['student']
    eligible=db.session.query(Student.id,Student.name,Student.admission_no).join(detail,detail.student_id==Student.id)
    if campus:
        eligible=eligible.filter(detail.data['campus'].as_string()==campus)
    if class_name:
        eligible=eligible.filter(Student.class_name==class_name)
    if sessions:
        eligible=eligible.filter(detail.data['academic_session'].as_string()==sessions[0]['value'])
    if subject.sid:
        eligible=eligible.filter(Student.id==int(subject.code))
    elif subject.code:
        eligible=eligible.filter(func.lower(Student.admission_no)==subject.code)
    matched=[]
    for ident,saved_name,code in eligible.yield_per(256):
        if subject.name and name_key(saved_name)!=subject.name:
            continue
        if subject.code and not subject.sid and _text(code)!=subject.code:
            continue
        matched.append(ident)
        if len(matched)>1:
            break
    if len(matched)!=1:
        return clarification(
            'No unique student matched in this school and scope. Enter the exact admission number or add the saved class. No fee record was shown.',
            'اس اسکول اور منتخب دائرے میں ایک منفرد طالب علم نہیں ملا۔ درست داخلہ نمبر یا محفوظ جماعت لکھیں۔ کوئی فیس ریکارڈ نہیں دکھایا گیا۔',
        )
    ident=matched[0]
    selected=eligible.filter(Student.id==ident).with_entities(Student,detail).one_or_none()
    if selected is None or (subject.name and name_key(selected[0].name)!=subject.name):
        return clarification('The saved student record changed. Ask again with the exact admission number.',
                             'محفوظ طالب علم ریکارڈ بدل گیا ہے؛ درست داخلہ نمبر سے دوبارہ پوچھیں۔')
    student, profile=selected
    ops=app.extensions['ops_models']
    Bill,Receipt=ops['bill'],ops['receipt']
    bills=Bill.query.filter(Bill.student_id==ident,Bill.month.between(start.strftime('%Y-%m'),end.strftime('%Y-%m'))).all()
    receipts=db.session.query(Receipt).join(Bill,Bill.id==Receipt.bill_id).filter(
        Receipt.student_id==ident,Bill.student_id==ident,Receipt.voided.is_(False),Receipt.day.between(start,end)
    )
    received, discount, count=receipts.with_entities(
        func.coalesce(func.sum(Receipt.amount),0),func.coalesce(func.sum(Receipt.discount),0),func.count(Receipt.id)
    ).one()
    rows=[
        (tr('Student','طالب علم'),student.name),
        (tr('Admission no.','داخلہ نمبر'),student.admission_no),
        (tr('Class','جماعت'),student.class_name or '—'),
        (tr('Session','سیشن'),profile.data.get('academic_session') or '—'),
        (tr('Billed in matching months','متعلقہ مہینوں کے جاری چالان'),money(sum(b.total for b in bills))),
        (tr('Currently due on those challans','ان چالانوں کا موجودہ بقایا'),money(0 if student.status in FORMER_STUDENT_STATUSES else sum(b.remaining for b in bills))),
        (tr('Received by payment date','تاریخ کے مطابق وصول شدہ رقم'),money(received)),
        (tr('Discounts by payment date','تاریخ کے مطابق علیحدہ رعایت'),money(discount)),
    ]
    if student.father and has(flags,('father name','father s name','guardian name','guardian s name',
                                     'والد کا نام','سرپرست کا نام','पिता का नाम')):
        rows.insert(2,(tr('Father / guardian','والد یا سرپرست'),student.father))
    listing=receipts.order_by(Receipt.day.desc(),Receipt.id.desc()).limit(25).all()
    out=dict(urdu=urdu,title=title,rows=rows,campus=profile.data.get('campus') or campus,
             period=str(start) if start==end else f'{start} {tr("to","تا")} {end}',
             headers=[tr('Payment date','ادائیگی کی تاریخ'),tr('Receipt no.','رسید نمبر'),
                      tr('Received','وصول شدہ رقم'),tr('Discount','رعایت')],
             table_rows=[(str(r.day),r.id,money(r.amount),money(r.discount)) for r in listing],table_total=count,
             source=tr('Non-void receipts by payment date. Billed and due amounts cover the corresponding billing months. Session is from the saved student profile.',
                       'ادائیگی کی تاریخ کے مطابق غیر منسوخ رسیدیں۔ جاری چالان اور بقایا متعلقہ فیس مہینوں کے مطابق ہیں۔ سیشن محفوظ طالب علم ریکارڈ سے لیا گیا ہے۔'))
    if not count:
        out['message']=tr('No fee receipts in this period.','اس مدت میں اس طالب علم کی کوئی فیس رسید درج نہیں ہوئی۔')
    # The direct report link carries only the matched internal number, never
    # the requested name or any private record details.
    from flask import url_for
    filt={'from':start.isoformat(),'to':end.isoformat(),'campus':campus,'person_id':ident}
    if class_name:
        filt['class_name']=class_name
    if sessions:
        filt['academic_session']=sessions[0]['value']
    out['url']=url_for('reports.fees',view='daily-fees',**filt)
    out['url_label']=tr('Open this student’s dated receipts','اسی طالب علم کی رسیدیں دیکھیں')
    return out
