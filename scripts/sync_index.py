"""Content-cached PDF imports with immutable, recoverable index generations."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import uuid

from build_index import build_books, build_papers, pdf_files, read_pdf, write_json
from library_paths import resolve_index


def file_hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def atomic_json(path, value):
    temporary = path.with_name('.tmp-' + uuid.uuid4().hex[:12])
    try:
        write_json(temporary, value)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def legacy_records(active):
    records = []
    for name, kind in [('catalog.json', 'book'), ('papers.json', 'paper')]:
        path = active / name
        if path.exists():
            value = json.loads(path.read_text(encoding='utf-8'))
            records.extend((kind, item) for item in (value['papers'] if kind == 'paper' else value))
    return records


def seed_cache(active, cache, records):
    """Reuse v1 extracted pages; only portable PDF indexes may be synchronized."""
    for kind, record in records:
        if record.get('page_unit', 'pdf_page') != 'pdf_page' or record.get('alternate_sources'):
            raise ValueError('Use the persistent search sidecar for curated/ebook catalogs; do not sync them.')
        sha = record.get('source_sha256') or record.get('sha256')
        if not sha:
            raise ValueError('Cannot upgrade a catalog without source SHA-256 records.')
        destination = cache / (sha + '.json')
        if destination.exists():
            continue
        if kind == 'paper':
            pages = json.loads(Path(record['page_text_file']).read_text(encoding='utf-8'))
        else:
            with closing(sqlite3.connect((active / 'library.sqlite3').as_uri() + '?mode=ro', uri=True)) as db:
                db.row_factory = sqlite3.Row
                pages = [dict(row) for row in db.execute(
                    'SELECT pdf_page,pdf_label,text,low_text,ocr_status,ocr_engine FROM pages WHERE book=? ORDER BY pdf_page',
                    (record['id'],))]
        info = {'id': record['id'], 'title': record['title'], 'source': record['source'],
                'pages': len(pages), 'sha256': sha,
                'bookmarks': record.get('bookmarks') or [
                    {'title': entry['title'], 'pdf_page': entry['pdf_start']}
                    for entry in record.get('sections', []) if entry.get('pdf_start')]}
        atomic_json(destination, {'info': info, 'pages': pages})


def sync(books, papers, target, category, prune=False):
    """Rescan remembered inputs, parse only changed content, publish on complete success."""
    target = Path(target).resolve()
    target.mkdir(parents=True, exist_ok=True)
    lock = target / '.sync.lock'
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise ValueError('An index sync is locked. Check the recorded PID; remove .sync.lock only after that process has stopped.') from None
    try:
        with os.fdopen(descriptor, 'w') as stream:
            stream.write(str(os.getpid()))
        return _sync(books, papers, target, category, prune)
    finally:
        lock.unlink(missing_ok=True)


def _sync(books, papers, target, category, prune):
    active = resolve_index(target)
    records = legacy_records(active)
    cache = target / '.extraction-cache-v1'
    cache.mkdir(exist_ok=True)
    seed_cache(active, cache, records)
    manifest_path = active / 'import-manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {
        'inputs': [], 'files': [{'kind': kind, 'path': item['source'],
                               'sha256': item.get('source_sha256') or item.get('sha256')}
                              for kind, item in records]}
    inputs = {(item['kind'], item['path']): item for item in manifest['inputs']}
    for kind, sources in [('book', books), ('paper', papers)]:
        for source in sources:
            path = Path(source).expanduser().resolve()
            if not path.exists():
                raise ValueError(f'Input does not exist: {path}')
            inputs[kind, str(path)] = {'kind': kind, 'path': str(path), 'directory': path.is_dir()}
    old_files = {(item['kind'], item['path']): item for item in manifest['files']}
    candidates = set(old_files)
    for (kind, name), item in inputs.items():
        path = Path(name)
        if not path.exists():
            # A missing mounted directory must not silently prune its whole collection.
            if item['directory']:
                raise ValueError(f'Input directory is unavailable: {path}')
            continue
        candidates.update((kind, str(path)) for path in pdf_files([path]))
    if not candidates and not manifest_path.exists():
        raise ValueError('No PDF inputs. Pass --books or --papers on the first sync.')
    files, parsed, missing, extracted = [], {}, [], 0
    for kind, name in sorted(candidates, key=lambda item: (item[0], not Path(item[1]).exists(), item[1])):
        path = Path(name)
        if not path.exists():
            missing.append(name)
            if prune:
                continue
            sha = old_files[kind, name]['sha256']
        else:
            sha = file_hash(path)
        cache_path = cache / (sha + '.json')
        if not cache_path.exists():
            info, pages = read_pdf(path, kind)
            if info['sha256'] != sha:
                raise ValueError('Source changed during extraction; retry the sync.')
            cached = {'info': info, 'pages': pages}
            atomic_json(cache_path, cached)
            extracted += 1
        parsed[kind, name] = cache_path, sha
        files.append({'kind': kind, 'path': name, 'sha256': sha})
    new_manifest = {'version': 1, 'inputs': list(inputs.values()), 'files': files}
    if manifest_path.exists() and new_manifest == manifest:
        return {'index': str(active), 'books': sum(kind == 'book' for kind, _ in records),
                'papers': sum(kind == 'paper' for kind, _ in records), 'extracted': 0,
                'reused': len(files), 'missing_sources': missing, 'pruned': 0}
    generations = target / '.generations'
    generations.mkdir(exist_ok=True)
    generation = generations / uuid.uuid4().hex
    generation.mkdir()

    old_ids = {(kind, item.get('source_sha256') or item.get('sha256')): item['id'] for kind, item in records}

    def cached_reader(path, kind):
        cache_path, sha = parsed[kind, str(path)]
        cached = json.loads(cache_path.read_text(encoding='utf-8'))
        info = {**cached['info'], 'source': str(path), 'id': old_ids.get((kind, sha), kind + sha[:12])}
        return info, cached['pages']

    book_count = build_books(generation, [Path(f['path']) for f in files if f['kind'] == 'book'], category, cached_reader)
    paper_count = build_papers(generation, generation, [Path(f['path']) for f in files if f['kind'] == 'paper'], category, cached_reader)
    # Preserve curated metadata of unchanged records and book navigation cards.
    for filename, kind in [('catalog.json', 'book'), ('papers.json', 'paper')]:
        path = generation / filename
        data = json.loads(path.read_text(encoding='utf-8'))
        items = data['papers'] if kind == 'paper' else data
        prior = {item['id']: item for k, item in records if k == kind}
        for index, item in enumerate(items):
            if item['id'] in prior:
                items[index] = {**item, **prior[item['id']], 'source': item['source']}
                if kind == 'paper':
                    items[index]['page_text_file'] = item['page_text_file']
        write_json(path, data)
    old_profiles = active / 'book-profiles.json'
    if old_profiles.exists():
        old = json.loads(old_profiles.read_text(encoding='utf-8'))
        current = json.loads((generation / 'book-profiles.json').read_text(encoding='utf-8'))
        prior = {item['id']: item for item in old['books']}
        current['books'] = [prior.get(item['id'], item) for item in current['books']]
        current['aliases'].update(old.get('aliases', {}))
        current['categories'].update(old.get('categories', {}))
        write_json(generation / 'book-profiles.json', current)
    write_json(generation / 'import-manifest.json', new_manifest)
    atomic_json(target / 'current.json', {'generation': str(generation.relative_to(target)).replace('\\', '/')})
    return {'index': str(generation), 'books': book_count, 'papers': paper_count,
            'extracted': extracted, 'reused': len(files) - extracted, 'missing_sources': missing,
            'pruned': len(missing) if prune else 0}
