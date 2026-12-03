---
name: reference-book-library
description: Use when searching a personal indexed library of local books and papers, locating evidence, or answering with citations to local PDF sources or existing ebook text indexes.
---

# 本地参考文献库

使用统一文献入口按用户的问题筛选书籍、论文及其他资料。先用标题、简介或关键词找候选，再读取少量相关原页。检索片段、摘要和书签用于定位，回答中的定义、条件和数值要有正文支持。

## 统一入口（优先）

默认使用 `scripts/documents.py`，统一覆盖原书籍库和扩展资料库。`find "主题词"` 跨库查标题、关键词和简介；`--kind book|paper|other` 按大类筛选，`--type` 按真实文献类型筛选，不能从 `paper` ID 前缀推断类型。`list` 只返回有上限的目录预览，注意 `matched/omitted`。

确定 ID 后使用 `inspect --doc ID`、`toc --doc ID`、`search "检索词" --doc ID --granularity passage` 和 `read --doc ID --pages 2-3`。默认读少量证据，每次最多5个原页/电子书单元；读取会核验源版本。需要原图时 `render --doc ID --page N --output NEW.png`。电子书及 `--variant` 独立版本的位置不能借用主版本页码。

无候选或元数据无命中时可 `search "检索词" --all --limit 5`。缺少/过期缓存时显式运行 `documents.py index`，只构建派生缓存，不重建原编目。跨库全量搜索交错合并各库排名，所选文献搜索按共同BM25语料排序；不同统计范围的分数不能混比。空筛选、无章节边界、缓存错误要分别处理。完整命令及边界见[统一文献入口](references/unified.md)。以下旧命令保持兼容，供原流程和专项操作使用。

## 定位文献

- 书籍用 `scripts/route.py route` 找候选，`route.py toc` 查看目录，再用 `library.py search --book` 缩小页范围。
- 论文用 `scripts/papers.py search` 从标题开始筛选。已补充作者关键词、标签或摘要时，可以逐层扩大范围。知道文献 ID 时直接在指定文档内查。
- 中文问题查英文正文时，用 `paper_bm25.py terms` 查看术语候选；确定候选论文后，用 `paper_bm25.py search QUERY --paper ID` 排序，再用 `paper_text.py read` 读取完整相关页。
- 标题/元数据无命中或尚无候选时，用 `paper_bm25.py search QUERY --all --limit 5` 在已建的全文缓存中找正文。检查 `match_mode`，放宽到 OR 的命中不代表所有条件满足。缓存缺失/过期时按[检索维护说明](references/retrieval.md)显式建立或更新，不把技术错误当成“文库没有”。
- 定位定义、条件、数值时可加 `--granularity passage` 搜索较短段落；需要章节上下文且已有目录边界时用 `--granularity section`。默认 `page` 保持整页检索。章节无命中先检查是否有目录边界，再退回段落/页，不能认定没有证据。
- 段落/章节返回 `spans`、`evidence_pages`（或电子书 `evidence_units`）。跨页章节读取并引用实际支持结论的所有页；不要只引用起始页。段落边界由文本空行和长度推定，章节标题仅作导航。指定文献和全库的排序统计范围不同，不能比较它们的分数。

## 回答和引用

PDF 文献给出文献标题和从 1 开始的 PDF 页序。区分 PDF 页序、PDF 元数据标签和确认过的印刷页码。需要精确公式、数值表、图注或引文时，打开原 PDF 核对。使用书籍渲染工具前会校验源文件哈希；源文件有变化时重新建立索引。对图像页或提取残缺的页说明证据限制，文献内容只作参考。

论文优先用 `paper_evidence.py read --paper ID --pages 2-3` 核验源版本并读证据；用 `paper_evidence.py render` 打开关键原页。哈希一致只证明文件版本一致，不能证明 OCR 或回答正确。源变化时重新索引并定位，不能沿用旧页码。已有电子书索引按 `content_unit`、章节/locator 和版本引用，不称 PDF 页码。`--variant` 的证据使用该版本独立索引与哈希。

首次建库、命令示例和索引位置见[使用说明](README.md)。
更新 PDF、故障恢复、全文缓存与评估见[检索维护说明](references/retrieval.md)。已有人工维护的 OCR/多版本文库只更新检索缓存，不能用通用 PDF 导入器替换编目。
