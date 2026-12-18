"""Exercise PDF operations with generated documents. Run with the app's Python."""
import io
import json
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from zipfile import ZipFile

from app import app, create_sample, pdf
from conversions import bytes_from
from docx import Document
from openpyxl import Workbook, load_workbook
from PIL import Image
from pptx import Presentation
from pptx.util import Inches


class PaperworkTest(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.sample = create_sample()

    def process(self, tool, options=None, files=None, assets=None, status=200):
        items = files if files is not None else [("sample.pdf", self.sample)]
        result = self.client.post(f"/api/process/{tool}", data={
            "files": [(io.BytesIO(blob), name) for name, blob in items],
            "options": json.dumps(options or {}),
            **{key: (io.BytesIO(blob), name) for key, (name, blob) in (assets or {}).items()},
        })
        self.assertEqual(result.status_code, status, (tool, result.json if result.is_json else ""))
        try:
            return result.data
        finally:
            result.close()

    def open_pdf(self, data):
        return pdf.open(stream=data, filetype="pdf")

    def test_page_jobs(self):
        merged = self.process("merge", files=[("a.pdf", self.sample), ("b.pdf", self.sample)])
        with self.open_pdf(merged) as doc:
            self.assertEqual(len(doc), 6)
            self.assertIn("Project brief", doc[3].get_text())
        with ZipFile(io.BytesIO(self.process("split", {"ranges":"1,2-3"}))) as parts:
            self.assertEqual(len(parts.namelist()), 2)
            with self.open_pdf(parts.read("part-002.pdf")) as doc:
                self.assertEqual(len(doc), 2)
        for tool, options, first in [
            ("extract", {"pages":"2,1"}, "Milestones"), ("remove", {"pages":"1"}, "Milestones"),
            ("organize", {"order":[[0,2],[0,0],[0,2]]}, "Notes"),
        ]:
            with self.open_pdf(self.process(tool, options)) as doc:
                self.assertIn(first, doc[0].get_text())
        with self.open_pdf(self.process("rotate", {"angle":90, "pages":"2"})) as doc:
            self.assertEqual([page.rotation for page in doc], [0,90,0])
        self.process("remove", {"pages":"1-3"}, status=422)
        self.process("extract", {"pages":"0-2"}, status=422)
        with self.open_pdf(self.process("workflow", {"steps":["rotate","numbers"]})) as doc:
            self.assertEqual(doc[0].rotation, 90)
            self.assertIn("1", doc[0].get_text().splitlines()[-1])

    def test_editing(self):
        mark = {"page":0, "rect":[.08,.08,.62,.14], "action":"replace", "text":"Updated brief", "find":"Project brief"}
        with self.open_pdf(self.process("edit", {"marks":[mark]})) as doc:
            self.assertIn("Updated brief", doc[0].get_text())
            self.assertNotIn("Project brief", doc[0].get_text())
        with self.open_pdf(self.process("redact", {"text":"Project brief"})) as doc:
            self.assertNotIn("Project brief", doc[0].get_text())
        with self.open_pdf(self.process("crop", {"marks":[{"page":0,"rect":[.1,.1,.8,.8]}],"scope":"all"})) as doc:
            self.assertLess(doc[0].rect.width, 500)
            self.assertEqual(doc[0].rect, doc[1].rect)
        with self.open_pdf(self.process("watermark", {"text":"PRIVATE","opacity":40,"position":"center"})) as doc:
            self.assertIn("PRIVATE", doc[0].get_text())
        with self.open_pdf(self.process("numbers", {"start":20})) as doc:
            self.assertEqual(doc[2].get_text().splitlines()[-1], "22")
        with self.open_pdf(self.process("sign", {"marks":[{"page":0,"action":"text", "text":"Casey Tan", "rect":[.1,.25,.4,.36]}]})) as doc:
            self.assertIn("Casey Tan",doc[0].get_text())

    def test_inline_editing(self):
        with pdf.open() as source:
            page = source.new_page()
            page.draw_rect(pdf.Rect(35, 31, 300, 180), color=None, fill=(.79, .87, .81))
            page.insert_text((45, 75), "Repeated value", fontsize=18, fontname="hebo", color=(.10,.22,.18))
            page.insert_text((45, 102), "Repeated value", fontsize=18)
            page.insert_text((45, 130), "Invisible OCR text", render_mode=3)
            page.insert_text((45, 157), "Delete this line", fontsize=16)
            page.set_rotation(90)
            blob = source.tobytes()
        data = {"file":(io.BytesIO(blob),"inline.pdf"), "page":"0"}
        response = self.client.post("/api/text", data=data)
        self.assertEqual(response.status_code, 200)
        runs = response.json["runs"]
        self.assertEqual([r["text"] for r in runs], ["Repeated value","Repeated value","Delete this line"])
        response.close()
        edits = [{"page":0,"action":"edit-text","target":runs[0]["id"],"text":"New title here"},
                 {"page":0,"action":"edit-text","target":runs[-1]["id"],"text":""}]
        preview = self.client.post("/api/preview", data={
            "file":(io.BytesIO(blob),"inline.pdf"), "replacements":json.dumps(edits)})
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.mimetype, "image/jpeg")
        preview.close()
        changed = self.process("edit", {"marks":edits}, [("inline.pdf",blob)])
        with self.open_pdf(changed) as doc:
            text = doc[0].get_text()
            self.assertIn("New title here", text)
            self.assertEqual(text.count("Repeated value"), 1)
            self.assertNotIn("Delete this line", text)
            styled = next(span for block in doc[0].get_text("dict")["blocks"] for line in block["lines"]
                          for span in line["spans"] if span["text"] == "New title here")
            self.assertEqual(styled["origin"], (45.0, 75.0))
            self.assertEqual(styled["color"], int(runs[0]["color"][1:], 16))
            self.assertTrue(styled["flags"] & pdf.TEXT_FONT_BOLD)
            self.assertEqual(len(doc[0].get_drawings()), 1)
            self.assertEqual(doc[0].rotation, 90)
        self.process("edit", {"marks":[{**edits[0],"target":"invalid"}]}, [("inline.pdf",blob)], status=422)

    def test_forms(self):
        created = self.process("forms", {"marks":[{"page":0,"rect":[.1,.22,.5,.27],"action":"text","text":"Name"}]})
        with self.open_pdf(created) as doc:
            field = next(doc[0].widgets())
            self.assertEqual(field.field_name, "Name")
            file = self.process("forms", {"fills":{str(field.xref):"Casey"}}, [("form.pdf", created)])
        with self.open_pdf(file) as doc:
            self.assertEqual(next(doc[0].widgets()).field_value, "Casey")
            from pypdf import PdfReader
            self.assertEqual(PdfReader(io.BytesIO(file)).get_fields()["Name"]["/V"], "Casey")
        with pdf.open() as template:
            template.new_page().insert_text((48, 70), "Email: ____________________")
            response = self.client.post("/api/inspect", data={
                "file":(io.BytesIO(template.tobytes()),"template.pdf"), "suggest":"yes"})
            suggestions = response.json["suggestions"]
            self.assertEqual(suggestions[0]["text"], "Email")

    def test_security(self):
        encrypted = self.process("protect", {"password":"paper-123"})
        with self.open_pdf(encrypted) as doc:
            self.assertTrue(doc.needs_pass)
        self.process("unlock", {"password":"wrong"}, [("locked.pdf", encrypted)], status=422)
        with self.open_pdf(self.process("unlock", {"password":"paper-123"}, [("locked.pdf", encrypted)])) as doc:
            self.assertFalse(doc.needs_pass)
        reject = self.client.post("/api/process/repair", headers={"Origin":"https://example.org"})
        self.assertEqual(reject.status_code, 403)
        self.process("html-pdf", {"url":"http://127.0.0.1"}, [], status=422)
        image = io.BytesIO()
        Image.new("RGB",(12,12)).save(image, format="PNG")
        self.process("repair", files=[("renamed.pdf",image.getvalue())], status=422)

    def test_rotated_placements(self):
        for angle in (90,270):
            with self.open_pdf(self.sample) as original:
                original[0].set_rotation(angle)
                rotated = original.tobytes()
            sample = [("rotated.pdf",rotated)]
            jobs = [("edit", {"marks":[{"action":"text","page":0,"rect":[.2,.24,.5,.34],"text":"Placement test"}]},
                     "Placement test", .2),
                    ("numbers", {"pages":"1","start":8425}, "8425", .5),
                    ("watermark", {"pages":"1","text":"Rotation check","position":"center"}, "Rotation check", .5)]
            for tool, options, target, x in jobs:
                with self.subTest(angle=angle, tool=tool), self.open_pdf(self.process(tool, options, sample)) as result:
                    page = result[0]
                    self.assertEqual(page.rotation,angle)
                    rect = page.search_for(target)[0] * page.rotation_matrix
                    anchor = rect.x0 if tool == "edit" else (rect.x0 + rect.x1) / 2
                    self.assertAlmostEqual(anchor / page.rect.width,x,places=2)

    def test_redaction_removes_comments_and_field_values(self):
        with pdf.open() as doc:
            page = doc.new_page()
            page.insert_text((40,60),"Audit secret")
            page.add_text_annot((90,110),"Audit secret")
            page.add_text_annot((60,150),"Independent comment")
            field = pdf.Widget()
            field.rect, field.field_name = pdf.Rect(60,200,200,228), "Details"
            field.field_type, field.field_value = pdf.PDF_WIDGET_TYPE_TEXT, "Audit secret"
            page.add_widget(field)
            original = doc.tobytes()
        result = self.process("redact", {"text":"Audit secret"}, [("comments.pdf",original)])
        with self.open_pdf(result) as doc:
            self.assertNotIn("Audit secret", doc[0].get_text())
            self.assertEqual([item.info["content"] for item in doc[0].annots()], ["Independent comment"])
        from pypdf import PdfReader
        self.assertNotIn("Details", PdfReader(io.BytesIO(result)).get_fields() or {})

    def test_certificate_signing(self):
        from asn1crypto.x509 import Certificate
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives.serialization import pkcs12
        from cryptography.x509.oid import NameOID
        from pyhanko.pdf_utils.reader import PdfFileReader
        from pyhanko.sign.validation import validate_pdf_signature
        from pyhanko_certvalidator import ValidationContext
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Paperwork test")])
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(days=1))
                .not_valid_after(now+timedelta(days=1)).sign(key, hashes.SHA256()))
        payload = pkcs12.serialize_key_and_certificates(b"test", key, cert, None, serialization.BestAvailableEncryption(b"test-password"))
        signed = self.process("sign", {"certificate_password":"test-password"}, assets={"certificate":("test.p12",payload)})
        reader = PdfFileReader(io.BytesIO(signed))
        self.assertEqual(len(reader.embedded_signatures), 1)
        test_root = Certificate.load(cert.public_bytes(serialization.Encoding.DER))
        status = validate_pdf_signature(reader.embedded_signatures[0],
                                        signer_validation_context=ValidationContext(trust_roots=[test_root]))
        self.assertTrue(status.intact)
        self.assertTrue(status.valid)

    def test_image_and_ocr(self):
        image = Image.new("RGB", (640, 420), "#eff8ed")
        output = io.BytesIO()
        image.save(output, format="PNG")
        for tool in ("image-pdf","scan"):
            with self.open_pdf(self.process(tool, files=[("camera.png",output.getvalue())])) as doc:
                self.assertEqual(len(doc), 1)
                self.assertTrue(doc[0].get_images())
        with ZipFile(io.BytesIO(self.process("pdf-jpg"))) as jpgs:
            self.assertEqual(len(jpgs.namelist()), 3)
            image = Image.open(io.BytesIO(jpgs.read("page-001.jpg")))
            self.assertEqual(image.format, "JPEG")
        with self.open_pdf(self.sample) as source, pdf.open() as scan:
            page = scan.new_page(width=595, height=842)
            page.insert_image(pdf.Rect(0,0,595,810), pixmap=source[0].get_pixmap(matrix=pdf.Matrix(2,2)))
            page.insert_text((56,830), "Native selectable descriptive footer")
            scan_blob = scan.tobytes()
        with self.open_pdf(self.process("ocr", files=[("scan.pdf", scan_blob)])) as doc:
            self.assertIn("Project brief", doc[0].get_text())
            self.assertTrue(doc[0].get_images())
            self.assertEqual(doc[0].get_text().count("Native selectable descriptive footer"),1)

    def test_office(self):
        docx = Document(io.BytesIO(self.process("pdf-word")))
        self.assertIn("Project brief", "\n".join(p.text for p in docx.paragraphs))
        xlsx = load_workbook(io.BytesIO(self.process("pdf-excel")))
        self.assertEqual(xlsx["Page 1"]["A1"].value, "Project brief")
        xlsx.close()
        slides = Presentation(io.BytesIO(self.process("pdf-powerpoint")))
        self.assertEqual(len(slides.slides), 3)
        document = Document()
        document.add_heading("Project brief")
        book = Workbook()
        book.active["A1"] = "Project brief"
        book.active["B1"] = 0
        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        slide.shapes.add_textbox(Inches(1), Inches(1), Inches(3), Inches(1)).text = "Project brief"
        for name, ext, obj in [("word","docx",document),("excel","xlsx",book),("powerpoint","pptx",presentation)]:
            with self.open_pdf(self.process(f"{name}-pdf", files=[(f"source.{ext}",bytes_from(obj))])) as result:
                self.assertIn("Project brief", result[0].get_text())
                if name == "excel":
                    self.assertIn("0", result[0].get_text().splitlines())

    def test_archive_extract_repair_compare(self):
        for tool in ("compress","repair","pdfa"):
            with self.open_pdf(self.process(tool)) as result:
                self.assertEqual(len(result), 3)
                if tool == "pdfa":
                    self.assertIn("<pdfaid:part>2</pdfaid:part>", result.get_xml_metadata())
                    self.assertIn("/OutputIntent", result.xref_object(result.pdf_catalog()))
        self.assertIn(b"Project brief", self.process("markdown"))
        self.assertIn(b"# Summary", self.process("summarize"))
        with ZipFile(io.BytesIO(self.process("compare", files=[("first.pdf",self.sample),("second.pdf",self.sample)]))) as result:
            self.assertIn(b"Pages match visually.", result.read("comparison.md"))

    def test_markdown_and_code_to_pdf(self):
        md_bytes = b"# Release Brief\n\n- First item\n- Second item\n\n```python\nprint('hello')\n```\n"
        with self.open_pdf(self.process("markdown-pdf", {"theme":"clean"}, files=[("notes.md", md_bytes)])) as doc:
            text = doc[0].get_text()
            self.assertIn("Release Brief", text)
            self.assertIn("First item", text)
        code_text = "def greet(name):\n    return f'Hello {name}'\n"
        with self.open_pdf(self.process("markdown-pdf", {"mode":"code","theme":"dark","content":code_text,"title":"greet.py"}, files=[])) as doc:
            text = doc[0].get_text()
            self.assertIn("greet", text)
        self.process("markdown-pdf", {"content":"   "}, files=[], status=422)
        self.process("markdown-pdf", files=[("bad.py", b"\x00\x01\x02")], status=422)

    def test_translation_service_contract(self):
        def fake_local_model(request, **_):
            self.assertEqual(request.full_url, "http://127.0.0.1:11434/api/generate")
            settings = json.loads(request.data)
            self.assertIn("Spanish", settings["system"])
            return io.BytesIO(b'{"response":"Documento traducido"}')

        with patch.dict("os.environ", {"PAPERWORK_TRANSLATION_MODEL": "test-model"}), patch("conversions.urlopen", fake_local_model):
            doc = Document(io.BytesIO(self.process("translate", {"language":"Spanish"})))
        self.assertEqual(doc.paragraphs[0].text, "Documento traducido")


if __name__ == "__main__":
    unittest.main(verbosity=2)
