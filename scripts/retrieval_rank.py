"""One SQLite BM25 scoring implementation for both stored and legacy scopes."""
from contextlib import closing
import sqlite3
import zlib

from retrieval_text import search_text

TABLES = {'page':'evidence', 'passage':'passage_evidence', 'section':'section_evidence'}


def create_fts(db):
    for table in TABLES.values():
        db.execute(f'CREATE VIRTUAL TABLE IF NOT EXISTS {table} USING fts5(body)')


def memory_index():
    db = sqlite3.connect(':memory:')
    db.execute('CREATE TABLE ordering(id INTEGER PRIMARY KEY,document TEXT,number INTEGER,ordinal INTEGER)')
    create_fts(db)
    return db


def insert_unit(db, rowid, kind, text, document, number, ordinal, normalized=False):
    db.execute('INSERT INTO ordering VALUES(?,?,?,?)', (rowid, document, number, ordinal))
    db.execute(f'INSERT INTO {TABLES[kind]}(rowid,body) VALUES(?,?)', (rowid, text if normalized else search_text(text)))


def rank(db, clauses, limit, granularity, ordering='ordering', *, documents=None, relax=True):
    if granularity not in TABLES or ordering not in ('ordering', 'pages'):
        raise ValueError('Invalid retrieval granularity or ordering table.')
    if not clauses:
        return 'unmapped_query', 0, []
    table = TABLES[granularity]
    selected=sorted(set(documents)) if documents is not None else None
    if selected==[]:
        return 'all_groups',0,[]
    suffix=''
    if selected is not None:
        suffix=' AND p.document IN ('+','.join('?' for _ in selected)+')'
    joined=f'FROM {table} JOIN {ordering} p ON p.id={table}.rowid WHERE {table} MATCH ?'+suffix
    mode, query = 'all_groups', ' AND '.join(clauses)
    count = db.execute('SELECT count(*) '+joined, [query,*(selected or [])]).fetchone()[0]
    if relax and not count and len(clauses) > 1:
        mode, query = 'any_group', ' OR '.join(clauses)
        count = db.execute('SELECT count(*) '+joined, [query,*(selected or [])]).fetchone()[0]
    rows = db.execute('SELECT p.id '+joined+f' ORDER BY bm25({table}),p.document,p.number,p.ordinal LIMIT ?',
                      [query,*(selected or []),limit])
    return mode, count, [row[0] for row in rows]


def selected_index(db, selected, granularity):
    """Restore stored indexes; concatenate postings before scoring a multi-document scope."""
    table = TABLES[granularity]
    merged = memory_index()
    try:
        for identifier in sorted(set(selected)):
            blob = db.execute('SELECT local_index FROM documents WHERE id=?', (identifier,)).fetchone()[0]
            local, rows = None, None
            if blob is not None and hasattr(merged, 'deserialize'):
                try:
                    local = sqlite3.connect(':memory:')
                    local.deserialize(zlib.decompress(blob))
                    statement = f'SELECT o.id,o.document,o.number,o.ordinal,e.body FROM ordering o JOIN {table} e ON e.rowid=o.id'
                    rows = local.execute(statement + (' LIMIT 1' if len(selected) == 1 else '')).fetchall()
                except (zlib.error,sqlite3.Error):
                    if local is not None:
                        local.close()
                    local = None
            if local is not None:
                if len(selected) == 1:
                    merged.close()
                    return local
                with closing(local):
                    for rowid, document, number, ordinal, body in rows:
                        insert_unit(merged,rowid,granularity,body,document,number,ordinal,normalized=True)
            else:
                # The saved image is an acceleration cache; the outer index remains authoritative.
                for rowid, number, ordinal, body in db.execute(
                        f'SELECT p.id,p.number,p.ordinal,e.body FROM pages p JOIN {table} e ON e.rowid=p.id WHERE p.document=?', (identifier,)):
                    insert_unit(merged,rowid,granularity,body,identifier,number,ordinal,normalized=True)
        return merged
    except Exception:
        merged.close()
        raise
