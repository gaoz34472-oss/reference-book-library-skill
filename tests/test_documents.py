"""Behavioral checks for a single library entry over both physical stores."""
import hashlib
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from test_smoke import ROOT, make_pdf
sys.path.insert(0,str(ROOT/'scripts'))
from build_index import build_books, build_papers


class DocumentsTest(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve(); self.index=self.root/'index'; self.index.mkdir()
        self.env={**os.environ,'REFERENCE_LIBRARY_HOME':str(self.index)}
        book=self.root/'book.pdf'; paper=self.root/'paper.pdf'; expanded=self.root/'expanded.pdf'
        make_pdf(book,'Alpha handbook',['alpha background','alpha beta book evidence'])
        make_pdf(paper,'Alpha research',['alpha beta paper evidence','other evidence'])
        make_pdf(expanded,'Extended handbook',['alpha expanded book evidence'])
        build_books(self.index,[book],'materials')
        build_papers(self.index,self.index,[paper,expanded],'materials')
        self.book=json.loads((self.index/'catalog.json').read_text(encoding='utf-8'))[0]['id']
        records=self.records()
        self.paper=next(r['id'] for r in records if r['title']=='Alpha research')
        self.extended=next(r['id'] for r in records if r['title']=='Extended handbook')
        for record in records:
            record['document_type']='book' if record['id']==self.extended else 'journal_article'
        self.save(records)

    def records(self):
        return json.loads((self.index/'papers.json').read_text(encoding='utf-8'))['papers']

    def save(self,records):
        (self.index/'papers.json').write_text(json.dumps({'papers':records}),encoding='utf-8')

    def run_cli(self,*args,ok=True):
        result=subprocess.run([sys.executable,'-B','-X','utf8',str(ROOT/'scripts/documents.py'),*args],
                              env=self.env,capture_output=True,encoding='utf-8',timeout=60)
        if ok:
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        else:
            self.assertNotEqual(result.returncode,0)
        return json.loads(result.stdout) if result.stdout else {}

    def test_metadata_types_and_filters_span_both_stores(self):
        result=self.run_cli('list','--kind','book')
        self.assertEqual({r['id'] for r in result['results']},{self.book,self.extended})
        found=self.run_cli('find','alpha','--kind','paper','--limit','1')
        self.assertEqual([r['id'] for r in found['results']],[self.paper])
        self.assertEqual(self.run_cli('list','--category','unknown')['matched'],0)
        self.assertEqual(self.run_cli('list','--type','book')['matched'],2)
        records=self.records(); records[0]['document_type']='unfamiliar_record'; self.save(records)
        self.assertEqual(self.run_cli('list','--type','unfamiliar_record')['matched'],1)
        self.assertEqual(self.run_cli('list','--kind','other')['matched'],1)

    def test_explicit_empty_filters_do_not_widen_scope(self):
        self.assertEqual(self.run_cli('list','--category','')['matched'],0)
        self.assertEqual(self.run_cli('list','--type','')['matched'],0)
        self.assertEqual(self.run_cli('search','alpha','--all','--category','')['matched'],0)

    def test_missing_catalogs_are_not_an_initialized_empty_library(self):
        empty=self.root/'empty'; empty.mkdir()
        self.env['REFERENCE_LIBRARY_HOME']=str(empty)
        self.run_cli('list',ok=False); self.run_cli('index',ok=False)
        (empty/'catalog.json').write_text('[]',encoding='utf-8')
        self.assertEqual(self.run_cli('list')['catalog_size'],0)
        self.assertEqual(self.run_cli('index')['books']['documents'],0)

    def test_chinese_literals_and_old_book_aliases_survive_unification(self):
        path=self.index/'catalog.json'; books=json.loads(path.read_text(encoding='utf-8'))
        books[0]['title']='晶界教材'; books[0]['bookmarks']=[{'title':'晶界章节','pdf_page':1}]
        path.write_text(json.dumps(books),encoding='utf-8')
        with closing(sqlite3.connect(self.index/'library.sqlite3')) as db,db:
            db.execute("UPDATE pages SET text='晶界 dislocation proof' WHERE book=?",(self.book,))
        self.assertEqual([r['id'] for r in self.run_cli('find','晶界','--kind','book')['results']],[self.book])
        self.assertEqual(self.run_cli('toc','--doc',self.book,'--query','晶界')['matched'],1)
        self.run_cli('index')
        for query in ['晶界','位错']:
            self.assertGreater(self.run_cli('search',query,'--doc',self.book)['matched'],0)

    def test_old_catalog_snapshot_cannot_label_a_new_cache(self):
        from document_catalog import Catalog
        from document_books import build_books_cache
        old=Catalog(self.index)
        path=self.index/'catalog.json'; books=json.loads(path.read_text(encoding='utf-8'))
        books[0]['title']='Changed new title'; path.write_text(json.dumps(books),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'changed'):
            build_books_cache(old)

    def test_damaged_derived_book_text_rebuilds_from_original_sqlite(self):
        self.run_cli('index')
        pointer=self.index/'.book-search/current.json'
        for damage in ['replace','delete']:
            old=pointer.read_bytes()
            active=pointer.parent/json.loads(old)['generation']
            record=json.loads((active/'papers.json').read_text(encoding='utf-8'))['papers'][0]
            page_file=Path(record['page_text_file'])
            if damage=='replace':
                page_file.write_text(json.dumps([{'pdf_page':1,'text':'zzzzfabricatedevidence'}]),encoding='utf-8')
            else:
                page_file.unlink()
            self.run_cli('index')
            self.assertNotEqual(pointer.read_bytes(),old)
            self.assertEqual(self.run_cli('search','zzzzfabricatedevidence','--all')['matched'],0)
            self.assertGreater(self.run_cli('search','alpha','--doc',self.book)['matched'],0)

    def test_duplicate_ids_fail_instead_of_overwriting(self):
        records=self.records(); records[0]['id']=self.book; self.save(records)
        self.assertIn('Duplicate',self.run_cli('list',ok=False)['error'])

    def test_verified_evidence_and_navigation_share_identity(self):
        for identifier in [self.book,self.paper,self.extended]:
            toc=self.run_cli('toc','--doc',identifier)
            self.assertEqual(toc['document']['id'],identifier)
            self.assertEqual(toc['items'][0]['pdf_page'],1)
            read=self.run_cli('read','--doc',identifier,'--pages','1')
            self.assertEqual(read['document']['id'],identifier)
            self.assertTrue(read['source_verified'])
            self.assertEqual(read['pages'][0]['pdf_page'],1)
            self.assertIn('alpha',read['pages'][0]['text'])
        self.run_cli('read','--doc',self.book,'--pages','1-6',ok=False)
        (self.root/'book.pdf').write_bytes(b'changed source')
        self.assertIn('changed',self.run_cli('read','--doc',self.book,'--pages','1',ok=False)['error'])

    def test_filtered_full_text_and_mixed_scope(self):
        self.run_cli('index')
        for kind in ['page','passage','section']:
            result=self.run_cli('search','alpha beta','--doc',self.book,'--doc',self.paper,'--granularity',kind)
            self.assertEqual({r['document_id'] for r in result['results']},{self.book,self.paper})
            self.assertEqual(result['ranking_method'],'selected_corpus_bm25')
            self.assertTrue(all(r['spans'] for r in result['results']))
        filtered=self.run_cli('search','alpha','--all','--kind','book')
        self.assertEqual({r['document_id'] for r in filtered['results']},{self.book,self.extended})
        self.assertEqual(self.run_cli('search','alpha','--all','--category','unknown')['matched'],0)
        broad=self.run_cli('search','alpha','--all','--limit','2')
        self.assertEqual(len(broad['results']),2)
        self.assertEqual(len({r['collection'] for r in broad['results']}),2)

    def test_and_fallback_is_global_across_stores(self):
        # Book has alpha only; only the extended store has an AND match.
        with closing(sqlite3.connect(self.index/'library.sqlite3')) as db,db:
            db.execute("UPDATE pages SET text='alpha only' WHERE book=?",(self.book,))
        self.run_cli('index')
        result=self.run_cli('search','alpha beta','--all')
        self.assertEqual(result['match_mode'],'all_groups')
        self.assertEqual({r['document_id'] for r in result['results']},{self.paper})

    def test_stale_book_cache_and_failed_build_preserve_active(self):
        self.run_cli('index')
        pointer=self.index/'.book-search/current.json'; before=pointer.read_bytes()
        with closing(sqlite3.connect(self.index/'library.sqlite3')) as db,db:
            db.execute("UPDATE pages SET text='new changed text' WHERE book=?",(self.book,))
        self.assertIn('stale',self.run_cli('search','alpha','--all',ok=False)['error'])
        (self.index/'catalog.json').write_text('{invalid',encoding='utf-8')
        self.run_cli('index',ok=False)
        self.assertEqual(pointer.read_bytes(),before)

    def test_ebook_variant_keeps_its_own_units_and_hash(self):
        source=self.root/'alternate.epub'; source.write_bytes(b'synthetic ebook source')
        sha=hashlib.sha256(source.read_bytes()).hexdigest()
        pages=self.root/'ebook-pages.json'; pages.write_text(json.dumps([{'content_unit':1,'locator':'chapter-a',
                    'text':'alpha beta alternate evidence','low_text':False}]),encoding='utf-8')
        records=self.records(); record=next(r for r in records if r['id']==self.paper)
        record['alternate_sources']=[{'source':str(source),'sha256':sha,'page_text_file':str(pages),
                                     'page_unit':'ebook_content_unit','version':'alternate'}]
        self.save(records)
        result=self.run_cli('read','--doc',self.paper,'--variant',sha[:12],'--pages','1')
        self.assertEqual(result['source_sha256'],sha)
        self.assertIsNone(result['pages'][0]['pdf_page'])
        self.assertEqual(result['pages'][0]['content_unit'],1)
        found=self.run_cli('search','alpha','--doc',self.paper,'--variant',sha[:12],'--granularity','passage')
        self.assertEqual(found['results'][0]['source_sha256'],sha)
        self.assertIsNone(found['results'][0]['pdf_page'])

    def test_render_uses_same_id_and_new_output(self):
        output=self.root/'page.png'
        result=self.run_cli('render','--doc',self.book,'--page','1','--output',str(output))
        self.assertTrue(result['source_verified'])
        self.assertTrue(output.read_bytes().startswith(b'\x89PNG'))
        self.run_cli('render','--doc',self.book,'--page','1','--output',str(output),ok=False)


if __name__=='__main__':
    unittest.main()
