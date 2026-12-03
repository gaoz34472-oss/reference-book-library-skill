"""Progressive paper metadata retrieval; never reads full text during screening."""
import argparse
import json
import re
import sys
import unicodedata
from library_paths import INDEX

REF = INDEX

def normalize(text):
    return unicodedata.normalize('NFKC', text or '').casefold()

def run(a, records):
    ids = [p['id'] for p in records]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate paper IDs; repair catalog.')
    if a.command == 'search':
        terms = re.findall(r'[a-z0-9]+|[\u3400-\u9fff]+', normalize(a.query))
        if not terms:
            raise ValueError('Provide topic keywords.')
        ranked = []
        for p in records:
            if a.category and a.category not in p['categories']:
                continue
            fields = {'title': p['title']} if a.stage == 'title' else (
                {'author_keywords': ' '.join(p.get('author_keywords', [])),
                 'curated_tags': ' '.join(p.get('curated_tags', []))}
                if a.stage == 'keywords' else ({'abstract': p['abstract']} if p.get('abstract') else {'frontmatter_excerpt_not_abstract': p.get('screening_excerpt') or ''}))
            matched = {k: sum(t in normalize(v) for t in terms) for k,v in fields.items()}
            n = sum(matched.values())
            if n:
                ranked.append((n, {'id': p['id'], 'title': p['title'], 'year': p.get('year'),
                                   'matched_fields': [k for k,v in matched.items() if v]}))
        ranked.sort(key=lambda item: (-item[0], item[1]['id']))
        return {'stage': a.stage, 'results': [p for _,p in ranked[:a.limit]],
                'matched': len(ranked), 'omitted': max(0,len(ranked)-a.limit),
                'catalog_size': len(records),
                'note': 'Metadata keyword matches are navigation only. Use synonyms; broaden title -> keywords -> abstract when needed.'}
    wanted = list(dict.fromkeys(a.paper))
    if len(wanted) > 3:
        raise ValueError('Inspect at most three papers per request.')
    by_id = {p['id']:p for p in records}
    if any(i not in by_id for i in wanted):
        raise ValueError('Unknown paper ID.')
    keys = ['id','title','authors','editors','year','document_type','categories','version','summary','summary_note','contents_pdf_pages','source_format','page_unit','page_count_note','isbn','translators','author_note','authors_status','year_status','author_keywords','curated_tags','abstract','abstract_status','abstract_provenance','metadata_pages'] if a.command == 'inspect' else ['id','title','source','source_sha256','pages','sections','figures','tables','page_text_file']
    out = [{k:by_id[i].get(k) for k in keys} for i in wanted]
    if a.command == 'sections':
        for x in out:
            sections = x.get('sections') or []
            x['sections'] = sections[:a.limit]
            x['sections_matched'] = len(sections)
            x['sections_omitted'] = max(0,len(sections)-a.limit)
    return out

def main():
    sys.stdout.reconfigure(encoding='utf-8')
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    s = sub.add_parser('search'); s.add_argument('query'); s.add_argument('--stage', choices=['title','keywords','abstract'], default='title'); s.add_argument('--category'); s.add_argument('--limit', type=int, choices=range(1,31), default=5)
    for cmd in ['inspect','sections']:
        s = sub.add_parser(cmd); s.add_argument('--paper', action='append', required=True); s.add_argument('--limit', type=int, choices=range(1,51), default=8)
    a = p.parse_args()
    try:
        records = json.loads((REF/'papers.json').read_text(encoding='utf-8'))['papers']
        print(json.dumps(run(a, records), ensure_ascii=False, separators=(',', ':')))
        return 0
    except (ValueError, KeyError, OSError) as e:
        print(json.dumps({'error':str(e)}, ensure_ascii=False)); return 2

if __name__ == '__main__':
    sys.exit(main())
