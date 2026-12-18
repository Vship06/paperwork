# Paperwork

Paperwork is a local web app for organizing, editing, securing, and converting PDFs. It serves a browser interface and a document-processing API on your computer.

## Run locally

On the original Windows workspace, run `./start-paperwork.ps1` from PowerShell. Open [Paperwork](http://127.0.0.1:8765) while that terminal is running. Use `PAPERWORK_PORT` to choose another port.

For a fresh checkout, install Python 3.11 or later and create a virtual environment.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, replace `.\.venv\Scripts\python.exe` with `.venv/bin/python`. Paperwork binds to loopback. It keeps uploaded files in job-scoped memory and temporary storage, and clears its temporary directory when the job ends. The browser retains generated results until you leave the tool or replace the result. The combined local file limit is 500 MB and the PDF page limit is 500.

## Processing options

- **Office to PDF.** Put LibreOffice on your PATH for full page and slide rendering and support for legacy Office formats. The built-in converters handle basic DOCX text and tables, XLSX cell values, and PPTX text and pictures.
- **PDF to Office.** Word conversion uses pdf2docx. Excel detects tables and otherwise exports each line to a row. PowerPoint offers editable text and image layout or full-page images for visual fidelity. Complex layouts can need manual cleanup.
- **Edit PDF.** In Edit existing text mode, select text directly on the page. Press Enter to apply or Escape to cancel. Longer replacements fit the available space, and unavailable fonts use a fallback. Scanned pages and text saved as outlines can accept added text.
- **OCR.** Put `eng.traineddata` in `.models/`, or point `TESSDATA_PREFIX` at the folder containing recognition models. Add `deu`, `fra`, `hin`, or `spa` model files for those languages. [Tesseract language models](https://github.com/tesseract-ocr/tessdata_fast)
- **HTML to PDF.** Uses Chrome, Edge, or Chromium with scripts disabled. Chromium prints the supplied HTML and inline styles with remote assets blocked. URL mode retrieves the primary public HTML document. Set `PAPERWORK_CHROME` if the browser executable lives in a custom location.
- **Markdown & Code to PDF.** Converts uploaded `.md`, `.txt`, or source code files—or text written directly in the live editor—into styled PDFs (Clean Paper, Editorial Serif, or Dark Slate themes) with optional line numbers via headless Chromium (falling back to ReportLab if no browser is present).
- **Translate.** Run Ollama locally and set `PAPERWORK_TRANSLATION_MODEL` to an installed model ID before starting Paperwork. The tool returns a Word document with translated text. It requires a text layer, which you can add using OCR.
- **Sign.** You can place typed, drawn, or uploaded signatures. To apply a cryptographic signature, provide a PKCS#12 certificate and its password. Signing requests and third-party identity verification are outside this build.
- **PDF/A.** Creates rasterized PDF/A-2b output with an embedded sRGB profile and PDF/A identification metadata. Page visuals are preserved at 160 DPI. Use an external validator for an archival acceptance check.
- **Redaction.** Exports a rewritten PDF with applied redactions and cleans metadata and attachments. Review the exported result before distribution, including other visible occurrences of the sensitive information.
- **Workflows.** Assemble and reorder up to eight operations from compress, repair, OCR, rotation, and page numbering. The selected steps are saved in the browser.

Run `python smoke_test.py` with the app's Python to check the core tools using generated documents. The OCR check requires the English language model. With the preview server running, run `python audit_test.py` for a browser pass through all 35 tool entries and `python browser_test.py` for desktop and mobile checks, including editing and resizing. The feature audit writes its results to `.test-output/feature-audit.json`.

PDF rendering and manipulation use PyMuPDF, which is dual-licensed under AGPL and a commercial license. Review the applicable license before distributing or hosting Paperwork. Manrope is distributed under the SIL Open Font License included with the font.
