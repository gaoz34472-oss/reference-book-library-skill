# Changelog

## 2026-12-03 — Unified retrieval and cache recovery

### 中文

- 增加 `documents.py` 统一入口，覆盖文献发现、类型筛选、目录、检索、读页、版本核验和渲染，兼容原有命令及 ID。
- 增加增量 PDF 导入，复用未变化文献的提取结果，成功后切换完整索引版本。
- 增加持久化全文缓存，固定指定文献的 BM25 统计范围和同分排序规则。
- 支持页、段落与章节窗口检索，返回证据页及精确文本位置；章节检索需要已有目录边界。
- 证据读取校验源文件哈希，分别处理 PDF 页序、电子书位置与独立版本。
- 自动清理书籍检索缓存中有归属标记的未发布目录，支持失败、中断及下次建库恢复，保留已发布版本和无法确认归属的旧目录。
- 更新 LangChain 示例，增加证据核验、全文补查、重复工具请求限制和本地调用轨迹选项。
- 增加合成文献生成器、检索评估和回归测试。合成题集结果不代表真实问答准确率。

升级后运行 `python scripts/documents.py index` 刷新派生检索缓存。首次使用仍需按 README 建立自己的 PDF 索引。已有人工维护的 OCR 或多版本文库请只刷新检索缓存，保留原编目维护流程。

### English

- Add `documents.py` for unified discovery, type filters, navigation, search, evidence reads, version verification and rendering. Existing commands and IDs remain compatible.
- Add incremental PDF imports that reuse unchanged extraction and publish complete index generations.
- Add persistent full-text caches with selected-scope BM25 statistics and deterministic tie ordering.
- Support page, passage and section-window retrieval with source pages and exact text spans. Section search requires existing outline boundaries.
- Verify source hashes before evidence reads, keeping PDF sequences, ebook locations and independent editions distinct.
- Clean marked, unpublished book-search generations after failures or interruptions, including recovery on the next build. Retain published and unmarked legacy generations.
- Extend LangChain examples with verified evidence, full-catalog fallback, duplicate tool-call guards and optional local traces.
- Add synthetic document generators, retrieval evaluation and regression coverage. Synthetic results do not estimate real-world answer accuracy.

After upgrading, run `python scripts/documents.py index` to refresh derived search caches. New users should first build a PDF index as described in the README. For curated OCR or alternate-edition libraries, refresh the search cache and retain the existing catalog-maintenance workflow.
