"""Persistent, scope-stable page/passage/section retrieval over a local library."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import uuid
import zlib

from library_paths import INDEX
from evidence_chunks import CHUNK_VERSION, GRANULARITIES, location, units
from retrieval_rank import TABLES, create_fts, insert_unit, memory_index, rank, selected_index
from retrieval_text import excerpt, search_text

SCHEMA = '4'


def load_catalog(index):
    raw = (Path(index) / 'papers.json').read_bytes()
    records = json.loads(raw)['papers']
    if len({item['id'] for item in records}) != len(records):
        raise ValueError('Duplicate document IDs in catalog.')
    return records, hashlib.sha256(raw).hexdigest()


def signature(record):
    # Preserve directory links so retargeting is checked against the new target.
    path = Path(record['page_text_file']).absolute()
    stat = path.stat()
    metadata = {key: record.get(key) for key in ('id','title','page_unit','source_sha256','sha256','sections')}
    metadata['_chunk_version'] = CHUNK_VERSION
    digest = hashlib.sha256(json.dumps(metadata, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
    return json.dumps([str(path), stat.st_size, stat.st_mtime_ns, digest], separators=(',', ':'))


def connect_read(path):
    return sqlite3.connect(Path(path).absolute().as_uri() + '?mode=ro', uri=True)


def cache_path(index):
    return Path(index) / 'paper-search.sqlite3'


def counts(db):
    values = dict(db.execute('SELECT granularity,count(*) FROM pages GROUP BY granularity'))
    return {'pages':values.get('page',0),'passages':values.get('passage',0),'sections':values.get('section',0)}


def build_cache(index, destination=None):
    index = Path(index).resolve()
    destination = Path(destination).resolve() if destination else cache_path(index)
    records, digest = load_catalog(index)
    signatures = {item['id']: signature(item) for item in records}
    if destination.exists():
        with closing(connect_read(destination)) as old:
            stored = dict(old.execute('SELECT key,value FROM metadata'))
            prior = dict(old.execute('SELECT id,signature FROM documents'))
            if stored.get('schema') == SCHEMA and stored.get('chunk_version') == CHUNK_VERSION and stored.get('catalog_sha256') == digest and prior == signatures:
                return {'documents':len(records), **counts(old), 'updated_documents':0,'cache':str(destination),'status':'ready'}
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name('.search-' + uuid.uuid4().hex[:12] + '.sqlite3')
    updated = 0
    try:
        with closing(sqlite3.connect(temporary)) as db:
            if destination.exists():
                with closing(connect_read(destination)) as old:
                    version = dict(old.execute('SELECT key,value FROM metadata')).get('schema')
                    if version == SCHEMA:
                        old.backup(db)
                    elif version not in ('1','2','3'):
                        raise ValueError('Unsupported search cache version; choose a new cache destination.')
            db.executescript('''
                CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT);
                CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY,signature TEXT,local_index BLOB);
                CREATE TABLE IF NOT EXISTS pages(id INTEGER PRIMARY KEY,document TEXT,granularity TEXT,
                    number INTEGER,ordinal INTEGER,location TEXT,original TEXT);
                CREATE INDEX IF NOT EXISTS pages_document ON pages(document);
            ''')
            create_fts(db)
            prior = dict(db.execute('SELECT id,signature FROM documents'))
            with db:
                changed = {key for key, value in signatures.items() if value != prior.get(key)}
                for key in sorted((set(prior) - set(signatures)) | changed):
                    for table in TABLES.values():
                        db.execute(f'DELETE FROM {table} WHERE rowid IN (SELECT id FROM pages WHERE document=?)', (key,))
                    db.execute('DELETE FROM pages WHERE document=?',(key,))
                    db.execute('DELETE FROM documents WHERE id=?',(key,))
                for record in records:
                    if record['id'] not in changed:
                        continue
                    pages = json.loads(Path(record['page_text_file']).read_text(encoding='utf-8'))
                    with closing(memory_index()) as local:
                        for kind in GRANULARITIES:
                            for unit in units(record, pages, kind):
                                info, text = unit['location'], unit['text']
                                row = db.execute('INSERT INTO pages(document,granularity,number,ordinal,location,original) VALUES(?,?,?,?,?,?)',
                                    (record['id'],kind,unit['number'],unit['ordinal'],json.dumps(info,ensure_ascii=False),text))
                                normalized = search_text(text)
                                db.execute(f'INSERT INTO {TABLES[kind]}(rowid,body) VALUES(?,?)',(row.lastrowid,normalized))
                                insert_unit(local,row.lastrowid,kind,normalized,record['id'],unit['number'],unit['ordinal'],normalized=True)
                        local.commit()
                        blob = zlib.compress(local.serialize(),level=1) if hasattr(local,'serialize') else None
                    if signature(record) != signatures[record['id']]:
                        raise ValueError('Page text changed during cache creation; retry.')
                    db.execute('INSERT INTO documents VALUES(?,?,?)',(record['id'],signatures[record['id']],blob))
                    updated += 1
                db.executemany('INSERT OR REPLACE INTO metadata VALUES(?,?)',
                               [('schema',SCHEMA),('chunk_version',CHUNK_VERSION),('catalog_sha256',digest)])
            if load_catalog(index)[1] != digest or any(signature(record) != signatures[record['id']] for record in records):
                raise ValueError('Library changed during cache creation; retry.')
            totals = counts(db)
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise ValueError('Search cache integrity check failed.')
        os.replace(temporary,destination)
    finally:
        temporary.unlink(missing_ok=True)
    return {'documents':len(records),**totals,'updated_documents':updated,'cache':str(destination),'status':'ready'}


def validate_cache(db, records=None, digest=None, selected=None, index=None):
    """Hash catalog bytes, but do not parse the large catalog on the query path."""
    meta = dict(db.execute('SELECT key,value FROM metadata'))
    if meta.get('schema') != SCHEMA or meta.get('chunk_version') != CHUNK_VERSION:
        raise ValueError('Search cache is stale. Run paper_search_index.py build.')
    if digest is None:
        with (Path(index) / 'papers.json').open('rb') as stream:
            digest = hashlib.file_digest(stream,'sha256').hexdigest()
    if meta.get('catalog_sha256') != digest:
        raise ValueError('Search cache is stale. Run paper_search_index.py build.')
    if selected is None:
        stored = db.execute('SELECT id,signature FROM documents').fetchall()
    else:
        identifiers = sorted(set(selected))
        if not identifiers or len(identifiers) > 5:
            raise ValueError('Select one to five documents.')
        stored = db.execute('SELECT id,signature FROM documents WHERE id IN (' + ','.join('?' for _ in identifiers) + ')', identifiers).fetchall()
        if len(stored) != len(identifiers):
            raise ValueError('Unknown document ID.')
    for _, saved in stored:
        path, size, modified, _ = json.loads(saved)
        try:
            current = os.stat(path)
        except OSError:
            raise ValueError('Search cache is stale: page index unavailable. Restore it and rebuild.') from None
        if (current.st_size,current.st_mtime_ns) != (size,modified):
            raise ValueError('Search cache is stale. Run paper_search_index.py build.')


def result_item(info, text, clauses):
    result = {**info,'excerpt':excerpt(text,clauses)}
    if info['granularity'] != 'page':
        result['text'] = text
    return result


def search_cache(index, clauses, selected, limit, granularity='page'):
    if not 1 <= limit <= 30 or granularity not in GRANULARITIES:
        raise ValueError('Use limit 1..30 and page, passage or section granularity.')
    if not cache_path(index).exists():
        raise ValueError('Build the full-text cache first: paper_search_index.py build')
    with closing(connect_read(cache_path(index))) as db:
        validate_cache(db, selected=selected,index=index)
        if selected is None:
            mode, count, rowids = rank(db,clauses,limit,granularity,'pages')
        else:
            with closing(selected_index(db, sorted(set(selected)),granularity)) as local:
                mode, count, rowids = rank(local,clauses,limit,granularity)
        results = []
        for rowid in rowids:
            info,text = db.execute('SELECT location,original FROM pages WHERE id=?',(rowid,)).fetchone()
            results.append(result_item(json.loads(info),text,clauses))
    return {'match_mode':mode,'matched':count,'results':results,'granularity':granularity,
            'ranking_scope':'catalog' if selected is None else 'selected_documents',
            'section_note':'Section windows require explicit PDF page boundaries; absence is not evidence absence.' if granularity == 'section' else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['build','status'])
    parser.add_argument('--output',type=Path,help='build a separate cache destination')
    args = parser.parse_args()
    try:
        if args.command == 'build':
            result = build_cache(INDEX,args.output)
        else:
            with closing(connect_read(cache_path(INDEX))) as db:
                validate_cache(db,index=INDEX)
                result = {'status':'ready','documents':db.execute('SELECT count(*) FROM documents').fetchone()[0],**counts(db)}
        print(json.dumps(result,ensure_ascii=False))
        return 0
    except (ValueError,OSError,KeyError,sqlite3.Error) as error:
        print(json.dumps({'error':str(error)},ensure_ascii=False)); return 2


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8'); sys.exit(main())
