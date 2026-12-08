from datetime import date
import unittest

from owner_report_intents import mentioned_label, period_in, resolve_intent


class ReportIntentTests(unittest.TestCase):
    today = date(2026,12,8)

    def test_four_transcriptions_of_month_to_date(self):
        for question in ('Month to date','From the 1st to today?','Ek se le kar aaj tak',
                         'یکم تاریخ سے آج تک','ایک سے لے کر آج تک','एकम से लेकर आज तक'):
            with self.subTest(question=question):
                self.assertEqual(period_in(question,self.today),(True,(date(2026,12,1),self.today)))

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
