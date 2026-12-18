import io
import json
import logging
import os
import re
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import BadZipFile

ROOT = Path(__file__).resolve().parent
if sys.prefix == sys.base_prefix and (ROOT / ".deps").is_dir():
    sys.path.insert(0, str(ROOT / ".deps"))

import pymupdf as pdf
from flask import Flask, jsonify, request, send_file
from PIL import UnidentifiedImageError, Image
from werkzeug.utils import secure_filename

from conversions import (compare, fetch_html, html_to_pdf, markdown, markdown_or_code_to_pdf,
                         office_export, office_to_pdf, translate)
from pdf_tools import (MAX_PAGES, ToolError, apply_text_edits, archive, assemble, compress, document_page, edit_document,
                       editable_runs, form_suggestions,
                       image_pdf, jpeg, jpg_export, numeric, ocr_dir, page_range, pdfa, read_pdf, render,
                       save, searchable, stamp, subset, summary)

trusted_hosts = ["localhost", "127.0.0.1", "[::1]"]
if os.environ.get("VERCEL"):
    trusted_hosts.append(".vercel.app")
    if vercel_url := os.environ.get("VERCEL_URL"):
        trusted_hosts.append(vercel_url)

app = Flask(__name__, static_folder="public", static_url_path="/static")
app.config.update(MAX_CONTENT_LENGTH=510 * 1024 * 1024, MAX_FORM_PARTS=240,
                  MAX_FORM_MEMORY_SIZE=1_000_000, TRUSTED_HOSTS=trusted_hosts)
Image.MAX_IMAGE_PIXELS = 45_000_000

PDF_TOOLS = set("""merge split compress pdf-word pdf-excel pdf-powerpoint edit organize rotate extract remove
pdf-jpg pdfa crop numbers watermark forms repair ocr protect unlock sign redact compare markdown summarize
translate workflow""".split())
IMAGE_TOOLS = {"image-pdf", "scan"}
OFFICE_TOOLS = {"word-pdf", "excel-pdf", "powerpoint-pdf"}
WORKFLOW_TOOLS = {"compress", "repair", "ocr", "rotate", "numbers"}


@app.before_request
def guard_local_processing():
    if request.method != "POST":
        return None
    origin = request.headers.get("Origin")
    if request.headers.get("Sec-Fetch-Site") == "cross-site" or (origin and urlsplit(origin).netloc != request.host):
        return jsonify(error="Open Paperwork directly to process files."), 403
    return None


@app.after_request
def response_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' blob: data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(413)
def too_large(_):
    return jsonify(error="Keep the combined upload below 100 MB."), 413


@app.errorhandler(ToolError)
def invalid_file(error):
    return jsonify(error=str(error)), 422


@app.errorhandler(Exception)
def failed(error):
    from werkzeug.exceptions import HTTPException
    if isinstance(error, HTTPException):
        return jsonify(error=error.description), error.code
    if isinstance(error, (BadZipFile, UnidentifiedImageError, Image.DecompressionBombError)):
        return jsonify(error="This file does not match the selected format or is too large to decode."), 422
    if isinstance(error, (ValueError, RuntimeError, TypeError)):
        app.logger.warning("Document operation rejected: %s", type(error).__name__)
        return jsonify(error="This file or setting could not be processed. Check the file format and try again."), 422
    app.logger.exception("Document processing failed")
    return jsonify(error="Processing stopped unexpectedly. Try a smaller file or different settings."), 500


@app.get("/")
def home():
    return app.send_static_file("index.html")


@app.get("/api/capabilities")
def capabilities():
    try:
        ocr_dir("eng")
        ocr = True
    except ToolError:
        ocr = False
    return jsonify(ocr=ocr, translation=bool(os.environ.get("PAPERWORK_TRANSLATION_MODEL")))


def create_sample():
    with pdf.open() as doc:
        for i, (title, detail) in enumerate([
            ("Project brief", "Prepare document drafts and combine supporting material."),
            ("Milestones", "Review the first draft before the end of the week."),
            ("Notes", "Archive the final PDF and share the approved copy."),
        ], 1):
            page = doc.new_page()
            page.draw_rect(pdf.Rect(0, 0, 595, 12), color=None, fill=(.10, .40, .31))
            page.insert_text((56, 100), title, fontsize=29, fontname="hebo", color=(.10, .22, .18))
            page.insert_text((56, 146), detail, fontsize=12)
            page.insert_text((56, 790), f"Paperwork sample  /  {i}", fontsize=10, color=(.27, .36, .32))
        return save(doc)


@app.get("/api/sample")
def sample():
    return send_file(io.BytesIO(create_sample()), mimetype="application/pdf", download_name="sample-project.pdf")


@app.post("/api/preview")
def preview():
    item = request.files.get("file")
    if not item:
        raise ToolError("Choose a PDF to preview.")
    with read_pdf(item.read(), request.form.get("password", "")) as doc:
        page = document_page(doc, int(numeric(request.form.get("page", 0), 0, len(doc)-1)))
        try:
            edits = json.loads(request.form.get("replacements", "[]"))
        except ValueError:
            raise ToolError("The text preview settings are invalid.") from None
        if not isinstance(edits, list) or len(edits) > 200 or any(not isinstance(edit, dict) for edit in edits):
            raise ToolError("The text preview settings are invalid.")
        apply_text_edits(page, edits)
        response = send_file(io.BytesIO(jpeg(render(page, 115), 88)), mimetype="image/jpeg")
        response.headers["X-Page-Count"] = str(len(doc))
        return response


@app.post("/api/text")
def inspect_page_text():
    item = request.files.get("file")
    if not item:
        raise ToolError("Choose a PDF to read its text.")
    with read_pdf(item.read()) as doc:
        page = document_page(doc, int(numeric(request.form.get("page", 0), 0, len(doc)-1)))
        runs = editable_runs(page)
        return jsonify(runs=[{"id":key, "text":run["text"], "rect":run["rect"], "size":run["size"],
                              "color":f"#{run['color']:06x}", "flags":run["flags"]}
                             for key, run in runs.items()], width=page.rect.width)


@app.post("/api/inspect")
def inspect_document():
    item = request.files.get("file")
    if not item:
        raise ToolError("Choose a PDF to inspect.")
    with read_pdf(item.read()) as doc:
        fields = []
        for n, page in enumerate(doc, 1):
            for field in page.widgets() or ():
                if field.field_type in (pdf.PDF_WIDGET_TYPE_BUTTON, pdf.PDF_WIDGET_TYPE_SIGNATURE):
                    continue
                fields.append({"id":str(field.xref), "page":n, "name":field.field_label or field.field_name,
                               "value":field.field_value, "type":field.field_type_string,
                               "choices":field.choice_values or []})
        suggestions = form_suggestions(doc) if request.form.get("suggest") == "yes" else []
        return jsonify(pages=len(doc), fields=fields, suggestions=suggestions)


def sign_certificate(blob, cert, options, work):
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers
    path = work / "certificate.p12"
    path.write_bytes(cert)
    signer = signers.SimpleSigner.load_pkcs12(str(path), passphrase=str(options.get("certificate_password") or "").encode())
    if signer is None:
        raise ToolError("The certificate or its password could not be read.")
    writer = IncrementalPdfFileWriter(io.BytesIO(blob))
    result = signers.sign_pdf(writer, signature_meta=signers.PdfSignatureMetadata(field_name="PaperworkSignature"),
                              signer=signer)
    return result.getvalue()


def pdf_job(tool, docs, options, assets, work):
    doc = docs[0]
    count = len(doc)
    if tool in {"merge", "organize"}:
        order = options.get("order") if tool == "organize" else None
        return assemble(docs, order), "pdf"
    if tool == "split":
        ranges = str(options.get("ranges") or "").strip()
        chunks = [part for part in re.split(r"[,;]", ranges) if part.strip()] if ranges else list(map(str, range(1,count+1)))
        if not 0 < len(chunks) <= MAX_PAGES:
            raise ToolError("Enter at least one page range and no more than 500 ranges.")
        outputs = []
        for i, chunk in enumerate(chunks, 1):
            with pdf.open() as out:
                indices = page_range(chunk, count)
                out.insert_pdf(doc, from_page=indices[0], to_page=indices[-1])
                outputs.append((f"part-{i:03}.pdf", save(out)))
        return (outputs[0][1], "pdf") if len(outputs) == 1 else (archive(outputs), "zip")
    if tool in {"extract", "remove", "rotate"}:
        indices = page_range(options.get("pages"), count, default_all=tool == "rotate")
        if tool == "rotate":
            angle = int(numeric(options.get("angle", 90), 90, 270))
            if angle not in (90, 180, 270):
                raise ToolError("Choose a quarter-turn rotation.")
            for i in indices:
                doc[i].set_rotation((doc[i].rotation + angle) % 360)
            return save(doc), "pdf"
        if not indices:
            raise ToolError("Choose one or more page numbers.")
        return subset(doc, indices if tool == "extract" else [i for i in range(count) if i not in indices]), "pdf"
    if tool == "compress":
        return compress(doc, options.get("level", "balanced")), "pdf"
    if tool in {"watermark", "numbers"}:
        return stamp(doc, options, tool, assets.get("image")), "pdf"
    if tool in {"edit", "forms", "sign", "redact", "crop"}:
        result = edit_document(doc, options, tool, assets)
        if tool == "sign" and assets.get("certificate"):
            result = sign_certificate(result, assets["certificate"], options, work)
        return result, "pdf"
    if tool == "repair":
        return save(doc), "pdf"
    if tool == "unlock":
        return save(doc, encryption=pdf.PDF_ENCRYPT_NONE), "pdf"
    if tool == "protect":
        password = str(options.get("password") or "")
        if not password or len(password.encode()) > 127:
            raise ToolError("Enter a nonempty password under 128 UTF-8 bytes.")
        return save(doc, encryption=pdf.PDF_ENCRYPT_AES_256, owner_pw=password, user_pw=password,
                    permissions=pdf.PDF_PERM_ACCESSIBILITY | pdf.PDF_PERM_PRINT), "pdf"
    if tool == "ocr":
        return searchable(doc, options), "pdf"
    if tool == "pdf-jpg":
        return jpg_export(doc, options)
    if tool == "pdfa":
        return pdfa(doc), "pdf"
    if tool == "compare":
        return compare(docs), "zip"
    if tool == "markdown":
        return markdown(doc, options), "md"
    if tool == "summarize":
        return summary(doc, int(numeric(options.get("length", 6), 3, 20))), "md"
    if tool == "translate":
        return translate(doc, options.get("language")), "docx"
    if tool in {"pdf-word", "pdf-excel", "pdf-powerpoint"}:
        return office_export(doc, options, tool[4:])
    if tool == "workflow":
        steps = options.get("steps", [])
        if not isinstance(steps, list) or not 1 <= len(steps) <= 8 or any(step not in WORKFLOW_TOOLS for step in steps):
            raise ToolError("Build a workflow with one to eight supported steps.")
        result = save(doc)
        for step in steps:
            with read_pdf(result) as current:
                result, _ = pdf_job(step, [current], {}, {}, work)
        return result, "pdf"
    raise ToolError("Choose a PDF tool.")


@app.post("/api/process/<tool>")
def process(tool):
    limits = {"merge":(2,30), "organize":(1,12), "compare":(2,2),
              "image-pdf":(1,30), "scan":(1,30), "html-pdf":(0,1), "markdown-pdf":(0,1)}
    if tool not in PDF_TOOLS | IMAGE_TOOLS | OFFICE_TOOLS | {"html-pdf", "markdown-pdf"}:
        raise ToolError("Choose a PDF tool.")
    low, high = limits.get(tool, (1,1))
    uploads = request.files.getlist("files")
    if not low <= len(uploads) <= high:
        raise ToolError(f"Choose {low} file." if low == high == 1 else f"Choose between {low} and {high} files.")
    try:
        options = json.loads(request.form.get("options", "{}"))
    except ValueError:
        raise ToolError("The operation settings are invalid.") from None
    if not isinstance(options, dict):
        raise ToolError("The operation settings are invalid.")
    assets = {item.name: item.read() for name, item in request.files.items() if name != "files"}
    files = [(secure_filename(item.filename or "") or "document", item.read()) for item in uploads]
    if sum(len(blob) for _, blob in files) + sum(map(len, assets.values())) > 500 * 1024 * 1024:
        raise ToolError("Keep the combined files below 500 MB.")
    default_name = secure_filename(str(options.get("title") or ""))[:75] or ("document" if tool == "markdown-pdf" else "web-page")
    basename = Path(files[0][0]).stem[:75] if files else default_name
    with tempfile.TemporaryDirectory(prefix="paperwork-") as temporary, ExitStack() as stack:
        work = Path(temporary)
        if tool in PDF_TOOLS:
            docs = [stack.enter_context(read_pdf(blob, options.get("password", "") if tool == "unlock" else "")) for _, blob in files]
            result, ext = pdf_job(tool, docs, options, assets, work)
            if tool == "compress" and len(files[0][1]) < len(result):
                result = files[0][1]
        elif tool in IMAGE_TOOLS:
            result, ext = image_pdf(files, options), "pdf"
        elif tool in OFFICE_TOOLS:
            result, ext = office_to_pdf(*files[0], work, tool.removesuffix("-pdf")), "pdf"
        elif tool == "markdown-pdf":
            filename, blob = files[0] if files else (secure_filename(str(options.get("filename") or "")), b"")
            result, ext = markdown_or_code_to_pdf(blob, filename, options), "pdf"
        else:
            blob = files[0][1] if files else fetch_html(str(options.get("url", "")))
            result, ext = html_to_pdf(blob), "pdf"
    return send_file(io.BytesIO(result), as_attachment=True, download_name=f"{basename}-{tool}.{ext}")


if __name__ == "__main__":
    from waitress import serve
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("waitress.queue").setLevel(logging.ERROR)
    port = int(os.environ.get("PAPERWORK_PORT", "8765"))
    print(f"Paperwork is running at http://127.0.0.1:{port}", flush=True)
    # PyMuPDF's native document operations must run on a single thread.
    serve(app, host="127.0.0.1", port=port, threads=1, max_request_body_size=app.config["MAX_CONTENT_LENGTH"])
