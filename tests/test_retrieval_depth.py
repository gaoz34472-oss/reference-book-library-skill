import json
from contextlib import closing
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_smoke import ROOT
sys.path.insert(0, str(ROOT / 'scripts'))
import paper_search_index as search
from paper_bm25 import ranked_pages


def write_document(root, identifier, texts, sections=None, ebook=False):
    path = root / (identifier + '.json')
    unit = 'content_unit' if ebook else 'pdf_page'
    pages = [{unit: i, 'text': text, 'low_text': False} for i, text in enumerate(texts, 1)]
    path.write_text(json.dumps(pages, ensure_ascii=False), encoding='utf-8')
    return {'id':identifier, 'title':identifier, 'page_text_file':str(path),
            'page_unit':'ebook_content_unit' if ebook else 'pdf_page', 'sections': sections or []}


def catalog(root, records):
    (root / 'papers.json').write_text(json.dumps({'papers':records}), encoding='utf-8')


def keys(result):
    return [(item['paper'],item.get('pdf_page'),item.get('content_unit'),item.get('unit_id'))
            for item in result['results']]


class RetrievalDepthTest(unittest.TestCase):
    def test_retargeted_page_directory_invalidates_cache(self):
        import os
        import subprocess
        with TemporaryDirectory() as directory:
            root=Path(directory)
            first=root/'first'; first.mkdir()
            second=root/'second'; second.mkdir()
            a=write_document(first,'paperA',['alpha old'])
            write_document(second,'paperA',['alpha different new content'])
            link=root/'active'
            def point(target):
                if os.name == 'nt':
                    subprocess.run(['cmd','/c','mklink','/J',str(link),str(target)],check=True,capture_output=True)
                else:
                    link.symlink_to(target,target_is_directory=True)
            try:
                point(first)
            except (OSError,subprocess.CalledProcessError):
                self.skipTest('Runtime does not permit creating a directory link')
            try:
                a['page_text_file']=str(link/'paperA.json')
                catalog(root,[a]); search.build_cache(root)
                link.rmdir() if os.name == 'nt' else link.unlink()
                point(second)
                with self.assertRaisesRegex(ValueError,'stale'):
                    search.search_cache(root,['"alpha"'],['paperA'],3)
            finally:
                link.rmdir() if os.name == 'nt' else link.unlink()

    def test_sparse_pages_still_respect_missing_section_start(self):
        from evidence_chunks import units
        record = {'id':'paperA','title':'A','sections':[
            {'title':'Introduction','pdf_start':1},{'title':'Methods','pdf_start':2}]}
        pages = [{'pdf_page':1,'text':'intro'},{'pdf_page':3,'text':'alpha methods'}]
        hits = list(units(record,pages,'section'))
        self.assertEqual(hits[1]['location']['section_title'],'Methods')
        self.assertEqual(hits[1]['location']['section_start'],2)
        self.assertEqual(hits[1]['location']['evidence_pages'],[3])

    def test_chunker_upgrade_invalidates_query_and_rebuild(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            catalog(root,[write_document(root,'paperA',['alpha evidence'])]); search.build_cache(root)
            with patch.object(search,'CHUNK_VERSION','future'):
                with self.assertRaisesRegex(ValueError,'stale'):
                    search.search_cache(root,['"alpha"'],['paperA'],3)
                self.assertEqual(search.build_cache(root)['updated_documents'],1)
                self.assertEqual(search.search_cache(root,['"alpha"'],['paperA'],3)['matched'],1)

    def test_corrupt_saved_image_uses_scoped_fallback(self):
        import sqlite3
        import zlib
        with TemporaryDirectory() as directory:
            root=Path(directory)
            catalog(root,[write_document(root,'paperA',['alpha beta','alpha']),
                          write_document(root,'paperB',['alpha alpha','neutral'])]); search.build_cache(root)
            for scope in [['paperA'],['paperA','paperB']]:
                before=search.search_cache(root,['"alpha"'],scope,3)
                for corrupt in [b'invalid compression',zlib.compress(b'invalid sqlite')]:
                    with closing(sqlite3.connect(search.cache_path(root))) as db, db:
                        db.execute('UPDATE documents SET local_index=? WHERE id=?',(corrupt,'paperA'))
                    after=search.search_cache(root,['"alpha"'],scope,3)
                    self.assertEqual(keys(before),keys(after))

    def test_excerpt_locates_hyphenated_word(self):
        text = 'Introductory text. '*80 + 'recrystal-\nlization is discussed here.'
        self.assertIn('recrystal-',search.excerpt(text,['"recrystallization"']))

    def test_catalog_hash_detects_same_stat_change(self):
        import os
        with TemporaryDirectory() as directory:
            root = Path(directory)
            catalog(root,[write_document(root,'paperA',['alpha evidence'])]); search.build_cache(root)
            path=root / 'papers.json'; old=path.stat()
            path.write_bytes(path.read_bytes().replace(b'"title": "paperA"',b'"title": "paperB"'))
            os.utime(path,ns=(old.st_atime_ns,old.st_mtime_ns))
            with self.assertRaisesRegex(ValueError,'stale'):
                search.search_cache(root,['"alpha"'],None,3)

    def test_selected_index_fallback_without_saved_image(self):
        import sqlite3
        with TemporaryDirectory() as directory:
            root=Path(directory)
            catalog(root,[write_document(root,'paperA',['alpha beta','alpha'])]); search.build_cache(root)
            before=search.search_cache(root,['"alpha"'],['paperA'],3)
            with closing(sqlite3.connect(search.cache_path(root))) as db, db:
                db.execute('UPDATE documents SET local_index=NULL')
            after=search.search_cache(root,['"alpha"'],['paperA'],3)
            self.assertEqual(keys(before),keys(after))

    def test_selected_rank_is_independent_of_unselected_documents(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            a = write_document(root,'paperA',['alpha alpha alpha alpha beta', 'alpha beta beta beta beta'])
            b = write_document(root,'paperB',['alpha beta neutral neutral neutral', 'neutral'])
            catalog(root,[a,b]); search.build_cache(root)
            query = ['"alpha"','"beta"']
            before = search.search_cache(root,query,['paperA','paperB'],5)
            extra = [write_document(root,f'paperX{i}', ['alpha '*50]) for i in range(12)]
            catalog(root,[*extra,b,a]); search.build_cache(root)
            after = search.search_cache(root,query,['paperB','paperA'],5)
            self.assertEqual(keys(before), keys(after))
            memory = ranked_pages([b,a],query,5)[2]
            self.assertEqual(keys(after), keys({'results':memory}))
            self.assertEqual(after['ranking_scope'],'selected_documents')

    def test_queries_do_not_parse_whole_catalog(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            catalog(root,[write_document(root,'paperA',['alpha evidence'])]); search.build_cache(root)
            with patch.object(search,'load_catalog',side_effect=AssertionError('query parsed whole catalog')):
                self.assertEqual(search.search_cache(root,['"alpha"'],None,3)['matched'],1)

    def test_passage_offsets_and_page_order(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            text = 'Introduction unrelated.\n\nThe target definition of alpha beta.\n\nUnrelated appendix.'
            record = write_document(root,'paperA',[text])
            catalog(root,[record]); search.build_cache(root)
            hit = search.search_cache(root,['"alpha"','"beta"'],['paperA'],3,granularity='passage')['results'][0]
            self.assertEqual(hit['granularity'],'passage')
            self.assertEqual(hit['pdf_page'],1)
            self.assertEqual(hit['text'],text[hit['spans'][0]['char_start']:hit['spans'][0]['char_end']])
            self.assertNotIn('appendix',hit['text'])
            memory = ranked_pages([record],['"alpha"','"beta"'],3,granularity='passage')[2]
            self.assertEqual(keys({'results':[hit]}),keys({'results':memory}))

    def test_crlf_paragraphs_and_explicit_section_end(self):
        from evidence_chunks import units
        record={'id':'paperA','title':'Fixture','sections':[{'title':'Short section','pdf_start':1,'pdf_end':1}]}
        pages=[{'pdf_page':1,'text':'First paragraph.\r\n\r\nSecond paragraph.'},
               {'pdf_page':2,'text':'Outside the explicit section.'}]
        paragraphs=list(units(record,pages,'passage'))
        self.assertEqual(paragraphs[0]['text'],'First paragraph.')
        sections=list(units(record,pages,'section'))
        self.assertEqual(sections[0]['location']['evidence_pages'],[1])

    def test_sections_preserve_cross_page_evidence_and_missing_sections(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            record = write_document(root,'paperA',['Introduction.', 'alpha begins here.', 'beta continues here.', 'Other topic.'],
                                    [{'title':'Introduction','pdf_start':1}, {'title':'Definition','pdf_start':2},
                                     {'title':'Appendix','pdf_start':4}])
            catalog(root,[record]); search.build_cache(root)
            hit = search.search_cache(root,['"alpha"','"beta"'],None,3,granularity='section')['results'][0]
            self.assertEqual(hit['section_title'],'Definition')
            self.assertEqual(hit['evidence_pages'],[2,3])
            self.assertNotIn('Other topic',hit['text'])
            self.assertEqual(hit['section_boundary_source'],'catalog_sections')
            record['sections']=[]; catalog(root,[record]); search.build_cache(root)
            self.assertEqual(search.search_cache(root,['"alpha"'],None,3,granularity='section')['matched'],0)

    def test_long_chunks_are_bounded_and_ebooks_are_not_pdf_pages(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            record = write_document(root,'paperE',['量子态证据。'*1200],ebook=True)
            catalog(root,[record]); search.build_cache(root)
            hits = search.search_cache(root,['"量子 子态"'],None,20,granularity='passage')['results']
            self.assertGreater(len(hits),1)
            for hit in hits:
                self.assertIsNone(hit['pdf_page'])
                self.assertEqual(hit['content_unit'],1)
                self.assertLessEqual(len(hit['text']),1400)
                self.assertEqual(hit['evidence_pages'],[])
