"""Exercise offline document parsing with generated examples only."""

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from docx import Document
from pptx import Presentation
from pptx.util import Inches
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

SRC = Path(__file__).resolve().parents[1] / "src"


class DocumentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="mcp-docs-")
        self.addCleanup(temp.cleanup)
        self.inbox = Path(temp.name).resolve()
        spec = importlib.util.spec_from_file_location("offline_docs", SRC / "server.py")
        self.server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.server)
        self.server.INBOX = self.inbox
        self.server.api = Mock(side_effect=AssertionError("offline test"))
        self.addCleanup(self.server.api.assert_not_called)

    def test_word(self):
        document = Document()
        document.add_paragraph("中文测试")
        document.add_table(1, 1).cell(0, 0).text = "计算结果"
        document.save(str(self.inbox / "样例.docx"))
        result = self.server.read_doc("样例.docx")
        self.assertIn("中文测试", result)
        self.assertIn("计算结果", result)

    def test_slides(self):
        slides = Presentation()
        page = slides.slides.add_slide(slides.slide_layouts[6])
        page.shapes.add_textbox(Inches(1), Inches(1), Inches(2), Inches(1)).text = "课件样例"
        slides.save(str(self.inbox / "课件.pptx"))
        self.assertIn("课件样例", self.server.read_doc("课件.pptx"))

    def test_pdf(self):
        pdf = PdfWriter()
        page = pdf.add_blank_page(width=200, height=200)
        with (self.inbox / "blank.pdf").open("wb") as stream:
            pdf.write(stream)
        with self.assertRaises(self.server.Problem):
            self.server.read_doc("blank.pdf")
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        text = DecodedStreamObject()
        text.set_data(b"BT /F1 14 Tf 15 100 Td (local QA) Tj ET")
        page[NameObject("/Contents")] = pdf._add_object(text)
        with (self.inbox / "document.pdf").open("wb") as stream:
            pdf.write(stream)
        self.assertIn("local QA", self.server.read_doc("document.pdf"))

    def test_utf8_and_rejected_inputs(self):
        (self.inbox / "材料.md").write_text("一些文本", encoding="utf-8-sig")
        self.assertEqual(self.server.read_doc("材料.md"), "一些文本")
        (self.inbox / "binary.txt").write_bytes(b"\xff\xfe")
        for name in ("binary.txt", "../材料.md", "nested/材料.md", "unknown.jpg", ".hidden.md"):
            with self.subTest(name=name), self.assertRaises(self.server.Problem):
                self.server.read_doc(name)


if __name__ == "__main__":
    unittest.main()
