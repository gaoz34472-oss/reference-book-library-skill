"""Test an empty installation against synthetic PDFs and a private temp index."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from reportlab.pdfgen.canvas import Canvas


ROOT = Path(__file__).resolve().parents[1]


def make_pdf(path, title, texts):
    output = Canvas(str(path))
    output.setTitle(title)
    output.bookmarkPage("intro")
    output.addOutlineEntry("Chapter 1 Introduction", "intro")
    for text in texts:
        output.drawString(60, 750, text)
        output.showPage()
    output.save()


class LibrarySmokeTest(unittest.TestCase):
    def test_clean_install_build_and_query(self):
        with TemporaryDirectory() as directory:
            local = Path(directory).resolve()
            env = {**os.environ, "REFERENCE_LIBRARY_HOME": str(local / "private-index")}
            book = local / "book.pdf"
            paper = local / "paper.pdf"
            make_pdf(book, "Synthetic Materials Handbook", [
                "Chapter 1. Grain boundary and stacking fault examples.",
                "Appendix. This is a synthetic book page.",
            ])
            make_pdf(paper, "Synthetic Grain Boundary Excess Volume Paper", [
                "Introduction. This is a synthetic sample for a retrieval demonstration.",
                "Definition: grain boundary excess volume, at constant pressure and temperature.",
            ])

            def run(script, *args):
                result = subprocess.run(
                    [sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts" / script), *args],
                    env=env, capture_output=True, encoding="utf-8", cwd=local,
                )
                self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
                return result.stdout

            self.assertIn("--help", run("library.py", "--help"))
            built = json.loads(run("build_index.py", "--books", str(book), "--papers", str(paper)))
            self.assertEqual((built["books"], built["papers"]), (1, 1))
            books = json.loads(run("route.py", "route", "Synthetic"))
            book_id = books["candidates"][0]["id"]
            toc = json.loads(run("route.py", "toc", "--book", book_id))
            self.assertEqual(toc[0]["items"][0]["pdf_page"], 1)
            hits = json.loads(run("library.py", "search", "stacking fault", "--book", book_id))
            self.assertEqual(hits["results"][0]["pdf_page"], 1)
            wrong_domain = json.loads(run(
                "library.py", "search", "stacking fault", "--book", book_id, "--domain", "nonexistent"
            ))
            self.assertEqual(wrong_domain["results"], [])
            verified = json.loads(run("library.py", "verify", "--sources"))
            self.assertEqual(verified["verified_sources"], [book_id])
            papers = json.loads(run("papers.py", "search", "excess volume"))
            paper_id = papers["results"][0]["id"]
            hits = json.loads(run("paper_bm25.py", "search", "晶界过剩体积", "--paper", paper_id))
            self.assertEqual(hits["results"][0]["pdf_page"], 2)
            read = json.loads(run("paper_text.py", "read", "--paper", paper_id, "--pages", "2"))
            self.assertIn("constant pressure", read["pages"][0]["text"])


if __name__ == "__main__":
    unittest.main()
