from datetime import date
import unittest

from flask import g,session
from app import app
from owner_assistant import catalogue, compound, ranked_sources, semantic_dataset, time_comparison


class OwnerAssistantPlanningTests(unittest.TestCase):
    today = date(2026,12,8)

    def test_compose_reports_that_werent_examples_without_a_model(self):
        with app.test_request_context('/owner-app/reports/ask'):
            session['owner_id']=1
            g.school_identity={'scope':'fictional'}
            combined=compound(app,'How many pupils were marked absent today; who settled at the fee counter yesterday; trial balance',
                              today=self.today,selected_month=self.today.replace(day=1))
            self.assertEqual([(a.kind,a.key) for a in combined],
                             [('dataset','student-attendance'),('dataset','fee-received'),('report','ledger-trial')])
            self.assertEqual(compound(app,'Student attendance today; QZZ unrecognized requesting something',
                                      today=self.today,selected_month=None),[])

    def test_comparison_uses_two_periods_and_no_provider(self):
        actions=time_comparison('Compare received fees today vs yesterday',today=self.today)
        self.assertEqual([a.key for a in actions],['fee-received','fee-received'])
        self.assertEqual(actions[0].period,(self.today,self.today))
        self.assertEqual(actions[1].period,(date(2026,12,7),date(2026,12,7)))
        self.assertEqual(time_comparison('Compare fees with an unknown year',today=self.today),[])

    def test_rank_checks_the_whole_live_library(self):
        query='Could I get who settled up at the counter, our books check and instructions for moving in an intake?'
        with app.test_request_context('/owner-app/reports/ask'):
            session['owner_id']=1
            g.school_identity={'scope':'fictional'}
            full=catalogue(app,query)
            self.assertIn('roll-slips',full['reports'])
            self.assertGreater(len(full['reports']),80)
            self.assertGreater(len(full['guides']),100)
            reports,guides=ranked_sources(app,full,query)
            self.assertIn('school-migration',{key for _,key in guides})
            self.assertIn('ledger-trial',{key for _,key in reports})

    def test_choose_topics_but_not_unrelated_or_combined_ones(self):
        self.assertEqual(semantic_dataset('Which pupils were missing?'),'student-attendance')
        self.assertEqual(semantic_dataset('payroll disbursed'),'salary-payments')
        self.assertEqual(semantic_dataset('rcpzzz'), '')
        self.assertEqual(semantic_dataset('how do I pay the salary'), '')
        self.assertEqual(semantic_dataset('New admissions and income'), '')
