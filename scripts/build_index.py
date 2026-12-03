"""Build private book and paper indexes from user-owned PDFs."""

import argparse
from contextlib import closing
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unicodedata

from library_paths import HOME


def pdf_files(sources):
    paths = set()
    for source in sources:
        path = Path(source).expanduser().resolve()
        if path.is_file() and path.suffix.casefold() == ".pdf":
            paths.add(path)
        elif path.is_dir():
            paths.update(item for item in path.rglob("*") if item.is_file() and item.suffix.casefold() == ".pdf")
        else:
            raise ValueError(f"Expected a PDF or directory: {path}")
    return sorted(paths)


def normalize(text):
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"([A-Za-z])-\s*\n\s*([a-z])", r"\1\2", text)
    return re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", text)


def book_tokens(text):
    def bigrams(match):
        word = match.group()
        return " ".join(word[i:i + 2] for i in range(len(word) - 1)) if len(word) > 1 else word

    return re.sub(r"[\u3400-\u9fff]+", bigrams, normalize(text))


def outline(reader, items):
    for item in items:
        if isinstance(item, list):
            yield from outline(reader, item)
        elif hasattr(item, "title"):
            try:
                page = reader.get_destination_page_number(item)
            except (ValueError, TypeError, KeyError):
                continue
            if page is not None and page >= 0:
                yield {"title": str(item.title), "pdf_page": page + 1}


def read_pdf(source, prefix):
    from pypdf import PdfReader

    data = source.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    with BytesIO(data) as stream:
        reader = PdfReader(stream)
        title = str((reader.metadata or {}).get("/Title") or "").strip() or source.stem
        label = reader.page_labels
        pages = []
        for number, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            pages.append({
                "pdf_page": number, "pdf_label": label[number - 1],
                "text": text, "low_text": len(text.strip()) < 25,
            })
        if not pages:
            raise ValueError(f"PDF has no pages: {source}")
        bookmarks = list(outline(reader, reader.outline))
    info = {
        "id": f"{prefix}{sha[:12]}", "title": title, "source": str(source),
        "pages": len(pages), "sha256": sha, "bookmarks": bookmarks,
    }
    return info, pages


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build_books(directory, files, category, reader=read_pdf):
    catalog, profiles = {}, []
    with closing(sqlite3.connect(directory / "library.sqlite3")) as db, db:
        db.executescript("""
            CREATE TABLE pages (
                id INTEGER PRIMARY KEY, book TEXT, pdf_page INTEGER, pdf_label TEXT,
                text TEXT, search_text TEXT, low_text INTEGER, ocr_status TEXT,
                ocr_engine TEXT, ocr_date TEXT, UNIQUE(book,pdf_page)
            );
            CREATE VIRTUAL TABLE search USING fts5(tokens, tokenize='porter unicode61');
        """)
        for path in files:
            info, pages = reader(path, "book")
            key = info["id"]
            if key in catalog:
                continue
            info.update(domain=category, extraction_errors=[],
                        low_text_pages=[page["pdf_page"] for page in pages if page["low_text"]])
            catalog[key] = info
            profiles.append({
                "id": key, "title": info["title"], "source_sha256": info["sha256"],
                "categories": [category], "summary": "", "keywords": [], "contents_pdf_pages": [],
            })
            for page in pages:
                row = db.execute(
                    "INSERT INTO pages(book,pdf_page,pdf_label,text,search_text,low_text) VALUES(?,?,?,?,?,?)",
                    (key, page["pdf_page"], page["pdf_label"], page["text"],
                     normalize(page["text"]), int(page["low_text"])),
                )
                db.execute("INSERT INTO search(rowid,tokens) VALUES(?,?)", (row.lastrowid, book_tokens(page["text"])))
    write_json(directory / "catalog.json", list(catalog.values()))
    write_json(directory / "book-profiles.json", {
        "books": profiles, "aliases": {"晶界": "grain boundary", "层错": "stacking fault"},
        "categories": {category: category},
    })
    return len(catalog)


def build_papers(directory, destination, files, category, reader=read_pdf):
    index_dir = directory / "paper-pages"
    index_dir.mkdir()
    catalog = {}
    for path in files:
        info, pages = reader(path, "paper")
        key = info["id"]
        if key in catalog:
            continue
        relative = Path("paper-pages") / f"{key}.json"
        write_json(directory / relative, pages)
        catalog[key] = {
            "id": key, "title": info["title"], "source": info["source"], "pages": info["pages"],
            "source_sha256": info["sha256"], "categories": [category], "page_unit": "pdf_page",
            "source_format": "pdf", "document_type": "pdf",
            "sections": [
                {"title": entry["title"], "pdf_start": entry["pdf_page"]} for entry in info["bookmarks"]
            ],
            "page_text_file": str(destination / relative),
        }
    write_json(directory / "papers.json", {"papers": list(catalog.values())})
    return len(catalog)


def build(books, papers, target, category):
    if target.exists():
        raise ValueError(f"Index already exists: {target}. Choose a new REFERENCE_LIBRARY_HOME for a rebuild.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".library-build-", dir=target.parent) as work:
        temporary = Path(work).resolve()
        if temporary.parent != target.parent:
            raise ValueError("The staging index must stay beside the destination.")
        book_count = build_books(temporary, books, category)
        paper_count = build_papers(temporary, target, papers, category)
        if target.exists():
            raise ValueError(f"Index already exists: {target}")
        temporary.rename(target)
    return {"index": str(target), "books": book_count, "papers": paper_count}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--books", action="append", default=[], help="book PDF or directory, repeatable")
    parser.add_argument("--papers", action="append", default=[], help="paper PDF or directory, repeatable")
    parser.add_argument("--category", default="general", help="category assigned to this batch")
    parser.add_argument("--sync", action="store_true", help="incrementally import and atomically publish a new generation")
    parser.add_argument("--prune", action="store_true", help="with --sync, remove missing sources from the active index only")
    args = parser.parse_args()
    try:
        if args.prune and not args.sync:
            raise ValueError('--prune requires --sync')
        if args.sync:
            from sync_index import sync
            result = sync(args.books, args.papers, HOME, args.category, prune=args.prune)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        books, papers = pdf_files(args.books), pdf_files(args.papers)
        if not books and not papers:
            raise ValueError("No PDFs found. Pass at least one existing PDF via --books or --papers.")
        result = build(books, papers, HOME, args.category)
    except (OSError, ValueError, ImportError, sqlite3.Error) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
