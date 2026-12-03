# Reference Book Library Skill

[English](README.en.md)

一个用于 Codex 的本地 PDF 文献检索 Skill。它把书目筛选、关键词定位、证据页读取和引用核对接到一起。书籍支持目录导航和 SQLite FTS5 检索，论文支持逐层筛选、中英文检索词映射和 BM25 页排序。

Local PDF library search for Codex. It indexes PDFs on your machine and retrieves evidence by document and PDF page. Python 3.11+ with SQLite FTS5 is required. No model API key is required for indexing or retrieval.

## 安装

1. 克隆或下载仓库，保留其中的 `SKILL.md`、`scripts/`、`references/` 和 `agents/`。
2. 如需在 Codex 中调用，将仓库目录放到技能目录 `~/.codex/skills/reference-book-library`，如果配置了 `CODEX_HOME`，使用其下的 `skills/`。命令行也可以在任意克隆目录独立使用。
3. 在项目目录创建 Python 3.11+ 虚拟环境，使用该环境的 Python 安装建库依赖。

```sh
python -m pip install -r requirements.txt
```

书籍的 PDF 页渲染可额外安装 `pypdfium2` 和 `Pillow`。

## 为自己的 PDF 建索引

`--books` 和 `--papers` 接受单个 PDF 或目录，可以重复指定。两种类型至少提供一种。输入文件保留在原位置。

```sh
python scripts/build_index.py --books "/path/to/books" --papers "/path/to/papers" --category materials
```

默认生成项目目录下的 `.library/`。也可在建索引和查询时使用同一个环境变量 `REFERENCE_LIBRARY_HOME`，其值为索引绝对路径。桌面 Codex 需要从启动环境继承此变量。索引目录含源文件路径和提取文本，适合放在个人存储中。重建时选择新的索引目录，构建完成后再切换环境变量。

PowerShell 示例

```powershell
$env:REFERENCE_LIBRARY_HOME = Join-Path $env:LOCALAPPDATA 'reference-library-index'
python scripts/build_index.py --papers 'C:\path\to\papers'
```

## 查找和核对证据

在 Codex 中，可以说“用 `$reference-book-library` 在我的文献库找晶界过剩体积的定义，并给出 PDF 证据页”。

命令行使用时，用搜索结果里的实际 ID 替换下面的 `PAPER_ID` 或 `BOOK_ID`。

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

索引从可提取的 PDF 文字、标题元数据和书签起步。扫描页会标记为低文字页，公式、表格和双栏阅读顺序应按原页核对。若需要关键词或摘要筛选，可在本地 `papers.json` 中补充 `author_keywords`、`curated_tags` 和 `abstract`，再用 `--stage keywords` 或 `--stage abstract` 检索。

## LangChain 参考示例

[LangChain 示例](examples/langchain/README.md)包含固定两步 RAG 和工具调用 Agent。两者复用本地索引。固定流程可离线预览提示词、比较四种检索方法，也可接入 DeepSeek 生成回答。Agent 由模型选择候选论文、检索词和补查步骤。

## 开发检查

烟雾测试用程序生成两个合成 PDF，覆盖从空目录建库、论文页定位、书籍目录、读页和哈希校验。

```sh
python -m pip install reportlab
python -m unittest discover -s tests -v
```

代码采用 [MIT License](LICENSE)。
