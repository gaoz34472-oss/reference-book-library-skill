"""Shared local-library and DeepSeek adapters for the reference examples."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys

from langsmith import tracing_context


SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
TOP_K = 3
NO_EVIDENCE = "No usable PDF evidence was read."


def cited_pages(answer):
    return {(paper, int(page)) for paper, page in re.findall(r"\[([\w-]+), PDF p\.(\d+)\]", answer)}


def run_library(script, *args):
    try:
        process = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(SCRIPTS / script), *args],
            capture_output=True,
            encoding="utf-8",
            timeout=30,
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError("The local library query timed out.") from error
    try:
        data = json.loads(process.stdout)
    except json.JSONDecodeError as error:
        raise ValueError("The local library did not return JSON. Check the index and arguments.") from error
    if process.returncode:
        raise ValueError("The local library could not run this query. Check the index, paper ID and page numbers.")
    return data


def search_pages(paper, query, *, bm25=True, granularity='page'):
    script = "paper_bm25.py" if bm25 else "paper_text.py"
    extra = ['--granularity',granularity] if bm25 else []
    result = run_library(script, "search", "--paper", paper, "--limit", str(TOP_K), *extra, "--", query)
    result["results"] = [hit for hit in result["results"] if hit.get("pdf_page") is not None]
    return result


def read_pages(paper, pages):
    data = run_library(
        "paper_evidence.py", "read", "--paper", paper, "--pages", ",".join(map(str, pages))
    )
    if data["page_unit"] != "pdf_page":
        raise ValueError("This example expects PDF page numbers.")
    by_page = {page["pdf_page"]: page for page in data["pages"]}
    return [{**by_page[number], 'source_verified': data['source_verified']} for number in pages]


def make_model():
    if not os.environ.get("DEEPSEEK_API_KEY", "").strip():
        raise SystemExit("Set DEEPSEEK_API_KEY in this terminal before running generation.")

    from langchain_deepseek import ChatDeepSeek

    return ChatDeepSeek(
        model="deepseek-flash",
        base_url="https://api.deepseek.com",
        extra_body={"thinking": {"type": "disabled"}},
        max_retries=0,
    )


def invoke(runnable, value):
    try:
        with tracing_context(enabled=False):
            return runnable.invoke(value)
    except Exception as error:
        status = getattr(error, "status_code", None)
        if status == 401:
            raise SystemExit("DeepSeek returned 401. Check your DeepSeek API key.") from None
        if status == 402:
            raise SystemExit("DeepSeek returned 402. Check your account's API balance.") from None
        raise
