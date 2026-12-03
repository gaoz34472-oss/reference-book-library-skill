import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from test_smoke import ROOT, make_pdf
sys.path.insert(0, str(ROOT / 'scripts'))
from build_index import build
from paper_search_index import build_cache, search_cache


class PersistentSearchTest(unittest.TestCase):
    def test_cjk_excerpt_preserves_original_text(self):
        from paper_bm25 import ranked_pages
        with TemporaryDirectory() as directory:
            index = Path(directory); path = index / 'pages.json'
            page = {'pdf_page':1, 'text':'量子态证据'}
            path.write_text(json.dumps([page]), encoding='utf-8')
            record = {'id':'paperCJK', 'title':'Synthetic CJK', 'page_text_file':str(path)}
            (index / 'papers.json').write_text(json.dumps({'papers':[record]}))
            build_cache(index)
            clauses = ['"量子 子态"']
            self.assertEqual(search_cache(index, clauses, None, 3)['results'][0]['excerpt'], page['text'])
            self.assertEqual(ranked_pages([record], clauses, 3)[2][0]['excerpt'], page['text'])

    def test_full_corpus_reuse_scope_and_stale(self):
        with TemporaryDirectory() as directory:
            root = Path(directory); index = root / 'index'
            first = root / 'one.pdf'; other = root / 'other.pdf'
            make_pdf(first, 'Synthetic Study A', ['Introduction.', 'Grain boundary excess volume is a body-only topic.'])
            make_pdf(other, 'Synthetic Study B', ['A completely unrelated discussion.'])
            build([], [first, other], index, 'general')
            result = build_cache(index)
            self.assertEqual(result['updated_documents'], 2)
            again = build_cache(index)
            self.assertEqual(again['updated_documents'], 0)
            hits = search_cache(index, ['"excess volume"'], None, 3)
            self.assertEqual(hits['matched'], 1)
            hit = hits['results'][0]
            self.assertEqual(hit['pdf_page'], 2)
            self.assertTrue(hit['source_sha256'])
            self.assertEqual(hit['page_unit'], 'pdf_page')
            records = json.loads((index / 'papers.json').read_text())['papers']
            wrong = next(item['id'] for item in records if item['id'] != hit['paper'])
            self.assertEqual(search_cache(index, ['"excess volume"'], [wrong], 3)['matched'], 0)
            record = next(item for item in records if item['id'] == hit['paper'])
            path = Path(record['page_text_file'])
            pages = json.loads(path.read_text()); pages[1]['text'] = 'New corrected text.'
            path.write_text(json.dumps(pages))
            with self.assertRaisesRegex(ValueError, 'stale'):
                search_cache(index, ['"excess volume"'], None, 3)
            self.assertEqual(build_cache(index)['updated_documents'], 1)
            self.assertEqual(search_cache(index, ['"excess volume"'], None, 3)['matched'], 0)

    def test_ebook_location_and_failed_update_keeps_old_cache(self):
        with TemporaryDirectory() as directory:
            index = Path(directory)
            pages = index / 'pages.json'
            pages.write_text(json.dumps([{'content_unit': 1, 'locator': 'Chapter 4', 'text': 'Quantum state evidence.'}]))
            (index / 'papers.json').write_text(json.dumps({'papers': [{
                'id': 'paperEBOOK', 'title': 'Synthetic ebook', 'source': 'synthetic.epub',
                'page_unit': 'ebook_content_unit', 'page_text_file': str(pages)}]}))
            build_cache(index)
            hit = search_cache(index, ['"quantum"'], None, 3)['results'][0]
            self.assertIsNone(hit['pdf_page'])
            self.assertEqual((hit['content_unit'], hit['locator']), (1, 'Chapter 4'))
            old = (index / 'paper-search.sqlite3').read_bytes()
            pages.write_text('{broken')
            with self.assertRaises(ValueError):
                build_cache(index)
            self.assertEqual((index / 'paper-search.sqlite3').read_bytes(), old)
