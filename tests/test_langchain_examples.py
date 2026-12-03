"""Exercise the optional examples with a synthetic PDF and no network calls."""

from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_smoke import ROOT, make_pdf


EXAMPLES = ROOT / "examples" / "langchain"
HAS_LANGCHAIN = importlib.util.find_spec("langchain_core") is not None


@unittest.skipUnless(HAS_LANGCHAIN, "install examples/langchain/requirements.txt")
class LangChainExamplesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        cls.env = {
            **os.environ,
            "REFERENCE_LIBRARY_HOME": str(cls.root / "index"),
            "LANGSMITH_TRACING": "false",
            "LANGCHAIN_TRACING_V2": "false",
        }
        cls.env.pop("DEEPSEEK_API_KEY", None)
        source = cls.root / "example.pdf"
        make_pdf(source, "Synthetic Excess Volume Paper", [
            "Introduction. This sample was created for an offline test.",
            "Definition: grain boundary excess volume, at constant temperature.",
        ])
        subprocess.run(
            [sys.executable, "-B", str(ROOT / "scripts" / "build_index.py"), "--papers", str(source)],
            check=True, env=cls.env, capture_output=True,
        )
        catalog = json.loads((cls.root / "index" / "papers.json").read_text(encoding="utf-8"))
        cls.paper = catalog["papers"][0]["id"]

    def test_fixed_preview_and_benchmark(self):
        question = "How is grain boundary excess volume defined?"

        def fixed(*args):
            return subprocess.check_output(
                [sys.executable, "-B", "-X", "utf8", str(EXAMPLES / "fixed_rag.py"), *args],
                env=self.env, encoding="utf-8",
            )

        preview = fixed(
            "demo", "--paper", self.paper, "--question", question, "--keywords", "晶界过剩体积",
        )
        self.assertIn("Retrieved PDF pages: [2]", preview)
        self.assertIn("excess volume", preview)
        cases = self.root / "cases.json"
        cases.write_text(json.dumps([{
            "paper": self.paper, "chinese_terms": "晶界过剩体积",
            "english_terms": "excess volume", "reference_page": 2,
        }]), encoding="utf-8")
        metrics = fixed("benchmark", "--cases", str(cases))
        self.assertIn("A  Chinese literal: Hit@1 0/1", metrics)
        self.assertIn("D  Chinese aliases, BM25: Hit@1 1/1", metrics)

    def test_agent_retries_locally_and_reads_evidence(self):
        from langchain_core.messages import AIMessage, ToolMessage

        def tool_request(name, args, identifier):
            return AIMessage(
                content="", tool_calls=[{"name": name, "args": args, "id": identifier}]
            )

        responses = [
            tool_request("search_papers", {"keywords": "晶界过剩体积"}, "a"),
            tool_request("search_papers", {"keywords": "excess volume"}, "b"),
            tool_request("search_paper_pages", {"paper": self.paper, "keywords": "晶界过剩体积"}, "c"),
            tool_request("read_paper_pages", {"paper": self.paper, "pages": [2]}, "d"),
            AIMessage(content=f"Evidence of the definition [{self.paper}, PDF p.2]."),
        ]
        received = []

        class FakeModel:
            def bind_tools(self, tools, *, tool_choice):
                return self

            def invoke(self, history):
                if isinstance(history[-1], ToolMessage):
                    received.append(json.loads(history[-1].content))
                return responses.pop(0)

        with patch.dict(os.environ, self.env), patch.object(sys, "path", [str(EXAMPLES), *sys.path]):
            from agent_rag import run_agent

            with redirect_stdout(io.StringIO()):
                answer, pages = run_agent(FakeModel(), "Find the definition in the local library.")
        self.assertEqual(received[0]["matched"], 0)
        self.assertEqual(received[1]["papers"][0]["id"], self.paper)
        self.assertEqual(received[2]["hits"][0]["pdf_page"], 2)
        self.assertIn("constant temperature", received[3]["pages"][0]["text"])
        self.assertEqual(pages, {(self.paper, 2)})
        self.assertIn("PDF p.2", answer)

    def test_inherited_tracing_is_disabled(self):
        from langsmith.utils import tracing_is_enabled

        class TracingProbe:
            def invoke(self, _):
                return tracing_is_enabled()

        with patch.dict(os.environ, {"LANGSMITH_TRACING": "true"}):
            with patch.object(sys, "path", [str(EXAMPLES), *sys.path]):
                from common import invoke

                self.assertTrue(tracing_is_enabled())
                self.assertFalse(invoke(TracingProbe(), {}))

    def test_fulltext_fallback_and_duplicate_trace(self):
        from langchain_core.messages import AIMessage, ToolMessage
        subprocess.run([sys.executable, '-B', str(ROOT / 'scripts' / 'paper_search_index.py'), 'build'],
                       check=True, env=self.env, capture_output=True)
        responses = [
            AIMessage(content='', tool_calls=[{'name':'search_library_fulltext', 'args':{'keywords':'excess volume'}, 'id':'a'}]),
            AIMessage(content='', tool_calls=[{'name':'search_library_fulltext', 'args':{'keywords':'excess volume'}, 'id':'b'}]),
            AIMessage(content='', tool_calls=[{'name':'read_paper_pages', 'args':{'paper':self.paper,'pages':[2]}, 'id':'c'}]),
            AIMessage(content=f'Definition [{self.paper}, PDF p.2].'),
        ]
        received = []
        class FakeModel:
            def bind_tools(self, tools, *, tool_choice):
                return self
            def invoke(self, history):
                if isinstance(history[-1], ToolMessage):
                    received.append(json.loads(history[-1].content))
                return responses.pop(0)
        trace = []
        with patch.dict(os.environ, self.env), patch.object(sys, 'path', [str(EXAMPLES), *sys.path]):
            from agent_rag import run_agent
            with redirect_stdout(io.StringIO()):
                _, pages = run_agent(FakeModel(), 'Find evidence in the full catalog.', trace)
        self.assertEqual(received[0]['hits'][0]['paper'], self.paper)
        self.assertIn('Identical request', received[1]['error'])
        self.assertEqual(pages, {(self.paper, 2)})
        self.assertEqual(len(trace), 3)
        self.assertNotIn('text', trace[-1])
        self.assertEqual(trace[-1]['remaining_calls'], 5)

    def test_fixed_deduplicates_all_section_evidence_pages(self):
        with patch.object(sys,'path',[str(EXAMPLES),*sys.path]):
            from fixed_rag import prepare_evidence
            with patch('fixed_rag.search_pages',return_value={'lookup_terms':['alpha'],'results':[
                    {'pdf_page':2,'evidence_pages':[2,3]},{'pdf_page':3,'evidence_pages':[3,4]}]}):
                with patch('fixed_rag.read_pages',return_value=[{'pdf_page':2,'text':'alpha evidence'}]) as read:
                    result=prepare_evidence({'paper':'paperTEST','query':'alpha','granularity':'section'})
            read.assert_called_once_with('paperTEST',[2,3,4])
            self.assertEqual(result['pages'],[2,3,4])

    def test_agent_abstains_if_no_pdf_page_was_read(self):
        from langchain_core.messages import AIMessage

        prompts = []

        class NoEvidenceModel:
            def bind_tools(self, tools, *, tool_choice):
                return self

            def invoke(self, history):
                prompts.append(history[-1].content)
                if len(prompts) == 1:
                    return AIMessage(content="", tool_calls=[{
                        "name": "search_papers", "args": {"keywords": "not in the catalog"}, "id": "a",
                    }])
                return AIMessage(content="Unverified claim [paperTEST, PDF p.8].")

        with patch.dict(os.environ, self.env), patch.object(sys, "path", [str(EXAMPLES), *sys.path]):
            from agent_rag import run_agent
            from common import NO_EVIDENCE

            with redirect_stdout(io.StringIO()):
                answer, pages = run_agent(NoEvidenceModel(), "Find a definition.")
        self.assertEqual(answer, NO_EVIDENCE)
        self.assertEqual(pages, set())
        self.assertIn("No PDF evidence has been read", prompts[-1])


if __name__ == "__main__":
    unittest.main()
