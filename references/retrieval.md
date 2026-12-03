# Index updates, full-text discovery and evidence

Run commands from the repository root using the same `REFERENCE_LIBRARY_HOME`. Core operations are local and need no API key. Portable import currently accepts PDFs. Existing curated catalogs can contain ebooks; the sidecar reads those text indexes without importing or converting their sources.

## Incremental portable PDF imports

```sh
python scripts/build_index.py --sync --papers /path/to/papers --books /path/to/books
python scripts/build_index.py --sync
python scripts/build_index.py --sync --papers /path/to/additional-folder
```

The first command remembers the inputs. When upgrading a legacy index, supply the original folders to discover new files as well as previously registered paths. Later syncs rescan them, hash source contents and reuse cached extraction. A no-op leaves the active generation unchanged. Identical bytes share a content-derived ID; a modified PDF gets a new content version/ID. Unchanged legacy IDs survive an upgrade. Book and paper roles remain separate.

Source PDFs are never edited. Missing files remain indexed and are reported; `--sync --prune` removes missing sources from the **active index**, not from disk. An unavailable input directory aborts the sync to avoid treating a disconnected drive as an empty collection. Files removed from a folder but still present at a remembered path remain registered; this is additive import, not folder mirroring.

Each successful update writes `.generations/<id>/` and atomically replaces `current.json`. A failed update leaves the pointer unchanged. Older generations and extraction caches are retained. To roll back, stop active writers and replace `current.json` with a pointer to a known complete retained generation, for example `{"generation":".generations/<id>"}`. Keep the previous pointer as a backup. Never point to a failed/incomplete staging generation. There is no automatic retention cleanup yet.

If a process was forcibly terminated, check the PID in `.sync.lock`. Remove that lock only after confirming the process is no longer running, then retry. Already cached successful extractions can be reused. Do not run this importer against a hand-curated archive with OCR, alternate editions or non-PDF sources; refresh only its search sidecar.

## Persistent search

```sh
python scripts/paper_search_index.py build
python scripts/paper_search_index.py status
python scripts/paper_bm25.py search "晶界过剩体积" --all --limit 5
python scripts/paper_bm25.py search "excess volume" --paper PAPER_ID --limit 3
```

Use full-catalog search when metadata misses a topic or no candidate document is known. `--all` requires a prebuilt sidecar. Selected-document search still uses the legacy in-memory path when the sidecar is absent. If a sidecar exists but is stale, refresh it explicitly; queries never silently rebuild it. After switching index generations, build the sidecar for the new generation.

The sidecar indexes page content rather than file paths. It keeps document, source-version and page/ebook location metadata. No model runs during search. Bilingual aliases are a finite dictionary, not general translation or embedding search; unrecognized Chinese phrases use character bigrams. AND queries relax to OR if no page matches all groups; inspect `match_mode` before treating results as relevant.

With `--paper`, both persistent and legacy retrieval compute BM25 over exactly the selected documents. A single-document query restores its saved searchable index; a multiple-document query combines the selected indexes before scoring. Adding unrelated documents, reordering the catalog or installing the cache therefore does not change selected-scope ordering. Full-catalog results still use full-catalog statistics and can change when the corpus changes. Ties use document ID, numerical source-unit number and chunk ordinal. Scores are never mixed across scopes or granularities.

Queries hash the catalog bytes once without parsing the large catalog JSON. File freshness checks use the saved paths directly. Saved document indexes are compressed to reduce disk overhead. On runtimes without SQLite serialization support, selected-scope queries reconstruct a memory index from the stored normalized text. Multiple granularities and saved indexes require more disk space than the original page-only cache.

## Page, passage and section retrieval

```sh
python scripts/paper_bm25.py search "excess volume" --paper PAPER_ID --granularity passage --limit 3
python scripts/paper_bm25.py search "constant pressure" --all --granularity passage --limit 5
python scripts/paper_bm25.py search "definition conditions" --paper PAPER_ID --granularity section --limit 3
```

`page` remains the default. `passage` separates blank-line paragraphs; long paragraphs or pages without such breaks use windows of at most 1400 characters and up to 180 characters of overlap. These are text-derived boundaries, not a layout model's guarantee of semantic paragraphs. `section` uses existing catalog PDF page boundaries; an explicit `pdf_end` is respected. Long sections are split into windows of at most 2800 characters and five source units. Same-page headings cannot distinguish within-page geometry; the first catalog label on that page is retained. Section titles are navigation, not verified evidence.

Every result includes `granularity`, `unit_id` and exact `spans` offsets into the unchanged indexed page text. Passages/sections also return their bounded text, `evidence_pages` and `evidence_units`. Cross-page sections must be cited using all relevant pages, rather than only the starting `pdf_page`. Use the evidence reader to verify the original source and read the required pages; offsets identify extracted text, not PDF image coordinates.

Documents without explicit PDF section boundaries return no section hits; try passage/page search instead. Ebook passage results keep content-unit/locator attribution and do not become PDF pages. Ebook section inference is not implemented. Changing the chunker version rebuilds affected cached units.

Queries reject an older chunker version until the cache is refreshed. Catalog section boundaries still apply when an intermediate page is absent from the text index. If a saved document image cannot be decoded, retrieval reconstructs that document's scoped index from the outer cache; this preserves ranking but can be slower.

Refresh older caches once with `paper_search_index.py build` to migrate to schema 4. The previous cache remains usable until the new build succeeds.

Catalog content hashes and page-index file size/modification time detect ordinary local edits. This is cache invalidation, not an adversarial tamper detector. PDF source hashes are independently checked by the evidence commands. Cache refresh is incremental and is published only after successful completion.

## Verified evidence

```sh
python scripts/paper_evidence.py verify --paper PAPER_ID
python scripts/paper_evidence.py read --paper PAPER_ID --pages 2-3
python scripts/paper_evidence.py render --paper PAPER_ID --page 2 --output /path/to/new-page.png
```

Rendering needs optional `pypdfium2` and `Pillow`. These commands check the indexed source SHA-256. A changed source must be reindexed and the evidence relocated. `read` is bounded to five source units; `render` refuses to overwrite an existing output. A converted PDF requires its own `readable_source_sha256` before rendering.

For a curated archive, reindex that document through its existing archive-maintenance workflow, then refresh this sidecar. If that workflow is unavailable, verify the current original and its exact location directly or explain why precise evidence cannot yet be confirmed. Do not substitute the portable importer. Before citing a converted PDF, verify that the indexed PDF pages correspond to that conversion; hashing does not establish a page mapping. Ebook text units cannot be used as converted-PDF page numbers.

`--variant SHA_PREFIX` selects an independently indexed alternate edition. Never reuse the primary version's hash/page mapping for a variant. Ebook `content_unit` and `locator` describe chapter/text positions, never PDF/printed page numbers. PDF metadata labels also do not prove printed pagination.

A matching source hash verifies identity only. Equations, exact quotations and tables still need visual checking. OCR or extracted text may be wrong, and a retrieved page may not support the proposed conclusion.

## Reproducible retrieval evaluation

Install the test-only dependency `reportlab`, then create a fresh fixture:

```sh
python benchmarks/create_fixture.py --output .benchmark
```

Set `REFERENCE_LIBRARY_HOME` to the **absolute** `.benchmark/index` path for these evaluation commands, and restore your personal index setting afterwards.

```sh
python scripts/evaluate_retrieval.py --cases .benchmark/cases.json --split dev --output .benchmark/dev-report.json
python scripts/evaluate_retrieval.py --cases .benchmark/cases.json --split test --output .benchmark/test-report.json
```

The fixture has 20 synthetic documents and 80 questions, with separate documents in dev/test. It exercises known-document and full-catalog search, literal and alias queries, page ranking, and absent/unsupported queries. The topic dictionary predates and overlaps the fixture: even 100% retrieval here is not an estimate of generalization.

Use independently annotated real documents to assess practical quality. Each case needs `id`, `query`, `split`, `answerable`, `gold`, and optionally `scope` for fixed-document tests. Gold entries contain `paper` plus `pdf_page` or `content_unit`. Separate tuning and test documents; include cross-document questions and unsupported conditions. Hit@K measures at least one gold location, not complete evidence coverage. Negative no-hit rate is not model refusal accuracy. Generated report paths, queries and IDs may be private; keep personal reports outside version control.

Evaluation accepts `--granularity page|passage|section`. Optional gold `char_start`/`char_end` must be contained by a returned source span, preventing a different paragraph on the correct page from passing an exact-span test. Reports include mean gold coverage and the number of unique source units returned. With page-only labels, a passage hit verifies page-level relevance only; it does not prove the exact answer was retrieved. Top-K counts retrieval units, which can include multiple passages from the same page.
