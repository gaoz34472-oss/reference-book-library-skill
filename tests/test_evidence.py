import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from test_smoke import ROOT, make_pdf
sys.path.insert(0, str(ROOT / 'scripts'))
from build_index import build
from paper_evidence import document, read_evidence, render_evidence


class EvidenceTest(unittest.TestCase):
    def test_alternate_does_not_inherit_rendering_path(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'pages.json').write_text(json.dumps([{'content_unit':1,'text':'Alternative edition'}]))
            (root / 'papers.json').write_text(json.dumps({'papers':[{
                'id':'paperALT','title':'Synthetic editions','source':'original.pdf','page_unit':'pdf_page',
                'readable_source':'primary-conversion.pdf','readable_source_sha256':'primary-hash',
                'alternate_sources':[{'source':'alternate.epub','sha256':'alternate-hash',
                                      'page_text_file':str(root / 'pages.json')}]}]}))
            selected = document(root, 'paperALT', 'alternate-')
            self.assertFalse(selected.get('readable_source'))
            self.assertFalse(selected.get('readable_source_sha256'))
            self.assertEqual(selected['page_unit'], 'ebook_content_unit')

    @unittest.skipUnless(importlib.util.find_spec('pypdfium2'), 'install optional pypdfium2 renderer')
    def test_render_uses_verified_bytes_if_path_changes(self):
        import pypdfium2 as pdfium
        with TemporaryDirectory() as directory:
            root = Path(directory); first = root / 'one.pdf'; other = root / 'two.pdf'; index = root / 'index'
            make_pdf(first, 'Original', ['ORIGINAL VERSION'])
            make_pdf(other, 'Replacement', ['REPLACEMENT VERSION'])
            original = first.read_bytes()
            build([], [first], index, 'general')
            identifier = json.loads((index / 'papers.json').read_text())['papers'][0]['id']
            constructor = pdfium.PdfDocument
            received = []
            def replace_then_open(data, *args, **kwargs):
                first.write_bytes(other.read_bytes())
                received.append(data)
                return constructor(data, *args, **kwargs)
            with patch.object(pdfium, 'PdfDocument', side_effect=replace_then_open):
                render_evidence(index, identifier, 1, root / 'page.png')
            self.assertEqual(received[0], original)

    def test_verify_changed_source_and_render(self):
        with TemporaryDirectory() as directory:
            root = Path(directory); pdf = root / 'sample.pdf'; index = root / 'index'
            make_pdf(pdf, 'Synthetic Evidence', ['Equation: E = h nu.'])
            build([], [pdf], index, 'general')
            identifier = json.loads((index / 'papers.json').read_text())['papers'][0]['id']
            result = read_evidence(index, identifier, '1')
            self.assertTrue(result['source_verified'])
            self.assertEqual(result['pages'][0]['pdf_page'], 1)
            self.assertEqual(len(result['source_sha256']), 64)
            try:
                import pypdfium2
            except ImportError:
                pass
            else:
                image = root / 'page.png'
                render_evidence(index, identifier, 1, image)
                self.assertTrue(image.read_bytes().startswith(b'\x89PNG'))
            make_pdf(pdf, 'Changed', ['A different equation.'])
            with self.assertRaisesRegex(ValueError, 'changed'):
                read_evidence(index, identifier, '1')

    def test_ebook_and_alternate_hash_are_distinct(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / 'source.epub'; original.write_bytes(b'synthetic ebook fixture')
            variant = root / 'variant.epub'; variant.write_bytes(b'another version')
            pages = root / 'text.json'
            pages.write_text(json.dumps([{'content_unit': 1, 'locator': 'chapter-1', 'text': 'Some evidence.'}]))
            digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
            (root / 'papers.json').write_text(json.dumps({'papers': [{
                'id': 'paperTEST', 'title': 'Synthetic ebook', 'source': str(original),
                'source_sha256': digest(original), 'page_unit': 'ebook_content_unit',
                'page_text_file': str(pages), 'alternate_sources': [{
                    'source': str(variant), 'sha256': digest(variant), 'page_text_file': str(pages)}]}]}))
            result = read_evidence(root, 'paperTEST', '1', digest(variant)[:12])
            self.assertEqual(result['source_sha256'], digest(variant))
            self.assertEqual(result['page_unit'], 'ebook_content_unit')
            self.assertIsNone(result['pages'][0]['pdf_page'])
            with self.assertRaisesRegex(ValueError, 'PDF'):
                render_evidence(root, 'paperTEST', 1, root / 'bad.png')
