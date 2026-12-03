# Reference Book Library Skill

[简体中文](README.md#chinese) | [Bilingual overview](README.md)

A local PDF library skill for Codex. Find a book or paper, locate the relevant evidence pages, and verify citations against the original PDF. Book search uses SQLite FTS5 and bookmarks. Paper search supports staged metadata lookup, Chinese-to-English term mapping, and BM25 page ranking.

## Features

- One entry for books, papers and other cataloged materials, with existing IDs and commands preserved.
- Incremental PDF imports, persistent full-text caches, and page, passage and section-window retrieval.
- BM25 ranking over a fixed selected-document scope, with source pages and exact text spans.
- Source-version verification for evidence reads, with distinct PDF, ebook and alternate-edition locations.
- Automatic cleanup of marked, unpublished book-search caches after failed builds, while retaining published generations.
- Optional LangChain + DeepSeek examples for fixed RAG, agentic RAG and offline retrieval evaluation.

This repository ships code, a general search glossary and synthetic fixture generators. Build your own local index; keep source documents, extracted text, API keys and personal run records locally. See the [changelog](CHANGELOG.md) for this update.

## Install

1. Clone or download this repository with its `SKILL.md`, `scripts/`, `references/`, and `agents/` directories.
2. To use it as a Codex skill, place the repository under `~/.codex/skills/reference-book-library`, or under the `skills/` directory in your configured `CODEX_HOME`. The command-line tools also work from a standalone checkout.
3. Create a virtual environment with Python 3.11 or newer and SQLite FTS5, then install the indexing dependency.

```sh
python -m pip install -r requirements.txt
```

Install `pypdfium2` and `Pillow` if you plan to render book pages. Indexing and retrieval run locally without a model API key.

## Index your own PDFs

`--books` and `--papers` accept individual PDF files or directories and can be repeated. Provide at least one input. Source documents stay in their original locations.

```sh
python scripts/build_index.py --books "/path/to/books" --papers "/path/to/papers" --category materials
```

The default index directory is `.library/` in the project. To use a different directory, set `REFERENCE_LIBRARY_HOME` to its absolute path for both indexing and search. If you use the Codex desktop app, launch it with that environment variable. The index stores source paths and extracted text, so keep it in personal storage.

For a growing collection, use incremental imports and a persistent full-text cache:

```sh
python scripts/build_index.py --sync --papers "/path/to/papers"
python scripts/build_index.py --sync
python scripts/documents.py index
python scripts/documents.py search "excess volume" --all --limit 5
```

Unchanged content reuses extraction; successful updates atomically select a complete index generation. Failed updates leave the previous generation active. Source PDFs remain untouched. Missing-file records are retained unless `--sync --prune` is requested. Refresh the search cache after updates. Selected-document queries still work without a persistent cache. See [maintenance, recovery and retrieval](references/retrieval.md) for the full behavior and curated-library boundaries.

PowerShell example

```powershell
$env:REFERENCE_LIBRARY_HOME = Join-Path $env:LOCALAPPDATA 'reference-library-index'
python scripts/build_index.py --papers 'C:\path\to\papers'
```

## Find and verify evidence

In Codex, you can ask “Use `$reference-book-library` to find how grain boundary excess volume is defined and cite the PDF page.”

For command-line use, replace `PAPER_ID` and `BOOK_ID` with IDs from your search results.

```sh
python scripts/paper_bm25.py terms "晶界过剩体积"
python scripts/papers.py search "excess volume" --stage title
python scripts/paper_bm25.py search "晶界过剩体积" --paper PAPER_ID --limit 3
python scripts/paper_bm25.py search "excess volume definition" --paper PAPER_ID --granularity passage --limit 3
python scripts/paper_bm25.py search "definition conditions" --paper PAPER_ID --granularity section --limit 3
python scripts/paper_text.py read --paper PAPER_ID --pages 2
python scripts/paper_evidence.py read --paper PAPER_ID --pages 2
python scripts/paper_evidence.py render --paper PAPER_ID --page 2 --output /path/to/new-page.png

python scripts/library.py list
python scripts/route.py toc --book BOOK_ID
python scripts/library.py search "grain boundary" --book BOOK_ID
python scripts/library.py read --book BOOK_ID --pages 2
python scripts/library.py verify --sources
```

The index starts with extractable text, title metadata, and PDF bookmarks. Pages with little extractable text are flagged. Verify equations, tables, and multi-column reading order on the original page. To enable keyword or abstract search, add `author_keywords`, `curated_tags`, or `abstract` to the local `papers.json`, then search with `--stage keywords` or `--stage abstract`.

Retrieval defaults to pages. `passage` locates smaller text segments; `section` returns bounded windows under existing PDF outline boundaries. Both retain exact source spans. Use passage/page search when section boundaries are missing. Selected-document BM25 uses only the selected corpus, so unrelated additions do not change its ranking. Refresh the cache once after upgrading. See [retrieval maintenance](references/retrieval.md) for attribution rules, limits and storage costs.

## One entry for books and papers

Use `scripts/documents.py` for original books and extended papers, books, standards and other materials. Existing IDs and commands remain valid; document types come from the catalog, not ID prefixes.

```sh
python scripts/documents.py find "grain boundary" --kind book
python scripts/documents.py inspect --doc DOCUMENT_ID
python scripts/documents.py toc --doc DOCUMENT_ID --query "grain boundary"
python scripts/documents.py search "grain boundary" --doc DOCUMENT_ID --granularity passage
python scripts/documents.py read --doc DOCUMENT_ID --pages 2-3
python scripts/documents.py index
python scripts/documents.py search "grain boundary" --all --limit 5
```

Indexing reuses existing text and preserves source catalogs. Broad search interleaves collection ranks; selected documents share one BM25 scoring corpus. See the [unified entry guide](references/unified.md) for types, editions, ebooks and cache maintenance.

Failed or normally interrupted book-cache builds remove their unpublished directories. After a forced process exit, the next `documents.py index` reclaims marked orphan directories. An exclusive lock protects cleanup; active, historical successful and unmarked legacy generations are retained. This applies to the `.book-search` cache, not the retained generations of the PDF importer.

## LangChain examples

The [reference examples](examples/langchain/README.md) reuse the local index for fixed two-step RAG and tool-calling agentic RAG. The fixed example can preview the prompt and benchmark retrieval offline, with optional DeepSeek generation. The agent chooses candidate papers, terms, and follow-up searches.

## Development checks

Tests create synthetic PDFs and cover clean installation, incremental updates and rollback, cache invalidation, versioned evidence, ebook locations and offline LangChain tool calls.

```sh
python -m pip install -r requirements.txt reportlab
python -m unittest discover -s tests -v
```

For the optional LangChain and PDF rendering tests, first run `python -m pip install -r examples/langchain/requirements.txt pypdfium2 Pillow`, then rerun the test command. Tests use synthetic local data and mock models without API keys. Tests for missing optional dependencies are skipped.

Create a reproducible 20-document, 80-question retrieval fixture with `python benchmarks/create_fixture.py --output .benchmark`. [Evaluation instructions](references/retrieval.md#reproducible-retrieval-evaluation) compare fixed-document and full-catalog retrieval. This synthetic regression fixture does not measure real-world answer accuracy.

Released under the [MIT License](LICENSE).
