"""Failure-injection and process-exit tests for automatic cache cleanup."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import uuid
import warnings

from test_smoke import ROOT,make_pdf
sys.path.insert(0,str(ROOT/'scripts'))
from build_index import build_books
from document_catalog import Catalog
import document_books as books


class CacheCleanupTest(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve(); self.index=self.root/'index'; self.index.mkdir()
        source=self.root/'book.pdf'; make_pdf(source,'Synthetic book',['alpha evidence','beta evidence'])
        build_books(self.index,[source],'materials')
        self.home=self.index/'.book-search'

    def build(self):return books.build_books_cache(Catalog(self.index))

    def dirty_source(self):
        with closing(sqlite3.connect(self.index/'library.sqlite3')) as db,db:
            db.execute("UPDATE pages SET text=text||' changed'")

    def active(self):
        return self.home/json.loads((self.home/'current.json').read_text(encoding='utf-8'))['generation']

    def marked(self):
        token=uuid.uuid4().hex; path=self.home/'generations'/token; path.mkdir(parents=True)
        (path/'.pending.json').write_text(json.dumps({'schema':1,'generation':token}),encoding='utf-8')
        (path/'partial.txt').write_text('unfinished',encoding='utf-8')
        return path

    def test_failed_build_cleans_only_its_new_generation(self):
        self.build(); first=self.active(); self.dirty_source(); self.build(); active=self.active()
        pointer=(self.home/'current.json').read_bytes(); self.dirty_source()
        before=set((self.home/'generations').iterdir())
        with patch.object(books,'build_cache',side_effect=ValueError('injected extraction failure')):
            with self.assertRaisesRegex(ValueError,'injected extraction failure'):self.build()
        self.assertEqual(set((self.home/'generations').iterdir()),before)
        self.assertTrue(first.is_dir() and active.is_dir())
        self.assertEqual((self.home/'current.json').read_bytes(),pointer)

    def test_interrupt_before_publication_cleans_partial_generation(self):
        with patch.object(books,'pages',side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):self.build()
        self.assertEqual(list((self.home/'generations').iterdir()),[])

    def test_pointer_publication_failure_removes_generation_and_temp_pointer(self):
        self.build(); old=self.active(); self.dirty_source()
        replace=os.replace
        def fail_pointer(source,target):
            if Path(target)==self.home/'current.json':raise PermissionError('publication denied')
            return replace(source,target)
        with patch.object(os,'replace',side_effect=fail_pointer):
            with self.assertRaisesRegex(PermissionError,'publication denied'):self.build()
        self.assertEqual(list((self.home/'generations').iterdir()),[old])
        self.assertEqual(list(self.home.glob('.pointer-*')),[])

    def test_next_build_cleans_marked_orphan_but_keeps_unknown_directory(self):
        self.build(); active=self.active(); orphan=self.marked()
        unknown=self.home/'generations'/uuid.uuid4().hex; unknown.mkdir()
        (unknown/'keep.txt').write_text('unmarked legacy data',encoding='utf-8')
        result=self.build()
        self.assertEqual(result['updated_documents'],0)
        self.assertFalse(orphan.exists())
        self.assertTrue(active.exists() and unknown.exists())

    def test_published_pending_generation_is_finalized_not_deleted(self):
        self.build(); old=self.active()
        (old/'.pending.json').write_text(json.dumps({'schema':1,'generation':old.name}),encoding='utf-8')
        self.dirty_source(); self.build()
        self.assertTrue(old.exists())
        self.assertFalse((old/'.pending.json').exists())

    def test_failed_active_marker_finalization_blocks_new_publication(self):
        self.build(); old=self.active(); marker=old/'.pending.json'
        marker.write_text(json.dumps({'schema':1,'generation':old.name}),encoding='utf-8')
        self.dirty_source(); unlink=Path.unlink
        def deny_marker(path,*args,**kwargs):
            if path==marker:raise PermissionError('active marker locked')
            return unlink(path,*args,**kwargs)
        with patch.object(Path,'unlink',deny_marker):
            with self.assertRaisesRegex(ValueError,'active.*generation'):self.build()
        self.assertEqual(self.active(),old)
        self.build(); self.assertTrue(old.exists())

    def test_interrupt_after_publication_retains_verified_generation(self):
        replace=os.replace
        def interrupt_after_replace(source,target):
            result=replace(source,target)
            if Path(target)==self.home/'current.json':raise KeyboardInterrupt
            return result
        with patch.object(os,'replace',side_effect=interrupt_after_replace):
            with self.assertRaises(KeyboardInterrupt):self.build()
        active=self.active()
        self.assertTrue((active/'paper-search.sqlite3').exists())
        self.assertEqual(self.build()['updated_documents'],0)

    def test_cleanup_rejects_a_target_outside_generation_root(self):
        import cache_lifecycle
        outside=self.root/uuid.uuid4().hex; outside.mkdir()
        sentinel=outside/'keep'; sentinel.write_text('keep')
        with self.assertRaisesRegex(ValueError,'target'):
            cache_lifecycle.remove_failed(self.home,outside)
        self.assertTrue(sentinel.exists())

    def test_live_builder_lock_blocks_cleanup_and_is_released(self):
        import cache_lifecycle
        orphan=self.marked()
        with cache_lifecycle.build_lock(self.home):
            with self.assertRaisesRegex(ValueError,'build.*running'):self.build()
            self.assertTrue(orphan.exists())
        self.build(); self.assertFalse(orphan.exists())

    def test_process_exit_releases_lock_and_next_build_recovers(self):
        token=uuid.uuid4().hex
        script='''import json,os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from cache_lifecycle import build_lock
home=Path(sys.argv[2])
with build_lock(home):
    path=home/'generations'/sys.argv[3]; path.mkdir(parents=True)
    (path/'.pending.json').write_text(json.dumps({'schema':1,'generation':path.name}))
    (path/'partial.txt').write_text('partial')
    os._exit(17)
'''
        child=subprocess.run([sys.executable,'-B','-c',script,str(ROOT/'scripts'),str(self.home),token],
                             capture_output=True,timeout=15)
        self.assertEqual(child.returncode,17,child.stderr)
        self.build(); self.assertFalse((self.home/'generations'/token).exists())

    def test_invalid_pointer_does_not_authorize_orphan_deletion(self):
        orphan=self.marked(); (self.home/'current.json').write_text('{broken',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'pointer'):self.build()
        self.assertTrue(orphan.exists())

    def test_cleanup_error_keeps_original_build_failure_and_reports_warning(self):
        import cache_lifecycle
        with (patch.object(books,'build_cache',side_effect=ValueError('original build failure')),
              patch.object(cache_lifecycle.shutil,'rmtree',side_effect=PermissionError('locked cleanup'))):
            with self.assertWarnsRegex(RuntimeWarning,'cleanup'):
                with self.assertRaisesRegex(ValueError,'original build failure'):self.build()
        self.build()
        self.assertEqual(len(list((self.home/'generations').iterdir())),1)

    def test_warning_as_error_cannot_replace_original_build_failure(self):
        import cache_lifecycle
        with (patch.object(books,'build_cache',side_effect=ValueError('original build failure')),
              patch.object(cache_lifecycle.shutil,'rmtree',side_effect=PermissionError('locked cleanup')),
              warnings.catch_warnings()):
            warnings.simplefilter('error')
            with self.assertRaisesRegex(ValueError,'original build failure'):self.build()

    def test_unreadable_pointer_never_looks_absent_to_cleanup(self):
        import cache_lifecycle
        self.build(); active=self.active(); pointer=self.home/'current.json'
        (active/'.pending.json').write_text(json.dumps({'schema':1,'generation':active.name}))
        lstat,stat_call=os.lstat,os.stat
        def deny_pointer(path,*args,**kwargs):
            if Path(path)==pointer:raise PermissionError('pointer unavailable')
            return lstat(path,*args,**kwargs)
        def deny_pointer_stat(path,*args,**kwargs):
            if Path(path)==pointer:raise PermissionError('pointer unavailable')
            return stat_call(path,*args,**kwargs)
        with (patch.object(os,'lstat',side_effect=deny_pointer),
              patch.object(os,'stat',side_effect=deny_pointer_stat)):
            with self.assertRaisesRegex(ValueError,'pointer'):
                with cache_lifecycle.build_lock(self.home):cache_lifecycle.recover_pending(self.home)
        self.assertTrue(active.is_dir())
        self.assertEqual(self.active(),active)

    def test_unreadable_active_marker_blocks_later_publication(self):
        self.build(); active=self.active(); marker=active/'.pending.json'
        marker.write_text(json.dumps({'schema':1,'generation':active.name}))
        self.dirty_source(); lstat,stat_call=os.lstat,os.stat
        def deny_marker(path,*args,**kwargs):
            if Path(path)==marker:raise PermissionError('marker unavailable')
            return lstat(path,*args,**kwargs)
        def deny_marker_stat(path,*args,**kwargs):
            if Path(path)==marker:raise PermissionError('marker unavailable')
            return stat_call(path,*args,**kwargs)
        with (patch.object(os,'lstat',side_effect=deny_marker),
              patch.object(os,'stat',side_effect=deny_marker_stat)):
            with self.assertRaisesRegex(ValueError,'active.*generation'):self.build()
        self.assertTrue(active.is_dir())
        self.assertEqual(self.active(),active)

    def run_crash_phase(self,phase):
        self.build(); active=self.active()
        script='''import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import cache_lifecycle as lifecycle
home=Path(sys.argv[2])
def crash_before_inner_marker(path):os._exit(21)
def crash_during_delete(path):
    (Path(path)/'.pending.json').unlink(missing_ok=True)
    os._exit(22)
if sys.argv[3]=='create':lifecycle.mark_pending=crash_before_inner_marker
else:lifecycle.shutil.rmtree=crash_during_delete
with lifecycle.build_lock(home):
    with lifecycle.new_generation(home) as generation:
        (generation/'partial.txt').write_text('still present')
        raise ValueError('injected build failure')
'''
        child=subprocess.run([sys.executable,'-B','-c',script,str(ROOT/'scripts'),str(self.home),phase],
                             capture_output=True,timeout=15)
        self.assertEqual(child.returncode,21 if phase=='create' else 22,child.stderr)
        self.assertEqual(len(list((self.home/'generations').iterdir())),2)
        self.build()
        self.assertEqual(list((self.home/'generations').iterdir()),[active])

    def test_process_exit_before_inner_marker_is_recoverable(self):self.run_crash_phase('create')

    def test_process_exit_during_recursive_cleanup_is_recoverable(self):self.run_crash_phase('delete')

    def test_directory_link_is_never_followed_during_cleanup(self):
        import cache_lifecycle
        orphan=self.marked(); outside=self.root/'outside'; outside.mkdir()
        sentinel=outside/'keep.txt'; sentinel.write_text('keep',encoding='utf-8')
        link=orphan/'linked'
        try:
            if os.name=='nt':
                subprocess.run(['cmd','/c','mklink','/J',str(link),str(outside)],capture_output=True,check=True)
            else:link.symlink_to(outside,target_is_directory=True)
        except (OSError,subprocess.CalledProcessError):self.skipTest('Directory links unavailable')
        try:
            with self.assertWarnsRegex(RuntimeWarning,'cleanup'):self.build()
            self.assertEqual(sentinel.read_text(encoding='utf-8'),'keep')
            self.assertTrue(orphan.exists())
        finally:
            link.rmdir() if os.name=='nt' else link.unlink()


if __name__=='__main__':unittest.main()
