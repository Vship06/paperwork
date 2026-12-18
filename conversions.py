import difflib
import html
import http.client
import io
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen
from zipfile import ZipFile

import pymupdf as pdf
from docx import Document
from openpyxl import Workbook, load_workbook
from PIL import Image, ImageChops, ImageDraw
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Pt
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from pdf_tools import ToolError, archive, jpeg, numeric, page_text, render, save


def bytes_from(document):
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def office_export(doc, options, target):
    if target == "word":
        from pdf2docx import Converter
        if options.get("ocr") == "yes" and any(not page.get_text().strip() for page in doc):
            result = Document()
            for i, page in enumerate(doc):
                if i:
                    result.add_page_break()
                for line in page_text(page, options).splitlines():
                    result.add_paragraph(line)
            return bytes_from(result), "docx"
        output = io.BytesIO()
        converter = Converter(stream=save(doc))
        try:
            converter.convert(output, ignore_page_error=False)
        finally:
            converter.close()
        return output.getvalue(), "docx"
    if target == "excel":
        result = Workbook()
        result.remove(result.active)
        for n, page in enumerate(doc, 1):
            sheet = result.create_sheet(f"Page {n}")
            tables = page.find_tables().tables if page.get_text().strip() else []
            if tables:
                rows = [row for table in tables for row in [*table.extract(), []]]
            else:
                rows = [[line] for line in page_text(page, options).splitlines()]
            for row in rows:
                sheet.append(row)
                for cell in sheet[sheet.max_row]:
                    if isinstance(cell.value, str):
                        cell.data_type = "s"
            sheet.column_dimensions["A"].width = 42 if tables else 82
        return bytes_from(result), "xlsx"

    result = Presentation()
    first = doc[0].rect
    scale = min(1440 / max(first.width, first.height), 1)
    result.slide_width, result.slide_height = Pt(max(first.width * scale, 72)), Pt(max(first.height * scale, 72))
    for page in doc:
        slide = result.slides.add_slide(result.slide_layouts[6])
        scale = min(result.slide_width / Pt(page.rect.width), result.slide_height / Pt(page.rect.height))
        offset_x = (result.slide_width - Pt(page.rect.width * scale)) / 2
        offset_y = (result.slide_height - Pt(page.rect.height * scale)) / 2
        def bounds(rect):
            return (int(offset_x + Pt(rect.x0 * scale)), int(offset_y + Pt(rect.y0 * scale)),
                    Pt(max(rect.width * scale, 1)), Pt(max(rect.height * scale, 1)))
        if options.get("layout") == "visual" or page.rotation:
            slide.shapes.add_picture(io.BytesIO(jpeg(render(page))), *bounds(page.rect))
            continue
        recognized = not page.get_text().strip() and options.get("ocr") == "yes"
        blocks = page.get_text("dict")["blocks"]
        if recognized:
            box = slide.shapes.add_textbox(*bounds(page.rect + (18, 18, -18, -18)))
            box.text_frame.text = page_text(page, options)
            continue
        for block in blocks:
            if block["type"] == 1:
                with Image.open(io.BytesIO(block["image"])) as source:
                    converted = io.BytesIO()
                    source.convert("RGBA").save(converted, format="PNG")
                slide.shapes.add_picture(converted, *bounds(pdf.Rect(block["bbox"])))
            elif block["type"] == 0:
                for line in block["lines"]:
                    for span in line["spans"]:
                        rect = pdf.Rect(span["bbox"])
                        rect.x1 += 5
                        box = slide.shapes.add_textbox(*bounds(rect))
                        frame = box.text_frame
                        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
                        run = frame.paragraphs[0].add_run()
                        run.text, run.font.size = span["text"], Pt(max(span["size"] * scale, 1))
                        run.font.bold = bool(span["flags"] & 16)
                        run.font.italic = bool(span["flags"] & 2)
    return bytes_from(result), "pptx"


def check_office_archive(blob):
    with ZipFile(io.BytesIO(blob)) as container:
        if sum(item.file_size for item in container.infolist()) > 220_000_000:
            raise ToolError("This Office document is too large after expansion.")


def office_to_pdf(filename, blob, work, kind):
    suffix = Path(filename).suffix.lower()
    if suffix in {".docx", ".pptx", ".xlsx", ".odt", ".ods", ".odp"}:
        check_office_archive(blob)
    office = shutil.which("soffice") or next((str(path) for path in [
        Path("C:/Program Files/LibreOffice/program/soffice.com"),
        Path("C:/Program Files/LibreOffice/program/soffice.exe"),
        Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"),
    ] if path.is_file()), None)
    if office:
        src = work / ("document" + suffix)
        src.write_bytes(blob)
        subprocess.run([office, f"-env:UserInstallation={(work / 'office-profile').as_uri()}", "--headless",
                        "--convert-to", "pdf", "--outdir", str(work), str(src)],
                       capture_output=True, timeout=90, check=False)
        target = work / "document.pdf"
        if target.is_file():
            return target.read_bytes()
    modern = {"word":".docx","excel":".xlsx","powerpoint":".pptx"}[kind]
    if suffix != modern:
        raise ToolError(f"Install LibreOffice for {suffix or 'this format'} conversion, or save the file as {modern}.")
    source = io.BytesIO(blob)
    if kind == "powerpoint":
        slides = Presentation(source)
        with pdf.open() as result:
            for slide in slides.slides:
                page = result.new_page(width=slides.slide_width / 12700, height=slides.slide_height / 12700)
                for shape in slide.shapes:
                    x, y, w, h = [v / 12700 for v in (shape.left, shape.top, shape.width, shape.height)]
                    rect = pdf.Rect(x, y, x+w, y+h)
                    if rect.is_empty:
                        continue
                    if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                        page.insert_image(rect, stream=shape.image.blob)
                    elif shape.has_text_frame and shape.text.strip():
                        size = 16
                        while size >= 6 and page.insert_textbox(rect, shape.text, fontsize=size, fontname="china-s") < 0:
                            size -= 2
            if not len(result):
                raise ToolError("The presentation has no slides.")
            return save(result)

    output = io.BytesIO()
    styles = getSampleStyleSheet()
    def paragraph(text, style="BodyText"):
        return Paragraph(html.escape("" if text is None else str(text)).replace("\n", "<br/>"), styles[style])
    def make_table(rows, width):
        rows = [[paragraph(v) for v in row] for row in rows]
        table = LongTable(rows, colWidths=[width / len(rows[0])] * len(rows[0]))
        table.setStyle(TableStyle([("GRID", (0,0),(-1,-1), .3, colors.HexColor("#a9b5b0")),
                                  ("VALIGN",(0,0),(-1,-1),"TOP")]))
        return table
    story = []
    if kind == "word":
        from docx.table import Table
        from docx.text.paragraph import Paragraph as WordParagraph
        document = Document(source)
        for child in document.element.body:
            if child.tag.endswith("}p"):
                p = WordParagraph(child, document)
                if p.text.strip():
                    style = "Heading2" if p.style and p.style.name.startswith("Heading") else "BodyText"
                    story.extend([paragraph(p.text, style), Spacer(1, 6)])
            elif child.tag.endswith("}tbl"):
                table = Table(child, document)
                rows = [[cell.text for cell in row.cells] for row in table.rows]
                if rows and rows[0]:
                    width = max(map(len, rows))
                    story.extend([make_table([row + [""] * (width-len(row)) for row in rows], 510), Spacer(1, 10)])
        size = (595, 842)
    else:
        sheets = load_workbook(source, data_only=True, read_only=True)
        try:
            from reportlab.platypus import PageBreak
            for sheet in sheets:
                if (sheet.max_row or 0) * (sheet.max_column or 0) > 100_000:
                    raise ToolError("Use LibreOffice for conversion of large sheets.")
                rows = list(sheet.values)
                if not rows or not rows[0]:
                    continue
                for first in range(0, len(rows[0]), 10):
                    if story:
                        story.append(PageBreak())
                    story.append(paragraph(sheet.title, "Heading2"))
                    story.append(make_table([row[first:first + 10] for row in rows], 760))
        finally:
            sheets.close()
        size = (842, 595)
    if not story:
        raise ToolError("There is no convertible content. LibreOffice supports more Office layouts.")
    SimpleDocTemplate(output, pagesize=size, leftMargin=32, rightMargin=32, topMargin=32, bottomMargin=32).build(story)
    return output.getvalue()


def fetch_html(url):
    for _ in range(5):
        address = urlsplit(url)
        if (address.scheme not in {"http", "https"} or not address.hostname or address.username
                or address.password or address.port not in {None, 80, 443}):
            raise ToolError("Enter a public HTTP or HTTPS web address.")
        port = address.port or (443 if address.scheme == "https" else 80)
        try:
            ips = {info[4][0] for info in socket.getaddrinfo(address.hostname, port, type=socket.SOCK_STREAM)}
        except socket.gaierror:
            raise ToolError("The website address could not be resolved.") from None
        if not ips or not all(ipaddress.ip_address(ip).is_global for ip in ips):
            raise ToolError("The website address must resolve to a public server.")
        connection = (http.client.HTTPSConnection if address.scheme == "https" else http.client.HTTPConnection)(
            address.hostname, port, timeout=12)
        # Connect to the validated address, keeping hostname verification for TLS.
        connection._create_connection = lambda _, timeout, source_address: socket.create_connection(
            (sorted(ips)[0], port), timeout, source_address)
        try:
            path = address.path or "/"
            if address.query:
                path += "?" + address.query
            connection.request("GET", path, headers={"Accept":"text/html", "User-Agent":"Paperwork/1.0"})
            response = connection.getresponse()
            if response.status in {301, 302, 303, 307, 308} and response.getheader("Location"):
                url = urljoin(url, response.getheader("Location"))
                continue
            if response.status != 200 or "html" not in response.getheader("Content-Type", "").lower():
                raise ToolError("That address did not return a public HTML page.")
            blob = response.read(5_000_001)
            if len(blob) > 5_000_000:
                raise ToolError("Use an HTML page under 5 MB.")
            return blob
        except ssl.SSLCertVerificationError:
            raise ToolError("The website’s HTTPS certificate could not be verified.") from None
        except (OSError, http.client.HTTPException):
            raise ToolError("The website could not be reached.") from None
        finally:
            connection.close()
    raise ToolError("The website redirects too many times.")


def find_browser():
    return (os.environ.get("PAPERWORK_CHROME") or shutil.which("chromium") or shutil.which("google-chrome")
            or next((str(path) for path in [
                Path("C:/Program Files/Google/Chrome/Application/chrome.exe"),
                Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
                Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            ] if path.is_file()), None))


def html_to_pdf(blob, *, page_size="A4", margin="12mm"):
    from playwright.sync_api import sync_playwright
    if len(blob) > 5_000_000:
        raise ToolError("Use an HTML file under 5 MB.")
    browser_path = find_browser()
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(executable_path=browser_path, headless=True, timeout=15000)
        except Exception as error:
            raise ToolError("Install Chromium, Chrome, or Edge to print HTML.") from error
        with browser:
            context = browser.new_context(java_script_enabled=False, service_workers="block", offline=True)
            context.route("**/*", lambda route: route.abort())
            page = context.new_page()
            page.set_content(blob.decode("utf-8-sig", errors="replace"), wait_until="domcontentloaded", timeout=15000)
            return page.pdf(format=page_size, print_background=True, margin=dict.fromkeys(("top","bottom","left","right"), margin))


CODE_LANGUAGES = {
    ".py": "Python", ".pyw": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript JSX", ".jsx": "JavaScript JSX", ".html": "HTML", ".htm": "HTML",
    ".css": "CSS", ".scss": "SCSS", ".json": "JSON", ".yaml": "YAML", ".yml": "YAML", ".toml": "TOML",
    ".sql": "SQL", ".sh": "Shell", ".bash": "Shell", ".zsh": "Shell", ".ps1": "PowerShell",
    ".java": "Java", ".c": "C", ".h": "C Header", ".cpp": "C++", ".cc": "C++", ".hpp": "C++",
    ".cs": "C#", ".go": "Go", ".rs": "Rust", ".rb": "Ruby", ".php": "PHP", ".swift": "Swift",
    ".kt": "Kotlin", ".xml": "XML", ".ini": "Config", ".cfg": "Config", ".conf": "Config",
    ".diff": "Diff", ".patch": "Patch", ".r": "R", ".lua": "Lua", ".dart": "Dart",
}

_SYNTAX_KEYWORDS = (
    "async|await|break|case|catch|class|const|continue|def|default|del|elif|else|enum|except|export|"
    "extends|false|finally|fn|for|from|func|function|if|impl|import|in|interface|is|lambda|let|match|"
    "mut|new|none|null|or|and|not|package|pass|private|pub|public|raise|return|select|self|static|"
    "struct|super|switch|this|throw|true|try|type|typeof|undefined|using|val|var|void|while|with|yield|"
    "SELECT|FROM|WHERE|JOIN|LEFT|RIGHT|INNER|INSERT|INTO|VALUES|UPDATE|SET|DELETE|CREATE|TABLE|ORDER|BY|GROUP"
)

_TOKEN_RE = re.compile(
    r"(?P<comment>//[^\n]*|#[^\n]*|--[^\n]*|/\*[\s\S]*?\*/)"
    r"|(?P<string>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)"
    rf"|(?P<keyword>\b(?:{_SYNTAX_KEYWORDS})\b)"
    r"|(?P<number>\b0x[0-9a-fA-F]+\b|\b\d+(?:\.\d+)?\b)"
)


def _highlight_code(source):
    out = []
    pos = 0
    for match in _TOKEN_RE.finditer(source):
        if match.start() > pos:
            out.append(html.escape(source[pos:match.start()]))
        kind = match.lastgroup
        out.append(f'<span class="tok-{kind}">{html.escape(match.group(0))}</span>')
        pos = match.end()
    if pos < len(source):
        out.append(html.escape(source[pos:]))
    return "".join(out)


def _format_inline(text):
    placeholders = []
    def stash_code(match):
        placeholders.append(f"<code>{html.escape(match.group(1))}</code>")
        return f"\x00CODE{len(placeholders) - 1}\x00"

    text = re.sub(r"`([^`\n]+)`", stash_code, text)
    escaped = html.escape(text)
    def replace_link(match):
        label, target = match.group(1), html.unescape(match.group(2)).strip()
        if re.match(r"^(?:https?://|mailto:|#)", target, re.I):
            return f'<a href="{html.escape(target, quote=True)}">{label}</a>'
        return label

    escaped = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", replace_link, escaped)
    escaped = re.sub(r"\*\*([^\n*]+?)\*\*|__([^\n_]+?)__", lambda m: f"<strong>{m.group(1) or m.group(2)}</strong>", escaped)
    escaped = re.sub(r"~~([^\n~]+?)~~", r"<del>\1</del>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^\n*]+?)\*(?!\*)|(?<!\w)_([^\n_]+?)_(?!\w)", lambda m: f"<em>{m.group(1) or m.group(2)}</em>", escaped)
    for idx, snippet in enumerate(placeholders):
        escaped = escaped.replace(f"\x00CODE{idx}\x00", snippet)
    return escaped


def _markdown_to_html(source):
    lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = []
    i = 0
    n = len(lines)

    def is_table_sep(line):
        stripped = line.strip()
        return "|" in stripped and bool(re.fullmatch(r"\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?", stripped))

    def split_row(line):
        stripped = line.strip()
        if stripped.startswith("|"):
            stripped = stripped[1:]
        if stripped.endswith("|"):
            stripped = stripped[:-1]
        return [cell.strip() for cell in stripped.split("|")]

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        fence = re.match(r"^(`{3,}|~{3,})\s*([A-Za-z0-9_+.-]*)\s*$", stripped)
        if fence:
            marker, lang = fence.group(1), fence.group(2)
            i += 1
            code_lines = []
            while i < n and not re.match(rf"^{re.escape(marker[0])}{{{len(marker)},}}\s*$", lines[i].strip()):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            lang_badge = f'<div class="code-head">{html.escape(lang)}</div>' if lang else ""
            blocks.append(f'<div class="code-block">{lang_badge}<pre><code>{_highlight_code(chr(10).join(code_lines))}</code></pre></div>')
            continue
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", stripped)
        if heading:
            level = len(heading.group(1))
            blocks.append(f"<h{level}>{_format_inline(heading.group(2))}</h{level}>")
            i += 1
            continue
        if re.fullmatch(r"(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,}", stripped):
            blocks.append("<hr>")
            i += 1
            continue
        if stripped.startswith(">"):
            quote_lines = []
            while i < n and lines[i].strip().startswith(">"):
                quote_lines.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            blocks.append(f"<blockquote>{_markdown_to_html(chr(10).join(quote_lines))}</blockquote>")
            continue
        if i + 1 < n and "|" in line and is_table_sep(lines[i + 1]):
            headers = split_row(line)
            i += 2
            rows = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(split_row(lines[i]))
                i += 1
            head_html = "".join(f"<th>{_format_inline(cell)}</th>" for cell in headers)
            body_html = "".join(
                "<tr>" + "".join(f"<td>{_format_inline(row[c] if c < len(row) else '')}</td>" for c in range(len(headers))) + "</tr>"
                for row in rows
            )
            blocks.append(f"<table><thead><tr>{head_html}</tr></thead><tbody>{body_html}</tbody></table>")
            continue
        ul_match = re.match(r"^\s*[-*+]\s+(.+)$", line)
        ol_match = re.match(r"^\s*\d+\.\s+(.+)$", line)
        if ul_match or ol_match:
            ordered = bool(ol_match)
            tag = "ol" if ordered else "ul"
            pattern = r"^\s*\d+\.\s+(.+)$" if ordered else r"^\s*[-*+]\s+(.+)$"
            items = []
            while i < n and (m := re.match(pattern, lines[i])):
                item_text = m.group(1)
                task = re.match(r"^\[( |x|X)\]\s+(.*)$", item_text)
                if task:
                    checked = " checked" if task.group(1).lower() == "x" else ""
                    items.append(f'<li class="task"><input type="checkbox" disabled{checked}> <span>{_format_inline(task.group(2))}</span></li>')
                else:
                    items.append(f"<li>{_format_inline(item_text)}</li>")
                i += 1
            blocks.append(f"<{tag}>{''.join(items)}</{tag}>")
            continue
        para_lines = []
        while i < n and lines[i].strip():
            peek = lines[i].strip()
            if (re.match(r"^(?:`{3,}|~{3,}|#{1,6}\s|>)", peek)
                    or re.match(r"^\s*(?:[-*+]|\d+\.)\s+", lines[i])
                    or re.fullmatch(r"(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,}", peek)
                    or (i + 1 < n and "|" in lines[i] and is_table_sep(lines[i + 1]))):
                break
            para_lines.append(lines[i].strip())
            i += 1
        if para_lines:
            blocks.append(f"<p>{_format_inline(' '.join(para_lines))}</p>")
    return "\n".join(blocks)


def _code_to_html(source, language, line_numbers=True):
    lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if len(lines) > 1 and lines[-1] == "":
        lines.pop()
    rows = []
    for idx, line in enumerate(lines, 1):
        highlighted = _highlight_code(line) or "&nbsp;"
        num = f'<span class="ln">{idx}</span>' if line_numbers else ""
        rows.append(f'<div class="code-line">{num}<span class="lc">{highlighted}</span></div>')
    meta = f"{html.escape(language)} · {len(lines)} {'line' if len(lines) == 1 else 'lines'}"
    return f'<div class="code-file"><div class="code-head">{meta}</div><div class="code-body">{"".join(rows)}</div></div>'


def _detect_source_mode(text, filename, requested_mode):
    suffix = Path(filename or "").suffix.lower()
    language = CODE_LANGUAGES.get(suffix, "Source code")
    if requested_mode in {"markdown", "code"}:
        return requested_mode, language
    if suffix in CODE_LANGUAGES:
        return "code", language
    if suffix in {".md", ".markdown", ".mdx"}:
        return "markdown", language
    stripped = text.lstrip()
    if re.search(r"^#{1,6}\s+\S|^>\s+\S|^\s*[-*+]\s+\S|^```", stripped, re.M):
        return "markdown", language
    if re.search(r"^(?:def |class |import |from |function |const |let |var |package |#include\b|SELECT\b|<\?php|<!doctype)", stripped, re.M):
        return "code", "Code"
    return "markdown", language


def _reportlab_text_pdf(text, title, page_size):
    from reportlab.lib.pagesizes import A4, LETTER
    from reportlab.platypus import Preformatted
    output = io.BytesIO()
    styles = getSampleStyleSheet()
    story = []
    if title:
        story.extend([Paragraph(html.escape(title), styles["Heading1"]), Spacer(1, 10)])
    story.append(Preformatted(text, styles["Code"]))
    SimpleDocTemplate(output, pagesize=LETTER if page_size == "Letter" else A4,
                      leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=40).build(story)
    return output.getvalue()


def markdown_or_code_to_pdf(blob=b"", filename="", options=None):
    options = options or {}
    if blob:
        if len(blob) > 5_000_000:
            raise ToolError("Use a Markdown or code file under 5 MB.")
        if b"\x00" in blob[:8192]:
            raise ToolError("Choose a UTF-8 text, Markdown, or source code file.")
        text = blob.decode("utf-8-sig", errors="replace")
    else:
        text = str(options.get("content") or "")
        if len(text.encode("utf-8")) > 5_000_000:
            raise ToolError("Keep pasted Markdown or code under 5 MB.")
    if not text.strip():
        raise ToolError("Choose a file or enter Markdown or code to generate a PDF.")

    mode, language = _detect_source_mode(text, filename, options.get("mode", "auto"))
    theme = options.get("theme", "clean")
    if theme not in {"clean", "editorial", "dark"}:
        theme = "clean"
    page_size = "Letter" if options.get("page_size") == "Letter" else "A4"
    line_numbers = options.get("line_numbers", "yes") != "no"
    title = str(options.get("title") or "").strip()
    if not title and filename and mode == "code":
        title = Path(filename).name

    body = _code_to_html(text, language, line_numbers) if mode == "code" else _markdown_to_html(text)
    header = f'<header class="doc-title"><h1>{html.escape(title)}</h1></header>' if title else ""
    theme_css = {
        "clean": (
            "body{background:#fff;color:#1a2722;font-family:'Segoe UI',system-ui,-apple-system,sans-serif;}"
            "h1,h2,h3,h4{color:#113a30;}a{color:#176049;}blockquote{border-left:3px solid #176049;background:#f5f7f6;color:#354a42;}"
            "code,.code-block,.code-file{background:#f5f7f6;border-color:#dce5df;}.code-head{background:#e7f2eb;color:#113a30;}"
            "th{background:#f5f7f6;color:#113a30;}th,td{border-color:#dce5df;}"
            ".tok-comment{color:#5d6f68;font-style:italic}.tok-string{color:#176049}.tok-keyword{color:#245d9b;font-weight:600}.tok-number{color:#98521a}"
        ),
        "editorial": (
            "body{background:#fff;color:#1f2320;font-family:Georgia,'Times New Roman',serif;}"
            "h1,h2,h3,h4{font-family:'Segoe UI',system-ui,sans-serif;color:#18201c;}a{color:#176049;}"
            "blockquote{border-left:3px solid #8a9a92;background:#fafbfa;color:#44504a;font-style:italic;}"
            "code,.code-block,.code-file{background:#f6f7f6;border-color:#dfe5e1;}.code-head{background:#edf1ef;color:#27342e;}"
            "th{background:#f6f7f6;color:#18201c;}th,td{border-color:#dfe5e1;}"
            ".tok-comment{color:#66756e;font-style:italic}.tok-string{color:#176049}.tok-keyword{color:#70409c;font-weight:600}.tok-number{color:#98521a}"
        ),
        "dark": (
            "@page{background:#0f172a;}body{background:#0f172a;color:#e2e8f0;font-family:'Segoe UI',system-ui,-apple-system,sans-serif;}"
            "h1,h2,h3,h4{color:#f8fafc;}a{color:#5eead4;}hr{border-top-color:#334155;}"
            "blockquote{border-left:3px solid #2dd4bf;background:#1e293b;color:#cbd5e1;}"
            "code,.code-block,.code-file{background:#1e293b;border-color:#334155;color:#e2e8f0;}.code-head{background:#0b1322;color:#94a3b8;border-bottom-color:#334155;}"
            "th{background:#1e293b;color:#f8fafc;}th,td{border-color:#334155;}"
            ".ln{color:#64748b;border-right-color:#334155;}.tok-comment{color:#64748b;font-style:italic}.tok-string{color:#6ee7b7}"
            ".tok-keyword{color:#7dd3fc;font-weight:600}.tok-number{color:#fbbf24}"
        ),
    }[theme]

    document_html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><style>
@page {{ size: {page_size}; margin: 14mm; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; font-size: 10.5pt; line-height: 1.62; }}
.doc-title {{ border-bottom: 1.5px solid currentColor; opacity: .9; padding-bottom: 8px; margin-bottom: 18px; }}
.doc-title h1 {{ margin: 0; font-size: 18pt; letter-spacing: -.02em; }}
h1,h2,h3,h4,h5,h6 {{ margin: 1.25em 0 .45em; line-height: 1.25; break-after: avoid; }}
h1 {{ font-size: 19pt; }} h2 {{ font-size: 14.5pt; }} h3 {{ font-size: 12pt; }}
p,ul,ol,blockquote,table,.code-block,.code-file {{ margin: 0 0 .9em; }}
ul,ol {{ padding-left: 1.4em; }} li {{ margin: .25em 0; }}
li.task {{ list-style: none; margin-left: -1.1em; }}
blockquote {{ margin-left: 0; padding: 8px 14px; border-radius: 6px; }}
blockquote > :last-child {{ margin-bottom: 0; }}
hr {{ border: 0; border-top: 1px solid #cbd5e1; margin: 1.4em 0; }}
code {{ font-family: 'Cascadia Code','Consolas','Courier New',monospace; font-size: 9pt; padding: 1px 4px; border-radius: 4px; }}
.code-block,.code-file {{ border: 1px solid; border-radius: 8px; overflow: hidden; }}
.code-block {{ break-inside: avoid; }}
.code-head {{ font-family: 'Segoe UI',sans-serif; font-size: 8.5pt; font-weight: 700; padding: 6px 12px; border-bottom: 1px solid transparent; letter-spacing: .02em; }}
pre {{ margin: 0; padding: 12px; overflow-wrap: anywhere; white-space: pre-wrap; font-family: 'Cascadia Code','Consolas','Courier New',monospace; font-size: 8.75pt; line-height: 1.48; }}
.code-body {{ padding: 8px 0; font-family: 'Cascadia Code','Consolas','Courier New',monospace; font-size: 8.6pt; line-height: 1.48; }}
.code-line {{ display: flex; padding: 0 12px; break-inside: avoid; }}
.ln {{ width: 3.4em; flex: none; text-align: right; padding-right: 12px; margin-right: 12px; border-right: 1px solid #cbd5e1; user-select: none; opacity: .65; }}
.lc {{ flex: 1; min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; }}
table {{ width: 100%; border-collapse: collapse; font-size: 9.5pt; }}
th,td {{ border: 1px solid; padding: 6px 9px; text-align: left; vertical-align: top; }}
th {{ font-weight: 700; }}
{theme_css}
</style></head><body>{header}{body}</body></html>"""

    try:
        return html_to_pdf(document_html.encode("utf-8"), page_size=page_size, margin="14mm")
    except ToolError:
        return _reportlab_text_pdf(text, title, page_size)


def markdown(doc, options):
    if not any(page.get_text().strip() for page in doc) or options.get("ocr") == "yes":
        sections = [text for page in doc if (text := page_text(page, options))]
        if not sections:
            raise ToolError("There is no selectable text. Enable OCR for scanned pages.")
        if options.get("ocr") == "yes":
            return "\n\n---\n\n".join(sections).encode()
    if hasattr(doc, "to_markdown"):
        return doc.to_markdown().encode()
    return "\n\n---\n\n".join(page_text(page) for page in doc).encode()


def compare(docs):
    first, second = docs
    pixels = []
    report = ["# PDF comparison", "", f"Original pages: {len(first)}", f"Updated pages: {len(second)}", ""]
    for i in range(max(len(first), len(second))):
        old = first[i] if i < len(first) else None
        new = second[i] if i < len(second) else None
        before = page_text(old) if old else ""
        after = page_text(new) if new else ""
        difference = list(difflib.unified_diff(before.splitlines(), after.splitlines(), "Original", "Updated", lineterm=""))
        images = [Image.open(io.BytesIO(jpeg(render(page, 72)))) if page else None for page in (old, new)]
        width, height = (max(image.size[axis] for image in images if image) for axis in range(2))
        same_size = all(images) and images[0].size == images[1].size
        changed_bounds = ImageChops.difference(*images).convert("L").point(lambda value: 255 if value > 15 else 0).getbbox() if same_size else None
        changed = bool(changed_bounds) or not same_size
        report.extend([f"## Page {i+1}", "", "Visual changes detected." if changed else "Pages match visually.", ""])
        if difference:
            report.extend(["```diff", *difference, "```", ""])
        if changed:
            combined = Image.new("RGB", (width * 2 + 20, height), "#e8e8e8")
            for column, image in enumerate(images):
                if image:
                    offset = column * (width + 20)
                    combined.paste(image, (offset, 0))
                    if changed_bounds:
                        left, top, right, bottom = changed_bounds
                        ImageDraw.Draw(combined).rectangle((max(left-4,0)+offset,max(top-4,0),
                                                           min(right+4,width-1)+offset,min(bottom+4,height-1)),
                                                          outline="#ca441c", width=2)
            output = io.BytesIO()
            combined.save(output, format="JPEG", quality=88)
            pixels.append((f"pages/{i+1:03}.jpg", output.getvalue()))
    return archive([("comparison.md", "\n".join(report).encode()), *pixels])


def translate(doc, language):
    model = os.environ.get("PAPERWORK_TRANSLATION_MODEL")
    if not model:
        raise ToolError("Set PAPERWORK_TRANSLATION_MODEL to an installed local Ollama model, then restart Paperwork.")
    if language not in {"English", "Spanish", "French", "German", "Hindi", "Japanese", "Arabic"}:
        raise ToolError("Choose a translation language.")
    document = Document()
    texts = [text for page in doc if (text := page_text(page))]
    if not texts:
        raise ToolError("Run OCR before translating scanned pages.")
    if sum(map(len, texts)) > 60_000:
        raise ToolError("Split documents with more than 60,000 characters before translating.")
    for i, text in enumerate(texts):
        if i:
            document.add_page_break()
        for offset in range(0, len(text), 3500):
            body = json.dumps({"model": model, "stream": False,
                               "system": f"Translate the supplied document text into {language}. Return only the translation.",
                               "prompt": text[offset:offset+3500]}).encode()
            try:
                with urlopen(Request("http://127.0.0.1:11434/api/generate", data=body,
                                     headers={"Content-Type":"application/json"}), timeout=120) as response:
                    translated = json.loads(response.read(150_000)).get("response")
            except (OSError, ValueError) as error:
                raise ToolError("The local Ollama model did not respond. Check that Ollama is running and the model is installed.") from error
            if not translated:
                raise ToolError("The local model returned an empty translation.")
            for line in translated.splitlines():
                if line.strip():
                    document.add_paragraph(line.strip())
    return bytes_from(document)
