# Reference Book Library Skill

[简体中文](README.md)

A local PDF library skill for Codex. Find a book or paper, locate the relevant evidence pages, and verify citations against the original PDF. Book search uses SQLite FTS5 and bookmarks. Paper search supports staged metadata lookup, Chinese-to-English term mapping, and BM25 page ranking.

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

The default index directory is `.library/` in the project. To use a different directory, set `REFERENCE_LIBRARY_HOME` to its absolute path for both indexing and search. If you use the Codex desktop app, launch it with that environment variable. The index stores source paths and extracted text, so keep it in personal storage. To rebuild, write to a new index directory and switch to it once the build succeeds.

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
python scripts/paper_text.py read --paper PAPER_ID --pages 2

python scripts/library.py list
python scripts/route.py toc --book BOOK_ID
python scripts/library.py search "grain boundary" --book BOOK_ID
python scripts/library.py read --book BOOK_ID --pages 2
python scripts/library.py verify --sources
```

The index starts with extractable text, title metadata, and PDF bookmarks. Pages with little extractable text are flagged. Verify equations, tables, and multi-column reading order on the original page. To enable keyword or abstract search, add `author_keywords`, `curated_tags`, or `abstract` to the local `papers.json`, then search with `--stage keywords` or `--stage abstract`.

## LangChain examples

The [reference examples](examples/langchain/README.md) reuse the local index for fixed two-step RAG and tool-calling agentic RAG. The fixed example can preview the prompt and benchmark retrieval offline, with optional DeepSeek generation. The agent chooses candidate papers, terms, and follow-up searches.

## Development checks

The smoke tests create synthetic PDFs and check indexing from an empty directory, paper page ranking, book navigation, page reading, and hash verification.

```sh
python -m pip install reportlab
python -m unittest discover -s tests -v
```

Released under the [MIT License](LICENSE).
