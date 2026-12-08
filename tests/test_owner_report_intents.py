from datetime import date
import unittest

from owner_report_intents import mentioned_label, period_in, resolve_intent, spoken_today_conflict


class ReportIntentTests(unittest.TestCase):
    today = date(2026,12,8)

    def test_four_transcriptions_of_month_to_date(self):
        for question in ('Month to date','From the 1st to today?','Ek se le kar aaj tak',
                         'یکم تاریخ سے آج تک','ایک سے لے کر آج تک','एकम से लेकर आज तक'):
            with self.subTest(question=question):
                self.assertEqual(period_in(question,self.today),(True,(date(2026,12,1),self.today)))

    def test_spoken_admission_and_restarted_period(self):
        for question in (
            'اج سے لے کر یعنی آپ مجھے بتاؤ کہ یکم سے لے کے اج تک کوئی سکول میں ایڈمیشن ہوا ہے؟',
            'یکم سے لےکر آج تک کوئی ایڈ مشن ہوا؟',
            'یکم से लेकर आज तक कोई स्कूल में एडमिशन हुआ है',
            'Maine ye poocha hai ke yakum December se lekar yakum December do hazar chhabis se lekar aaj tak koi admission hua hai?',
        ):
            with self.subTest(question=question):
                intent=resolve_intent(question,self.today)
                self.assertEqual(intent.key,'admissions-count')
                self.assertEqual(intent.period,(date(2026,12,1),self.today))
        self.assertEqual(period_in('yakum December se saat December tak',self.today),
                         (True,(date(2026,12,1),date(2026,12,7))))
        self.assertEqual(period_in('یکم نومبر سے آج تک کتنے نئے داخلے ہوئے',self.today),
                         (True,(date(2026,11,1),self.today)))
        q='yakum December do hazar chhabis se lekar aaj saat tareekh do hazar chhabis tak koi admission hua'
        self.assertTrue(spoken_today_conflict(q,self.today))
        self.assertEqual(period_in(q,self.today),(True,None))
        self.assertFalse(spoken_today_conflict('آج سات بچے سکول آئے',self.today))
        self.assertIsNone(resolve_intent('admission inquiries for this month',self.today))

    def test_exact_ranges_and_ambiguous_dates(self):
        for question in ('2026-12-01 to 2026-12-08','۲۰۲۶-۱۲-۰۱ تا ۲۰۲۶-۱۲-۰۸',
                         '01/12/2026 to 08/12/2026'):
            self.assertEqual(period_in(question,self.today),(True,(date(2026,12,1),self.today)))
        for question in ('2026-12-10','2026-12-34','from 2026-12-07 to 2026-12-06',
                         'from 2026-12-07 to 08/12/2026','the last 999 days'):
            self.assertEqual(period_in(question,self.today),(True,None))

    def test_unrelated_data_does_not_fall_back_to_previous_fees(self):
        previous=resolve_intent('آج کتنی فیس آئی؟',self.today)
        self.assertEqual(previous.key,'fee-received')
        self.assertIsNone(resolve_intent('List exam results for today',self.today,previous,'class-results'))
        self.assertEqual(resolve_intent('And from the 1st to now?',self.today,previous).period,
                         (date(2026,12,1),self.today))
        self.assertEqual(resolve_intent('کن کن بچوں کی فیس آئی؟',self.today,previous).breakdown,'students')

    def test_campus_labels_are_exact_and_multiple_mentions_not_selected(self):
        choices=['North','North Main','South']
        self.assertEqual(mentioned_label('campus North Main',('campus',),choices),(True,'North Main'))
        self.assertEqual(mentioned_label('North campus and South campus',('campus',),choices),(True,None))
        self.assertEqual(mentioned_label('Northeast campus',('campus',),choices),(True,None))

class ExpenseAndContextTests(unittest.TestCase):
    def test_native_expenses_in_multiple_unseen_word_orders(self):
        today=date(2026,12,8)
        prior=resolve_intent('new admissions today',today)
        for question,period in (
            ('اج کتنا ایکسپینس ہوا ہے اسکول میں', (today,today)),
            ('kal school ke kharchay kitnay thay', (date(2026,12,7),date(2026,12,7))),
            ('This month show school spending', (date(2026,12,1),today)),
            ('کل سکول کے اکسپنس کتنے تھے', (date(2026,12,7),date(2026,12,7))),
        ):
            with self.subTest(question=question):
                result=resolve_intent(question,today,prior)
                self.assertEqual((result.key,result.period),('expense-total',period))
                self.assertFalse(result.used_context)
        self.assertEqual(resolve_intent('Income and expenses today',today,prior).key,'income-expense')
        self.assertIsNone(resolve_intent('آج خرخر کالا کتنا تھا',today,prior))
        self.assertIsNone(resolve_intent('Today tell me qzz equipment names',today,prior))
        self.assertEqual(resolve_intent('اور کل؟',today,prior).key,'admissions-count')
