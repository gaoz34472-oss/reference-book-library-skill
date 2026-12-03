"""Atomic derived cache for original book text; curated source stores stay read-only."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import uuid

from paper_search_index import build_cache, cache_path, connect_read, counts, validate_cache
from cache_lifecycle import build_lock,new_generation,recover_pending

BOOK_CACHE_VERSION=1


def source_signature(index):
    index=Path(index)
    files={}
    for name in ('catalog.json','toc-supplements.json'):
        path=index/name
        files[name]=hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
    path=index/'library.sqlite3'
    stat=path.stat()
    files['sqlite']=[str(path.absolute()),stat.st_size,stat.st_mtime_ns]
    # A live WAL changes independently of the main SQLite file.
    for suffix in ('-wal','-journal'):
        journal=Path(str(path)+suffix)
        info=journal.stat() if journal.exists() else None
        files[suffix]=[info.st_size,info.st_mtime_ns] if info else None
    return {'version':BOOK_CACHE_VERSION,'files':files}


def pages(index,identifier):
    with closing(connect_read(Path(index)/'library.sqlite3')) as db:
        db.row_factory=sqlite3.Row
        return [dict(row) for row in db.execute(
            'SELECT pdf_page,pdf_label,text,low_text,ocr_status,ocr_engine FROM pages WHERE book=? ORDER BY pdf_page',
            (identifier,))]


def cache_home(index,home=None):
    return Path(home) if home is not None else Path(index)/'.book-search'


def active_cache(index,home=None):
    home=cache_home(index,home)
    pointer=home/'current.json'
    if not pointer.exists():
        raise ValueError('Build the original-book cache first: documents.py index')
    token=json.loads(pointer.read_text(encoding='utf-8'))['generation']
    path=(home/token).resolve()
    if path.parent!=(home/'generations').resolve() or not path.is_dir():
        raise ValueError('Invalid original-book cache pointer; rebuild with documents.py index.')
    saved=json.loads((path/'source.json').read_text(encoding='utf-8'))
    if saved!=source_signature(index):
        raise ValueError('Original-book cache is stale. Run documents.py index.')
    return path


def build_books_cache(catalog,home=None):
    home=cache_home(catalog.index,home).absolute()
    with build_lock(home):
        recover_pending(home)
        return build_locked(catalog,home)


def build_locked(catalog,home):
    for name,expected in catalog.book_snapshot.items():
        path=catalog.index/name
        actual=hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        if actual!=expected:
            raise ValueError('Book catalog changed after loading; reload before building its cache.')
    records=[record for record in catalog.records if record['collection']=='legacy_books']
    if not records:
        return {'documents':0,'status':'not_needed'}
    home=cache_home(catalog.index,home).absolute()
    try:
        active=active_cache(catalog.index,home)
        with closing(connect_read(cache_path(active))) as db:
            validate_cache(db,index=active)
            return {'documents':len(records),**counts(db),'updated_documents':0,'cache':str(cache_path(active)),'status':'ready'}
    except (ValueError,OSError,KeyError,sqlite3.Error):
        active=None
    before=source_signature(catalog.index)
    if any(before['files'][name]!=expected for name,expected in catalog.book_snapshot.items()):
        raise ValueError('Book catalog changed before cache construction; reload and retry.')
    with new_generation(home) as generation:
        stored=[]
        for record in records:
            text=pages(catalog.index,record['id'])
            if len(text)!=record['pages']:
                raise ValueError('Original book index has missing pages; repair it before building the cache.')
            # IDs are metadata; use a generated filename instead of interpreting them as a path.
            path=generation/(uuid.uuid4().hex+'.json')
            path.write_text(json.dumps(text,ensure_ascii=False),encoding='utf-8')
            stored.append({**record,'page_text_file':str(path)})
        (generation/'papers.json').write_text(json.dumps({'papers':stored},ensure_ascii=False),encoding='utf-8')
        (generation/'source.json').write_text(json.dumps(before),encoding='utf-8')
        result=build_cache(generation)
        if source_signature(catalog.index)!=before:
            raise ValueError('Original book index changed while building; retry. Previous cache is retained.')
        temporary=generation/'.pointer.json'
        temporary.write_text(json.dumps({'generation':str(generation.relative_to(home))}),encoding='utf-8')
        os.replace(temporary,home/'current.json')
    return result
