"""Cheap book selection and TOC lookup. Metadata is navigation, not answer evidence."""
import argparse
import json
import re
import sys
from library_paths import INDEX

REF = INDEX

def load(name):
    return json.loads((REF / name).read_text(encoding='utf-8'))

def words(query, aliases):
    q = query.casefold()
    expanded = [v for k, v in aliases.items() if k.casefold() in q]
    return set(re.findall(r'[a-z]{3,}|[\u3400-\u9fff]{2,}', q + ' ' + ' '.join(expanded)))

def score(text, query, aliases):
    text = text.casefold()
    return sum(1 for w in words(query, aliases) if w in text)

def run(a):
    data = load('book-profiles.json')
    cards = data['books']
    catalog = {b['id']: b for b in load('catalog.json')}
    if {b['id'] for b in cards} != set(catalog):
        raise ValueError('Book profiles and catalog IDs differ; update profiles.')
    if any(b['source_sha256'] != catalog[b['id']]['sha256'] for b in cards):
        raise ValueError('Stale book profiles; update them after reindexing.')
    if a.command == 'route':
        pool = [b for b in cards if not a.category or a.category in b['categories']]
        ranked = []
        for b in pool:
            hits = score(' '.join([b['title'], b['summary'], *b['keywords']]), a.query, data['aliases'])
            if hits or a.category:
                ranked.append((hits, b))
        ranked.sort(key=lambda pair: (-pair[0], pair[1]['id']))
        return {'candidates': [dict({k:b[k] for k in ['id','title','categories','summary']}, score=n) for n, b in ranked[:a.limit]],
                'matched': len(ranked), 'omitted': max(0, len(ranked)-a.limit),
                'categories': data['categories'],
                'note': 'Keyword routing is advisory. No match is not absence of evidence. Choose a category or use synonyms. For comparison expand limit and include all requested books.'}
    selected = [b for b in cards if b['id'] in a.book]
    if len(selected) != len(set(a.book)):
        raise ValueError('Unknown book ID')
    if a.command == 'overview':
        return [{k:b[k] for k in ['id','title','categories','summary','contents_pdf_pages']} for b in selected]
    catalog = {b['id']: b for b in load('catalog.json')}
    result = []
    for card in selected:
        b = catalog[card['id']]
        items = b['bookmarks']
        if not items:
            supplement = REF / 'toc-supplements.json'
            items = load(supplement.name).get(b['id'], []) if supplement.exists() else []
        items = list({(i['title'],i.get('pdf_page'),i.get('printed_page_unverified')):i for i in items}.values())
        if a.query:
            ranked = [(score(i['title'], a.query, data['aliases']), i) for i in items]
            items = [i for n, i in sorted(ranked, key=lambda x: -x[0]) if n]
        else:
            chapters = [i for i in items if re.match(r'^(?:Chapter\s+)?\d+\s+(?![.])|^第.+[章部分]', i['title'])]
            if chapters:
                items = chapters
        result.append({'book': b['id'], 'items': items[:a.limit], 'matched': len(items),
                       'omitted': max(0, len(items)-a.limit), 'contents_pdf_pages': card['contents_pdf_pages'],
                       'note': 'Bookmark page destinations are unverified. Read the target and confirm its heading; otherwise search heading keywords inside this book. Printed TOC page numbers are not PDF sequences.'})
    return result

def main():
    sys.stdout.reconfigure(encoding='utf-8')
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    r = sub.add_parser('route'); r.add_argument('query'); r.add_argument('--category'); r.add_argument('--limit', type=int, choices=range(1,31), default=3)
    r = sub.add_parser('overview'); r.add_argument('--book', action='append', required=True)
    r = sub.add_parser('toc'); r.add_argument('--book', action='append', required=True); r.add_argument('--query'); r.add_argument('--limit', type=int, choices=range(1,101), default=8)
    try:
        print(json.dumps(run(p.parse_args()), ensure_ascii=False, separators=(',', ':')))
    except (ValueError, OSError, KeyError) as e:
        print(json.dumps({'error': str(e)}, ensure_ascii=False)); return 2
    return 0

if __name__ == '__main__':
    sys.exit(main())
