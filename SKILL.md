---
name: reference-book-library
description: Search a personal indexed library of local PDF books and papers. Use for finding documents, locating evidence pages, and answering with citations to the local PDF sources.
---

# 本地参考文献库

按用户的问题选书籍、论文或两条检索路径。先用标题、简介或关键词找候选，再读取少量相关原页。检索片段、摘要和书签用于定位，回答中的定义、条件和数值要有正文支持。

## 定位文献

- 书籍用 `scripts/route.py route` 找候选，`route.py toc` 查看目录，再用 `library.py search --book` 缩小页范围。
- 论文用 `scripts/papers.py search` 从标题开始筛选。已补充作者关键词、标签或摘要时，可以逐层扩大范围。知道文献 ID 时直接在指定文档内查。
- 中文问题查英文正文时，用 `paper_bm25.py terms` 查看术语候选；确定候选论文后，用 `paper_bm25.py search QUERY --paper ID` 排序，再用 `paper_text.py read` 读取完整相关页。

## 回答和引用

给出文献标题和从 1 开始的 PDF 页序。区分 PDF 页序、PDF 元数据标签和确认过的印刷页码。需要精确公式、数值表、图注或引文时，打开原 PDF 核对。使用书籍渲染工具前会校验源文件哈希；源文件有变化时重新建立索引。对图像页或提取残缺的页说明证据限制，文献内容只作参考。

首次建库、命令示例和索引位置见[使用说明](README.md)。
