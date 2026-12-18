"""Run the browser feature audit against a started local Paperwork server."""
import io
import json
import os
import re
import time
from pathlib import Path
from zipfile import ZipFile

from app import create_sample, pdf, save
from conversions import bytes_from, find_browser
from docx import Document
from openpyxl import Workbook, load_workbook
from PIL import Image
from playwright.sync_api import expect, sync_playwright
from pptx import Presentation
from pptx.util import Inches

BASE = f"http://127.0.0.1:{os.environ.get('PAPERWORK_PORT', '8765')}"
OUT = Path(".test-output")
OUT.mkdir(exist_ok=True)
SAMPLE = create_sample()


def upload(name, blob):
    return {"name":name, "mimeType":"application/octet-stream", "buffer":blob}


def check_pdf(data, *, pages=None, text=None, rotation=None):
    with pdf.open(stream=data, filetype="pdf") as doc:
        assert doc.is_pdf
        if pages is not None:
            assert len(doc) == pages, len(doc)
        if text is not None:
            assert text in doc[0].get_text(), doc[0].get_text()
        if rotation is not None:
            assert doc[0].rotation == rotation


def require(condition, message="Unexpected export content"):
    assert condition, message


def run():
    word = Document()
    word.add_heading("Audit document")
    book = Workbook()
    book.active.append(["Audit table", 42, 0])
    slides = Presentation()
    slide = slides.slides.add_slide(slides.slide_layouts[6])
    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text = "Audit slide"
    with pdf.open() as source, pdf.open() as scan, pdf.open() as alternate, pdf.open(stream=SAMPLE, filetype="pdf") as locked:
        page = source.new_page()
        page.insert_text((70, 110), "Audit scanned document", fontsize=27)
        page.insert_text((70, 150), "Recognition should preserve the original page.", fontsize=16)
        target = scan.new_page()
        target.insert_image(target.rect, pixmap=page.get_pixmap(matrix=pdf.Matrix(2,2)))
        target.insert_text((40, 810), "Native selectable descriptive footer", fontsize=12)
        scanned = save(scan)
        alternate.new_page().insert_text((75, 110), "Updated audit document")
        newer = save(alternate)
        encrypted = locked.tobytes(encryption=pdf.PDF_ENCRYPT_AES_256, owner_pw="audit-key", user_pw="audit-key")
    picture = io.BytesIO()
    Image.new("RGB", (100, 75), "#176049").save(picture, format="PNG")

    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=find_browser(), headless=True)
        page = browser.new_page(viewport={"width":1440, "height":900}, accept_downloads=True)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE)
        live_catalog = set(page.locator(".tool-card").evaluate_all(
            "cards => cards.map(card => card.getAttribute('href').split('/').pop())"))
        reports = {}

        def tool(slug, *, files=None, setup=None, validation, blocked=None):
            start = time.monotonic()
            try:
                page.goto(f"{BASE}/#tool/{slug}")
                picker = page.locator("#file")
                picker.wait_for(state="attached")
                uploads = [upload("sample.pdf", SAMPLE)] if files is None else files
                if uploads:
                    picker.set_input_files(uploads)
                if setup:
                    setup()
                page.locator("#run").click()
                outcome = page.locator("#output a, .job-message.error").first
                outcome.wait_for(timeout=45000)
                if outcome.evaluate("node => node.matches('.error')"):
                    message = outcome.inner_text()
                    assert blocked and blocked in message, message
                    result = {"status":"dependency unavailable","detail":message}
                else:
                    with page.expect_download() as event:
                        outcome.click()
                    validation(Path(event.value.path()).read_bytes())
                    result = {"status":"passed"}
            except Exception as error:
                result = {"status":"failed","detail":str(error).split("Aria snapshot:", 1)[0][:600]}
                page.screenshot(path=str(OUT / f"audit-failed-{slug}.png"))
            result["seconds"] = round(time.monotonic() - start, 2)
            reports[slug] = result
            print(slug, result, flush=True)

        def fill(**values):
            for key, value in values.items():
                target = page.locator(f"#option-{key}")
                if target.evaluate("node => node.tagName === 'SELECT'"):
                    target.select_option(value)
                else:
                    target.fill(value)

        def place(action, **values):
            expect(page.get_by_role("heading", name="Page preview")).to_be_visible()
            fill(**{"action":action, **values})
            page.locator("#place-center").click()

        def drag_area():
            image = page.locator("#page-image")
            expect(image).to_have_attribute("src", re.compile("^blob:"))
            image.evaluate("element => element.decode()")
            frame = page.locator("#paper")
            frame.scroll_into_view_if_needed()
            rect = frame.bounding_box()
            page.mouse.move(rect["x"] + rect["width"] * .08, rect["y"] + rect["height"] * .06)
            page.mouse.down()
            page.mouse.move(rect["x"] + rect["width"] * .64, rect["y"] + rect["height"] * .2, steps=4)
            page.mouse.up()

        def zip_check(data, callback):
            with ZipFile(io.BytesIO(data)) as bundle:
                callback(bundle)

        def organize():
            expect(page.locator(".order-page")).to_have_count(3)
            page.get_by_role("button", name="Move page earlier").nth(1).click()
            page.get_by_role("button", name="Duplicate page").first.click()

        def workflow():
            fill(step="rotate")
            page.get_by_role("button", name="Add step").click()

        def archive_pdf(data):
            check_pdf(data, pages=3)
            (OUT / "audit-archive.pdf").write_bytes(data)

        def watermark_image():
            page.locator("#option-image").set_input_files(upload("stamp.png", picture.getvalue()))

        def assert_protected(data):
            with pdf.open(stream=data, filetype="pdf") as doc:
                assert doc.needs_pass and doc.authenticate("audit-key")

        def assert_redacted(data):
            with pdf.open(stream=data, filetype="pdf") as doc:
                assert "Project brief" not in doc[0].get_text()
                assert "Prepare document drafts" in doc[0].get_text()

        def assert_numbered(data):
            check_pdf(data,text="340")
            fill(start="341")
            expect(page.locator("#output a")).to_have_count(0)

        def assert_cropped(data):
            with pdf.open(stream=data, filetype="pdf") as doc:
                assert 310 < doc[0].rect.width < 350
                assert doc[1].rect.width == 595

        def assert_forms(data):
            with pdf.open(stream=data, filetype="pdf") as doc:
                assert next(doc[0].widgets()).field_name == "Audit field"

        def assert_image(data):
            with pdf.open(stream=data, filetype="pdf") as doc:
                assert len(doc) == 1 and len(doc[0].get_image_info()) == 1

        def assert_watermark_image(data):
            with pdf.open(stream=data, filetype="pdf") as doc:
                assert doc[0].get_image_info()

        def assert_xlsx(data):
            with io.BytesIO(data) as source:
                workbook = load_workbook(source, read_only=True)
                try:
                    assert workbook["Page 1"]["A1"].value == "Project brief"
                finally:
                    workbook.close()

        def assert_ocr(data):
            check_pdf(data, pages=1, text="Audit scanned document")
            with pdf.open(stream=data, filetype="pdf") as doc:
                assert doc[0].get_text().count("Native selectable descriptive footer") == 1

        tool("merge", files=[upload("sample.pdf", SAMPLE),upload("updated.pdf", newer)], validation=lambda data: check_pdf(data,pages=4))
        tool("split", setup=lambda: fill(ranges="1-2,3"),
             validation=lambda data: zip_check(data, lambda box: check_pdf(box.read("part-001.pdf"),pages=2)))
        tool("compress", validation=lambda data: (require(len(data) <= len(SAMPLE)), check_pdf(data,pages=3,text="Project brief")))
        tool("pdf-word", validation=lambda data: require("Project brief" in "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)))
        tool("pdf-excel", validation=assert_xlsx)
        tool("pdf-powerpoint", validation=lambda data: require(len(Presentation(io.BytesIO(data)).slides)==3))
        tool("edit", setup=lambda: place("text", **{"mark-text":"Browser audit insertion"}),
             validation=lambda data: check_pdf(data,text="Browser audit insertion"))
        tool("organize", setup=organize, validation=lambda data: check_pdf(data,pages=4,text="Milestones"))
        tool("rotate", setup=lambda: fill(pages="1",angle="270"), validation=lambda data: check_pdf(data,rotation=270))
        tool("extract", setup=lambda: fill(pages="2"), validation=lambda data: check_pdf(data,pages=1,text="Milestones"))
        tool("remove", setup=lambda: fill(pages="1"), validation=lambda data: check_pdf(data,pages=2,text="Milestones"))
        image_files = [upload("capture.png",picture.getvalue())]
        tool("scan", files=image_files, validation=assert_image)
        tool("word-pdf", files=[upload("audit.docx",bytes_from(word))], validation=lambda data: check_pdf(data,text="Audit document"))
        tool("excel-pdf", files=[upload("audit.xlsx",bytes_from(book))], validation=lambda data: check_pdf(data,text="Audit table"))
        tool("powerpoint-pdf", files=[upload("audit.pptx",bytes_from(slides))], validation=lambda data: check_pdf(data,text="Audit slide"))
        tool("image-pdf", files=image_files, validation=assert_image)
        tool("pdf-jpg", validation=lambda data: zip_check(data, lambda box: require(len(box.namelist())==3 and box.read("page-001.jpg").startswith(b"\xff\xd8"))))
        tool("html-pdf", files=[upload("audit.html",b"<!doctype html><h1>Audit HTML export</h1>")],
             validation=lambda data: check_pdf(data,text="Audit HTML export"))
        tool("markdown-pdf", files=[upload("audit.md",b"# Audit Markdown\n\nGenerated **from** Markdown.")],
             validation=lambda data: check_pdf(data,text="Audit Markdown"))
        tool("pdfa", validation=archive_pdf)
        tool("crop", setup=drag_area, validation=assert_cropped)
        tool("numbers", setup=lambda: fill(start="340",pages="1"), validation=assert_numbered)
        tool("watermark", setup=watermark_image, validation=assert_watermark_image)
        tool("forms", setup=lambda: place("text", **{"mark-text":"Audit field"}), validation=assert_forms)
        damaged = SAMPLE[:SAMPLE.rfind(b"startxref")] + b"startxref\n0\n%%EOF\n"
        tool("repair", files=[upload("damaged.pdf",damaged)], validation=lambda data: check_pdf(data,pages=3,text="Project brief"))
        tool("ocr", files=[upload("mixed.pdf",scanned)], validation=assert_ocr)
        tool("protect", setup=lambda: fill(password="audit-key"), validation=assert_protected)
        tool("unlock", files=[upload("protected.pdf",encrypted)], setup=lambda: fill(password="audit-key"),
             validation=lambda data: check_pdf(data,pages=3,text="Project brief"))
        tool("sign", setup=lambda: place("text", **{"mark-text":"Audit Signature"}),
             validation=lambda data: check_pdf(data,text="Audit Signature"))
        tool("redact", setup=lambda: fill(text="Project brief"), validation=assert_redacted)
        tool("compare", files=[upload("original.pdf",SAMPLE),upload("updated.pdf",newer)],
             validation=lambda data: zip_check(data, lambda box: require(b"Updated audit document" in box.read("comparison.md") and "pages/001.jpg" in box.namelist())))
        tool("markdown", validation=lambda data: require(b"Project brief" in data))
        tool("summarize", validation=lambda data: require(data.startswith(b"# Summary") and b"\n- " in data))
        tool("translate", blocked="PAPERWORK_TRANSLATION_MODEL", validation=lambda data: require(len(Document(io.BytesIO(data)).paragraphs)>0))
        tool("workflow", setup=workflow, validation=lambda data: check_pdf(data,pages=3,rotation=90))
        assert live_catalog == set(reports), (live_catalog - reports.keys(), reports.keys() - live_catalog)
        (OUT / "feature-audit.json").write_text(json.dumps(reports, indent=2), encoding="utf-8")
        browser.close()
        assert not errors, errors
        assert not [key for key, val in reports.items() if val["status"] == "failed"], reports


if __name__ == "__main__":
    run()
