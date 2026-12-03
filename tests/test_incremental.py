"""Incremental import contracts on synthetic PDFs."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_smoke import ROOT, make_pdf
sys.path.insert(0, str(ROOT / 'scripts'))
from build_index import build
from library_paths import resolve_index
from sync_index import sync


class IncrementalTest(unittest.TestCase):
    def test_reuse_add_change_prune_and_rollback(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'pdfs'; source.mkdir()
            first = source / 'one.pdf'
            make_pdf(first, 'Synthetic One', ['First evidence page.'])
            home = root / 'index'
            built = sync([], [source], home, 'general')
            self.assertEqual(built['extracted'], 1)
            previous = resolve_index(home)
            with patch('sync_index.read_pdf', side_effect=AssertionError('must reuse')):
                again = sync([], [], home, 'general')
            self.assertEqual(again['extracted'], 0)
            self.assertEqual(resolve_index(home), previous)
            second = source / 'two.pdf'
            make_pdf(second, 'Synthetic Two', ['Second evidence page.'])
            added = sync([], [], home, 'general')
            self.assertEqual((added['papers'], added['extracted']), (2, 1))
            make_pdf(first, 'Synthetic Revised', ['Changed scientific text.'])
            changed = sync([], [], home, 'general')
            self.assertEqual((changed['papers'], changed['extracted']), (2, 1))
            second.unlink()
            kept = sync([], [], home, 'general')
            self.assertEqual(kept['papers'], 2)
            pruned = sync([], [], home, 'general', prune=True)
            self.assertEqual(pruned['papers'], 1)
            active = resolve_index(home)
            (source / 'bad.pdf').write_bytes(b'not a PDF')
            with self.assertRaises(Exception):
                sync([], [], home, 'general')
            self.assertEqual(resolve_index(home), active)
            self.assertTrue(previous.is_dir())

    def test_upgrade_legacy_and_reuse_book(self):
        with TemporaryDirectory() as directory:
            root = Path(directory); home = root / 'index'
            book = root / 'book.pdf'; paper = root / 'paper.pdf'
            make_pdf(book, 'Synthetic Handbook', ['Chapter on thermal expansion.'])
            make_pdf(paper, 'Synthetic Study', ['A study of thermal expansion.'])
            build([book], [paper], home, 'general')
            old_catalog = (home / 'papers.json').read_bytes()
            with patch('sync_index.read_pdf', side_effect=AssertionError('legacy text should be reused')):
                result = sync([], [], home, 'general')
            self.assertEqual((result['books'], result['papers'], result['extracted']), (1, 1, 0))
            self.assertEqual((home / 'papers.json').read_bytes(), old_catalog)
            self.assertNotEqual(resolve_index(home), home)

    def test_pointer_rejects_escape(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'current.json').write_text(json.dumps({'generation':'../elsewhere'}))
            with self.assertRaises(ValueError):
                resolve_index(root)

    def test_duplicate_move_and_missing_root(self):
        with TemporaryDirectory() as directory:
            root = Path(directory); inputs = root / 'pdfs'; inputs.mkdir()
            first = inputs / 'a.pdf'; second = inputs / 'z.pdf'; home = root / 'index'
            make_pdf(first, 'Synthetic Duplicate', ['Stable content.'])
            sync([], [inputs], home, 'general')
            second.write_bytes(first.read_bytes()); first.unlink()
            with patch('sync_index.read_pdf', side_effect=AssertionError('must reuse moved content')):
                result = sync([], [], home, 'general')
            self.assertEqual(result['papers'], 1)
            record = json.loads((resolve_index(home) / 'papers.json').read_text())['papers'][0]
            self.assertEqual(Path(record['source']), second.resolve())
            old = resolve_index(home)
            inputs.rename(root / 'moved')
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                sync([], [], home, 'general', prune=True)
            self.assertEqual(resolve_index(home), old)

    def test_empty_collection_remains_syncable(self):
        with TemporaryDirectory() as directory:
            root = Path(directory); inputs = root / 'pdfs'; inputs.mkdir()
            pdf = inputs / 'last.pdf'; home = root / 'index'
            make_pdf(pdf, 'Last fixture', ['Some text.'])
            sync([], [inputs], home, 'general')
            pdf.unlink()
            self.assertEqual(sync([], [], home, 'general', prune=True)['papers'], 0)
            self.assertEqual(sync([], [], home, 'general')['papers'], 0)
