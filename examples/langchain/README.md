# LangChain reference examples

[Project guide](../../README.en.md) · [中文说明](../../README.md)

Both examples use the repository's local PDF index. Build it first by following the [indexing guide](../../README.en.md#index-your-own-pdfs). Run the commands below from the repository root, with the same `REFERENCE_LIBRARY_HOME` used to build the index.

```sh
python -m pip install -r requirements.txt -r examples/langchain/requirements.txt
```

## Two-step RAG

`fixed_rag.py` wraps the local BM25 search in a LangChain runnable. It reads the retrieved pages, preserves their PDF page numbers in the context, and formats the prompt. The default mode previews that prompt locally. Use a paper ID returned by the catalog search.

```sh
python scripts/papers.py search "excess volume" --stage title
python examples/langchain/fixed_rag.py demo --paper PAPER_ID --question "How does the paper define grain boundary excess volume?" --keywords "晶界过剩体积定义"
```

To generate an answer, set `DEEPSEEK_API_KEY` in your terminal and append `--generate` to the demo command. Generation sends the retrieved text to the DeepSeek API and follows its usage pricing. A citation within the retrieved pages still needs to be checked for support in the original PDF.

### Offline retrieval comparison

Create a JSON file with one entry per question. Replace the sample ID and reference page with values you have checked in your own index.

```json
[
  {
    "paper": "PAPER_ID",
    "chinese_terms": "晶界过剩体积",
    "english_terms": "excess volume",
    "reference_page": 2
  }
]
```

```sh
python examples/langchain/fixed_rag.py benchmark --cases /path/to/cases.json
```

The benchmark compares Chinese literal search, manually selected English terms with the original ordering, the same English terms with BM25, and Chinese term mapping with BM25. It reports Hit@1, Hit@3, and MRR@3 for designated evidence pages in known documents.

## Agentic RAG

With `DEEPSEEK_API_KEY` set, start the agent with a natural-language question.

```sh
python examples/langchain/agent_rag.py "Find a paper in my library about grain boundary excess volume, explain its definition, and cite the PDF page."
```

The model can search the catalog, locate likely pages, read evidence, and follow up with another query. LangChain sends the tool schemas to the model and returns each local result as a tool message. Agent mode sends those results, including retrieved catalog metadata, snippets, and evidence text, to DeepSeek and follows its usage pricing. The script prints the selected tool calls and pages actually read, with a limit of eight tool calls per question.

Both examples disable LangSmith tracing for their invocations. The fixed preview and benchmark modes run locally.

Fixed `demo` accepts `--granularity page|passage|section`. The agent's scoped and full-catalog search tools expose the same optional argument. Fixed RAG deduplicates evidence pages and reads at most five; any omitted candidate pages are reported. Section hits can span several pages, so their full `evidence_pages` list matters. Retrieval can locate evidence without proving that it supports the requested conclusion.

Evidence reads now verify the indexed source hash. Build `python scripts/paper_search_index.py build` to enable the agent's optional full-catalog fallback when metadata misses a topic. Exact repeated tool requests are rejected within the existing eight-call budget. `--trace /private/path/trace.json` saves tool arguments and pages read locally, without page text; queries and document IDs in this trace may still be private. A trace demonstrates the tool flow, not answer correctness.

For PowerShell 7, enter a key without displaying it in the terminal.

```powershell
$env:DEEPSEEK_API_KEY = (Read-Host 'DeepSeek API key' -MaskInput).Trim()
```

For the provider interface and tool-calling protocol, see [LangChain's DeepSeek integration](https://docs.langchain.com/oss/python/integrations/chat/deepseek) and the [DeepSeek tool-calling guide](https://api-docs.deepseek.com/guides/tool_calls/).
