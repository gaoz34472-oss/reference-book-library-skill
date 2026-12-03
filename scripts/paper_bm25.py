"""Expand bilingual search terms and rank selected documents by page with SQLite BM25."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys
import unicodedata

from library_paths import INDEX, RESOURCES
from paper_search_index import cache_path, excerpt, location, search_cache, search_text
from paper_search_index import result_item
from evidence_chunks import GRANULARITIES, units
from retrieval_rank import memory_index, insert_unit, rank

WORD = re.compile(r"[a-z0-9]+")


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", text)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def expand(query):
    aliases = {
        normalize(chinese): item["en"]
        for item in load_json(RESOURCES / "search-aliases.json")
        for chinese in item["zh"]
    }
    query = normalize(query)
    pattern = re.compile("|".join(re.escape(term) for term in sorted(aliases, key=len, reverse=True)))
    matched = list(dict.fromkeys(pattern.findall(query))) if aliases else []
    explicit = list(dict.fromkeys(WORD.findall(query)))
    groups = [tuple(aliases[term]) for term in matched] + [(word,) for word in explicit]
    if not groups:
        groups = [(term,) for term in re.findall(r'[\u3400-\u9fff]+', query)]
    groups = list(dict.fromkeys(groups))
    lookup = list(dict.fromkeys(term for group in groups for term in group))
    return {
        "aliases": [{"zh": term, "en": aliases[term]} for term in matched],
        "english_keywords": explicit,
        "lookup_terms": lookup,
    }, groups


def make_clauses(groups):
    clauses = []
    for group in groups:
        phrases = list(dict.fromkeys(
            search_text(phrase) for phrase in group
        ))
        quoted = [f'"{phrase}"' for phrase in phrases if phrase]
        if quoted:
            clauses.append("(" + " OR ".join(quoted) + ")" if len(quoted) > 1 else quoted[0])
    return list(dict.fromkeys(clauses))


def page_rows(papers):
    for paper in papers:
        unit = paper.get("page_unit", "pdf_page")
        for item in load_json(Path(paper["page_text_file"])):
            text = item["text"]
            if text.strip():
                yield location(paper, item), text


def ranked_pages(papers, clauses, limit, granularity='page'):
    stored = {}
    with closing(memory_index()) as db:
        for paper in sorted(papers,key=lambda item:item['id']):
            pages = load_json(Path(paper['page_text_file']))
            for unit in units(paper,pages,granularity):
                rowid = len(stored) + 1
                stored[rowid] = unit
                insert_unit(db,rowid,granularity,unit['text'],paper['id'],unit['number'],unit['ordinal'])
        mode,count,rowids = rank(db,clauses,limit,granularity)
    return mode,count,[result_item(stored[rowid]['location'],stored[rowid]['text'],clauses) for rowid in rowids]


def search(query, paper_ids, limit, all_documents=False, granularity='page'):
    ids = list(dict.fromkeys(paper_ids))
    if len(ids) > 5:
        raise ValueError("Search at most five selected documents.")
    terms, groups = expand(query)
    clauses = make_clauses(groups)
    if all_documents or cache_path(INDEX).exists():
        if all_documents and ids:
            raise ValueError('Choose selected documents or --all, not both.')
        result = search_cache(INDEX, clauses, None if all_documents else ids, limit,granularity)
        return {**terms, **result, 'omitted': result['matched'] - len(result['results']),
                'backend': 'persistent_fts5', 'scope': 'all' if all_documents else ids,
                'note': 'Read the source pages before citing. Scores rank matches; they are not confidence.'}
    catalog = {paper['id']:paper for paper in load_json(INDEX / 'papers.json')['papers']}
    if not ids or any(identifier not in catalog for identifier in ids):
        raise ValueError('Select known document IDs.')
    match_mode, matched, results = "unmapped_query", 0, []
    if clauses:
        match_mode, matched, results = ranked_pages([catalog[paper_id] for paper_id in ids], clauses, limit,granularity)
    return {
        **terms, "match_mode": match_mode, "matched": matched, "omitted": matched - len(results),
        "results": results, 'granularity':granularity, 'ranking_scope':'selected_documents',
        "note": "Snippets locate evidence. Read the source unit; inspect formulas and tables on the original page.",
    }


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    terms = commands.add_parser("terms", help="show English terms for catalog keyword searches")
    terms.add_argument("query")
    pages = commands.add_parser("search", help="rank pages in selected indexed documents")
    pages.add_argument("query")
    scope = pages.add_mutually_exclusive_group(required=True)
    scope.add_argument("--paper", action="append", default=[])
    scope.add_argument("--all", action="store_true", help="search the full catalog using a prebuilt persistent index")
    pages.add_argument("--limit", type=int, choices=range(1, 21), default=4)
    pages.add_argument('--granularity',choices=GRANULARITIES,default='page')
    args = parser.parse_args()
    try:
        if args.command == "terms":
            output, _ = expand(args.query)
        else:
            output = search(args.query, args.paper, args.limit, args.all,args.granularity)
    except (ValueError, KeyError, OSError, sqlite3.Error) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        return 2
    print(json.dumps(output, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
