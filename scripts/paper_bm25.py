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
            " ".join(WORD.findall(normalize(phrase))) for phrase in group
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
                yield {
                    "paper": paper["id"],
                    "title": paper["title"],
                    "page_unit": unit,
                    "pdf_page": item.get("pdf_page"),
                    "content_unit": item.get("content_unit"),
                    "locator": item.get("locator"),
                    "ocr_status": item.get("ocr_status"),
                    "low_text": item.get("low_text"),
                }, text


def ranked_pages(papers, clauses, limit):
    locations = [None]
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE evidence USING fts5(body)")
        for location, text in page_rows(papers):
            rowid = len(locations)
            db.execute("INSERT INTO evidence(rowid, body) VALUES (?, ?)", (rowid, text))
            locations.append(location)
        match_mode = "all_groups"
        query = " AND ".join(clauses)
        matched = db.execute("SELECT count(*) FROM evidence WHERE evidence MATCH ?", (query,)).fetchone()[0]
        if not matched and len(clauses) > 1:
            match_mode = "any_group"
            query = " OR ".join(clauses)
            matched = db.execute("SELECT count(*) FROM evidence WHERE evidence MATCH ?", (query,)).fetchone()[0]
        hits = db.execute(
            "SELECT rowid, snippet(evidence, 0, '', '', ' … ', 48) "
            "FROM evidence WHERE evidence MATCH ? ORDER BY bm25(evidence), rowid LIMIT ?",
            (query, limit),
        )
        results = [
            {**locations[rowid], "excerpt": " ".join(snippet.split())[:360]}
            for rowid, snippet in hits
        ]
    return match_mode, matched, results


def search(query, paper_ids, limit):
    ids = list(dict.fromkeys(paper_ids))
    if len(ids) > 5:
        raise ValueError("Search at most five selected documents.")
    catalog = {paper["id"]: paper for paper in load_json(INDEX / "papers.json")["papers"]}
    unknown = [paper_id for paper_id in ids if paper_id not in catalog]
    if unknown:
        raise ValueError("Unknown document ID: " + ", ".join(unknown))
    terms, groups = expand(query)
    clauses = make_clauses(groups)
    match_mode, matched, results = "unmapped_query", 0, []
    if clauses:
        match_mode, matched, results = ranked_pages([catalog[paper_id] for paper_id in ids], clauses, limit)
    return {
        **terms, "match_mode": match_mode, "matched": matched, "omitted": matched - len(results),
        "results": results,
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
    pages.add_argument("--paper", action="append", required=True)
    pages.add_argument("--limit", type=int, choices=range(1, 21), default=4)
    args = parser.parse_args()
    try:
        if args.command == "terms":
            output, _ = expand(args.query)
        else:
            output = search(args.query, args.paper, args.limit)
    except (ValueError, KeyError, OSError, sqlite3.Error) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        return 2
    print(json.dumps(output, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
