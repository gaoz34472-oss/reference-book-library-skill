# Reference Book Library Skill

[简体中文](#chinese) | [English](#english) | [English-only README](README.en.md)

<a id="chinese"></a>

## 简体中文

一个用于 Codex 的本地 PDF 文献检索 Skill。它把书目筛选、关键词定位、证据页读取和引用核对接到一起。书籍支持目录导航和 SQLite FTS5 检索，论文支持逐层筛选、中英文检索词映射和 BM25 页排序。

### 功能概览

- 统一书籍、论文与其他已编目资料的查询入口，保留原有 ID 和命令。
- 支持增量 PDF 导入、持久化全文缓存，以及页、段落和章节窗口检索。
- 指定文献的 BM25 排序采用固定检索范围，结果保留来源页和文本位置。
- 读取证据时校验源文件版本，区分 PDF 页序、电子书位置和不同版本。
- 自动回收失败建库留下的已标记、未发布书籍检索缓存，保留已发布版本。
- 提供可选的 LangChain + DeepSeek 固定 RAG、Agent RAG 和离线检索评估示例。

本仓库提供代码、通用检索词表及合成测试数据生成器。请自行建立本地索引；源文献、提取正文、API 密钥和个人运行记录应保留在本地。更新详情见 [CHANGELOG](CHANGELOG.md)。

### 安装

1. 克隆或下载仓库，保留其中的 `SKILL.md`、`scripts/`、`references/` 和 `agents/`。
2. 如需在 Codex 中调用，将仓库目录放到技能目录 `~/.codex/skills/reference-book-library`，如果配置了 `CODEX_HOME`，使用其下的 `skills/`。命令行也可以在任意克隆目录独立使用。
3. 在项目目录创建 Python 3.11+ 虚拟环境，使用该环境的 Python 安装建库依赖。

```sh
python -m pip install -r requirements.txt
```

书籍的 PDF 页渲染可额外安装 `pypdfium2` 和 `Pillow`。

### 为自己的 PDF 建索引

`--books` 和 `--papers` 接受单个 PDF 或目录，可以重复指定。两种类型至少提供一种。输入文件保留在原位置。

```sh
python scripts/build_index.py --books "/path/to/books" --papers "/path/to/papers" --category materials
```

默认生成项目目录下的 `.library/`。也可在建索引和查询时使用同一个环境变量 `REFERENCE_LIBRARY_HOME`，其值为索引绝对路径。桌面 Codex 需要从启动环境继承此变量。索引目录含源文件路径和提取文本，适合放在个人存储中。

需要持续新增文献时使用增量模式：

```sh
python scripts/build_index.py --sync --papers "/path/to/papers"
python scripts/build_index.py --sync
python scripts/documents.py index
python scripts/documents.py search "晶界过剩体积" --all --limit 5
```

增量模式复用未变化 PDF 的提取结果，成功后切换索引版本；失败保留上一版。源 PDF 不改动，缺失文件默认保留记录，`--sync --prune` 才从活动索引移除。全文缓存支持跨文献正文搜索，新增或修正文库后显式刷新。旧的指定文献检索仍可在无缓存时使用。详细规则见[维护与检索说明](references/retrieval.md)。

PowerShell 示例

```powershell
$env:REFERENCE_LIBRARY_HOME = Join-Path $env:LOCALAPPDATA 'reference-library-index'
python scripts/build_index.py --papers 'C:\path\to\papers'
```

### 查找和核对证据

在 Codex 中，可以说“用 `$reference-book-library` 在我的文献库找晶界过剩体积的定义，并给出 PDF 证据页”。

命令行使用时，用搜索结果里的实际 ID 替换下面的 `PAPER_ID` 或 `BOOK_ID`。

```sh
python scripts/paper_bm25.py terms "晶界过剩体积"
python scripts/papers.py search "excess volume" --stage title
python scripts/paper_bm25.py search "晶界过剩体积" --paper PAPER_ID --limit 3
python scripts/paper_bm25.py search "晶界过剩体积定义" --paper PAPER_ID --granularity passage --limit 3
python scripts/paper_bm25.py search "定义 恒定条件" --paper PAPER_ID --granularity section --limit 3
python scripts/paper_text.py read --paper PAPER_ID --pages 2
python scripts/paper_evidence.py read --paper PAPER_ID --pages 2
python scripts/paper_evidence.py render --paper PAPER_ID --page 2 --output /path/to/new-page.png

python scripts/library.py list
python scripts/route.py toc --book BOOK_ID
python scripts/library.py search "grain boundary" --book BOOK_ID
python scripts/library.py read --book BOOK_ID --pages 2
python scripts/library.py verify --sources
```

索引从可提取的 PDF 文字、标题元数据和书签起步。扫描页会标记为低文字页，公式、表格和双栏阅读顺序应按原页核对。若需要关键词或摘要筛选，可在本地 `papers.json` 中补充 `author_keywords`、`curated_tags` 和 `abstract`，再用 `--stage keywords` 或 `--stage abstract` 检索。

检索默认按页排序。新增的 `passage` 用较短段落定位证据，`section` 按现有 PDF 目录边界返回有长度上限的章节窗口；两者保留原页及文本位置。没有可靠目录时使用段落/页检索。指定文献的排序只使用所选文献统计，避免加入无关文献后改变顺序。首次升级需要刷新全文缓存，具体范围和存储代价见[检索维护说明](references/retrieval.md)。

### 统一书籍与论文入口

现在可以用同一组命令查书籍、论文、标准和其他资料，自动选择原书籍库或扩展库。原 ID 和旧命令继续有效，资料类型以编目为准。

```sh
python scripts/documents.py find "晶界" --kind book
python scripts/documents.py inspect --doc DOCUMENT_ID
python scripts/documents.py toc --doc DOCUMENT_ID --query "grain boundary"
python scripts/documents.py search "晶界" --doc DOCUMENT_ID --granularity passage
python scripts/documents.py read --doc DOCUMENT_ID --pages 2-3
python scripts/documents.py index
python scripts/documents.py search "晶界" --all --limit 5
```

`index` 从已有文字构建缓存，保留原编目及原文。跨库全量查询交错展示各库排名；选定文献使用共同的 BM25 评分范围。见[统一入口说明](references/unified.md)，包含类型筛选、版本、电子书和缓存维护。

书籍缓存构建失败或正常中断时会清理本次未发布目录；强制终止留下的已标记目录会在下次 `documents.py index` 时回收。清理受独占锁保护，保留正在使用的版本、历史成功版本和无法确认归属的旧目录。此功能适用于 `.book-search` 派生缓存，不清理 PDF 导入器保留的历史版本。

### LangChain 参考示例

[LangChain 示例](examples/langchain/README.md)包含固定两步 RAG 和工具调用 Agent。两者复用本地索引。固定流程可离线预览提示词、比较四种检索方法，也可接入 DeepSeek 生成回答。Agent 由模型选择候选论文、检索词和补查步骤。

### 开发检查

测试使用合成 PDF，覆盖首次建库、增量更新、失败恢复、全文缓存失效、不同版本的证据核验与离线 LangChain 工具流程。

```sh
python -m pip install -r requirements.txt reportlab
python -m unittest discover -s tests -v
```

要一并运行可选的 LangChain 与 PDF 渲染测试，先执行 `python -m pip install -r examples/langchain/requirements.txt pypdfium2 Pillow`，再运行上述测试命令。测试使用本地合成数据与模拟模型，不需要 API 密钥；未安装可选依赖时，相关测试会跳过。

可复现评估包含 20 份合成文献、80 个问题，分别比较指定文献和全库检索。生成命令为 `python benchmarks/create_fixture.py --output .benchmark`，评估步骤见[说明](references/retrieval.md#reproducible-retrieval-evaluation)。这是回归测试题集，不能用其命中率代表真实问答准确率。

代码采用 [MIT License](LICENSE)。

---

## English

A local PDF library skill for Codex. Find a book or paper, locate the relevant evidence pages, and verify citations against the original PDF. Book search uses SQLite FTS5 and bookmarks. Paper search supports staged metadata lookup, Chinese-to-English term mapping, and BM25 page ranking.

### Features

- One entry for books, papers and other cataloged materials, with existing IDs and commands preserved.
- Incremental PDF imports, persistent full-text caches, and page, passage and section-window retrieval.
- BM25 ranking over a fixed selected-document scope, with source pages and exact text spans.
- Source-version verification for evidence reads, with distinct PDF, ebook and alternate-edition locations.
- Automatic cleanup of marked, unpublished book-search caches after failed builds, while retaining published generations.
- Optional LangChain + DeepSeek examples for fixed RAG, agentic RAG and offline retrieval evaluation.

This repository ships code, a general search glossary and synthetic fixture generators. Build your own local index; keep source documents, extracted text, API keys and personal run records locally. See the [changelog](CHANGELOG.md) for this update.

### Install

1. Clone or download this repository with its `SKILL.md`, `scripts/`, `references/`, and `agents/` directories.
2. To use it as a Codex skill, place the repository under `~/.codex/skills/reference-book-library`, or under the `skills/` directory in your configured `CODEX_HOME`. The command-line tools also work from a standalone checkout.
3. Create a virtual environment with Python 3.11 or newer and SQLite FTS5, then install the indexing dependency.

```sh
python -m pip install -r requirements.txt
```

Install `pypdfium2` and `Pillow` if you plan to render book pages. Indexing and retrieval run locally without a model API key.

### Index your own PDFs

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

### Find and verify evidence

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

### One entry for books and papers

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

### LangChain examples

The [reference examples](examples/langchain/README.md) reuse the local index for fixed two-step RAG and tool-calling agentic RAG. The fixed example can preview the prompt and benchmark retrieval offline, with optional DeepSeek generation. The agent chooses candidate papers, terms, and follow-up searches.

### Development checks

Tests create synthetic PDFs and cover clean installation, incremental updates and rollback, cache invalidation, versioned evidence, ebook locations and offline LangChain tool calls.

```sh
python -m pip install -r requirements.txt reportlab
python -m unittest discover -s tests -v
```

For the optional LangChain and PDF rendering tests, first run `python -m pip install -r examples/langchain/requirements.txt pypdfium2 Pillow`, then rerun the test command. Tests use synthetic local data and mock models without API keys. Tests for missing optional dependencies are skipped.

Create a reproducible 20-document, 80-question retrieval fixture with `python benchmarks/create_fixture.py --output .benchmark`. [Evaluation instructions](references/retrieval.md#reproducible-retrieval-evaluation) compare fixed-document and full-catalog retrieval. This synthetic regression fixture does not measure real-world answer accuracy.

Released under the [MIT License](LICENSE).
