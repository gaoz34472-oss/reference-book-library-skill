import sys
import unittest
from test_smoke import ROOT
sys.path.insert(0, str(ROOT / 'scripts'))
from evaluate_retrieval import metrics, validate_cases, matches_gold


class EvaluationTest(unittest.TestCase):
    def test_section_match_uses_all_spans_and_offsets(self):
        hit={'paper':'p','pdf_page':2,'spans':[
            {'pdf_page':2,'content_unit':None,'char_start':0,'char_end':100},
            {'pdf_page':3,'content_unit':None,'char_start':10,'char_end':80}]}
        self.assertTrue(matches_gold(hit,{'paper':'p','pdf_page':3,'char_start':20,'char_end':30}))
        self.assertFalse(matches_gold(hit,{'paper':'p','pdf_page':3,'char_start':0,'char_end':30}))
        self.assertFalse(matches_gold(hit,{'paper':'q','pdf_page':3}))

    def test_metrics_separate_retrieval_and_negatives(self):
        rows = [
            {'answerable': True, 'rank': 1, 'matched': 3, 'document_hit': True, 'latency_ms': 10},
            {'answerable': True, 'rank': 3, 'matched': 3, 'document_hit': True, 'latency_ms': 20},
            {'answerable': True, 'rank': None, 'matched': 0, 'document_hit': False, 'latency_ms': 30},
            {'answerable': False, 'rank': None, 'matched': 0, 'document_hit': False, 'latency_ms': 40},
            {'answerable': False, 'rank': None, 'matched': 2, 'document_hit': False, 'latency_ms': 50},
        ]
        result = metrics(rows, 3)
        self.assertAlmostEqual(result['hit_at_k'], 2/3)
        self.assertAlmostEqual(result['mrr_at_k'], (1 + 1/3)/3)
        self.assertEqual(result['negative_no_hit_rate'], 0.5)
        self.assertEqual(result['answerable_cases'], 3)

    def test_invalid_gold_and_split_leak_rejected(self):
        with self.assertRaises(ValueError):
            validate_cases([{'id':'a','query':'x','split':'test','gold':[]}])
        with self.assertRaisesRegex(ValueError, 'split'):
            validate_cases([
                {'id':'a','query':'x','split':'dev','answerable':True,'gold':[{'paper':'p','pdf_page':1}]},
                {'id':'b','query':'y','split':'test','answerable':True,'gold':[{'paper':'p','pdf_page':2}]}])
        with self.assertRaisesRegex(ValueError, 'split'):
            validate_cases([
                {'id':'a','query':'x','split':'dev','answerable':True,'gold':[{'paper':'p','pdf_page':1}]},
                {'id':'b','query':'y','split':'test','answerable':False,'gold':[], 'scope':['p']}])
