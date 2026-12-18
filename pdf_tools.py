import io
import math
import re
from collections import Counter
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pymupdf as pdf
from PIL import Image, ImageCms, ImageOps

ROOT = Path(__file__).resolve().parent
MAX_PAGES = 500
MAX_PIXELS = 24_000_000


class ToolError(ValueError):
    pass


def read_pdf(data, password=""):
    try:
        doc = pdf.open(stream=data, filetype="pdf")
    except (pdf.FileDataError, RuntimeError, ValueError):
        raise ToolError("This file could not be read as a PDF.") from None
    if not doc.is_pdf:
        doc.close()
        raise ToolError("This file could not be read as a PDF.")
    if doc.needs_pass and not doc.authenticate(password):
        doc.close()
        raise ToolError("This PDF requires its correct opening password.")
    if not 0 < len(doc) <= MAX_PAGES:
        doc.close()
        raise ToolError(f"Choose a PDF with 1 to {MAX_PAGES} pages.")
    return doc


def save(doc, **options):
    return doc.tobytes(garbage=4, deflate=True, use_objstms=1, **options)


def archive(entries):
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as bundle:
        for name, data in entries:
            bundle.writestr(name, data)
    if not buffer.getvalue():
        raise ToolError("There was nothing to export.")
    return buffer.getvalue()


def page_range(value, count, *, default_all=True):
    if not str(value or "").strip():
        return list(range(count)) if default_all else []
    indices = []
    for section in re.split(r"[,;]", str(value).replace("–", "-")):
        match = re.fullmatch(r"\s*(\d{1,5})(?:\s*-\s*(\d{1,5}))?\s*", section)
        if not match:
            raise ToolError("Enter page numbers like 1, 3-5.")
        start, stop = int(match[1]), int(match[2] or match[1])
        if not 1 <= start <= stop <= count:
            raise ToolError(f"Page ranges must go from 1 to {count}.")
        indices.extend(range(start - 1, stop))
    return list(dict.fromkeys(indices))


def numeric(value, lower, upper):
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ToolError("Enter a valid number.") from None
    if not math.isfinite(result) or not lower <= result <= upper:
        raise ToolError(f"Enter a number between {lower:g} and {upper:g}.")
    return result


def document_page(doc, index):
    if type(index) is not int or not 0 <= index < len(doc):
        raise ToolError("Select an existing page.")
    return doc[index]


def render(page, dpi=144):
    rect = page.rect
    scale = min(dpi / 72, (MAX_PIXELS / max(rect.width * rect.height, 1)) ** .5)
    return page.get_pixmap(matrix=pdf.Matrix(scale, scale), colorspace=pdf.csRGB, alpha=False)


def jpeg(pix, quality=90):
    return pix.tobytes("jpeg", jpg_quality=quality)


def subset(doc, indices):
    if not indices:
        raise ToolError("The result must contain at least one page.")
    if len(indices) > MAX_PAGES:
        raise ToolError(f"The result can contain up to {MAX_PAGES} pages.")
    doc.select(indices)
    return save(doc)


def assemble(docs, order=None):
    if order is None:
        order = [[file, page] for file, doc in enumerate(docs) for page in range(len(doc))]
    if not isinstance(order, list) or not 0 < len(order) <= MAX_PAGES:
        raise ToolError(f"Arrange between 1 and {MAX_PAGES} pages.")
    if len(docs) == 1:
        indices = []
        for item in order:
            if not isinstance(item, list) or len(item) != 2 or item[0] != 0:
                raise ToolError("The page order contains an invalid file.")
            indices.append(document_page(docs[0], item[1]).number)
        if len(indices) == len(set(indices)):
            return subset(docs[0], indices)
    with pdf.open() as result:
        # Copy contiguous runs in one call so page links and shared resources can survive.
        runs = []
        for item in order:
            if not isinstance(item, list) or len(item) != 2:
                raise ToolError("The page order contains an invalid page.")
            file, page = item
            if type(file) is not int or not 0 <= file < len(docs):
                raise ToolError("The page order contains an invalid file.")
            document_page(docs[file], page)
            if runs and runs[-1][0] == file and runs[-1][2] + 1 == page:
                runs[-1][2] = page
            else:
                runs.append([file, page, page])
        for file, first, last in runs:
            result.insert_pdf(docs[file], from_page=first, to_page=last)
        return save(result)


def image_pdf(files, options):
    orientation = options.get("orientation", "auto")
    margin = numeric(options.get("margin", 0), 0, 100)
    with pdf.open() as result:
        for _, blob in files:
            with Image.open(io.BytesIO(blob)) as source:
                for frame in range(source.n_frames if hasattr(source, "n_frames") else 1):
                    if len(result) >= MAX_PAGES:
                        raise ToolError(f"Use no more than {MAX_PAGES} image pages.")
                    source.seek(frame)
                    source.draft("RGB", (3600, 3600))
                    image = ImageOps.exif_transpose(source)
                    image.thumbnail((4400, 4400))
                    image = image.convert("RGBA")
                    white = Image.new("RGB", image.size, "white")
                    white.paste(image, mask=image.getchannel("A"))
                    content = io.BytesIO()
                    white.save(content, format="JPEG", quality=93)
                    landscape = orientation == "landscape" or (orientation == "auto" and image.width > image.height)
                    page = result.new_page(width=842 if landscape else 595, height=595 if landscape else 842)
                    page.insert_image(page.rect + (margin, margin, -margin, -margin), stream=content.getvalue())
        return save(result)


def jpg_export(doc, options):
    dpi = numeric(options.get("dpi", 150), 72, 300)
    if options.get("mode") != "images":
        images = [(f"page-{n+1:03}.jpg", jpeg(render(page, dpi))) for n, page in enumerate(doc)]
    else:
        xrefs = dict.fromkeys(item[0] for page in doc for item in page.get_images(full=True))
        images = []
        for n, xref in enumerate(xrefs, 1):
            pix = pdf.Pixmap(doc, xref)
            if not pix.colorspace:
                continue
            if pix.alpha:
                pix = pdf.Pixmap(pix, 0)
            if pix.colorspace.n != 3:
                pix = pdf.Pixmap(pdf.csRGB, pix)
            images.append((f"image-{n:03}.jpg", jpeg(pix)))
    if not images:
        raise ToolError("This PDF has no embedded images. Try rendering pages instead.")
    if len(images) == 1:
        return images[0][1], "jpg"
    return archive(images), "zip"


def compress(doc, level):
    original = doc.tobytes(encryption=pdf.PDF_ENCRYPT_NONE)
    if level != "lossless":
        smaller = level == "small"
        doc.rewrite_images(dpi_threshold=145 if smaller else 220,
                           dpi_target=100 if smaller else 160, quality=57 if smaller else 79,
                           bitonal=False)
    result = save(doc, compression_effort=85)
    return min((original, result), key=len)


def ocr_dir(language):
    import os
    if not re.fullmatch(r"[a-z]{3}(?:\+[a-z]{3}){0,2}", language):
        raise ToolError("Select a supported recognition language.")
    directory = Path(os.environ.get("TESSDATA_PREFIX", ROOT / ".models"))
    missing = [key for key in language.split("+") if not (directory / f"{key}.traineddata").is_file()]
    if missing:
        raise ToolError(f"Install the OCR language model for {', '.join(missing)}. See the setup guide.")
    return str(directory)


def searchable(doc, options):
    language = options.get("language", "eng")
    directory = ocr_dir(language)
    chosen = set(page_range(options.get("pages"), len(doc)))
    for i in chosen:
        page = doc[i]
        if page.get_text().strip() and not page.get_image_info():
            continue
        rotation = page.rotation
        try:
            page.set_rotation(0)
            layer = page.get_textpage_ocr(language=language, dpi=225, full=False, tessdata=directory)
            font = pdf.Font("cjk")
            for block in page.get_text("dict", textpage=layer)["blocks"]:
                for line in block.get("lines", []):
                    spans = [span for span in line["spans"] if span["font"] == "GlyphLessFont" and span["text"].strip()]
                    if not spans:
                        continue
                    rect = pdf.Rect(spans[0]["bbox"])
                    for span in spans[1:]:
                        rect |= pdf.Rect(span["bbox"])
                    text = " ".join(span["text"].strip() for span in spans)
                    size = max(rect.height * .78, 1)
                    width = font.text_length(text, fontsize=size)
                    if width > 0 and rect.width > 0:
                        anchor = pdf.Point(rect.x0, rect.y1 - rect.height * .22)
                        writer = pdf.TextWriter(page.rect)
                        writer.append(anchor, text, font=font, fontsize=size)
                        writer.write_text(page, render_mode=3, morph=(anchor, pdf.Matrix(rect.width / width, 1)))
        finally:
            page.set_rotation(rotation)
    doc.subset_fonts()
    return save(doc)


def position_rect(page, position, width, height):
    area = page.rect
    width, height = min(width, area.width * .88), min(height, area.height * .8)
    side = 20 if width + 40 < area.width else 4
    x = side if position.endswith("left") else area.width - width - side if position.endswith("right") else (area.width - width) / 2
    y = 20 if position.startswith("top") else (area.height - height) / 2 if position == "center" else area.height - height - 20
    return pdf.Rect(x, max(0, y), x + width, max(0, y) + height)


def choose_font(text, variant="regular"):
    names = {"regular":"helv", "bold":"hebo", "serif":"tiro", "italic":"tiit"}
    return pdf.Font(names.get(variant, "helv") if all(ord(c) < 256 for c in text) else "cjk")


def write_visible_text(page, anchor, text, font, size, *, color=None, opacity=1):
    rotation = page.rotation
    anchor = anchor * page.derotation_matrix
    try:
        # Measure from the unrotated page origin, then orient the text for the viewer.
        page.set_rotation(0)
        writer = pdf.TextWriter(page.rect)
        writer.append(anchor, text, font=font, fontsize=size)
        writer.write_text(page, color=color, opacity=opacity,
                          morph=(anchor, pdf.Matrix(rotation)) if rotation else None)
    finally:
        page.set_rotation(rotation)


def stamp(doc, options, kind, image=None):
    size = numeric(options.get("size", 12 if kind == "numbers" else 28), 6, 100)
    position = options.get("position", "bottom-center" if kind == "numbers" else "center")
    start = int(numeric(options.get("start", 1), 0, 9999))
    opacity = numeric(options.get("opacity", 30), 1, 100) / 100 if kind == "watermark" else 1
    if image:
        with Image.open(io.BytesIO(image)) as source:
            source.thumbnail((1200, 1200))
            rgba = source.convert("RGBA")
            rgba.putalpha(rgba.getchannel("A").point(lambda x: int(x * opacity)))
            output = io.BytesIO()
            rgba.save(output, format="PNG")
    for offset, i in enumerate(page_range(options.get("pages"), len(doc))):
        page = doc[i]
        if image:
            rect = position_rect(page, position, page.rect.width * .4, page.rect.height * .23)
            page.insert_image(rect * page.derotation_matrix, stream=output.getvalue(), rotate=page.rotation)
            continue
        text = str(start + offset) if kind == "numbers" else str(options.get("text") or "").strip()
        if not text or len(text) > 150 or "\n" in text:
            raise ToolError("Enter one line of text, up to 150 characters.")
        font = choose_font(text)
        size = min(size, page.rect.width * .82 / max(font.text_length(text, fontsize=1), .1))
        width = font.text_length(text, fontsize=size)
        rect = position_rect(page, position, width, size * 1.2)
        write_visible_text(page, pdf.Point(rect.x0, rect.y0 + size), text, font, size, opacity=opacity)
    doc.subset_fonts()
    return save(doc)


def visual_rect(page, values):
    if not isinstance(values, list) or len(values) != 4:
        raise ToolError("Select an area on the page.")
    x0, y0, x1, y1 = [numeric(value, 0, 1) for value in values]
    if x1 - x0 < .005 or y1 - y0 < .005:
        raise ToolError("Select a larger area on the page.")
    return pdf.Rect(x0 * page.rect.width, y0 * page.rect.height, x1 * page.rect.width, y1 * page.rect.height)


def ink_color(value):
    if not re.fullmatch(r"#[a-fA-F0-9]{6}", str(value)):
        raise ToolError("Choose a valid ink color.")
    return tuple(int(value[i:i+2], 16) / 255 for i in (1, 3, 5))


def form_suggestions(doc):
    candidates = []
    for page in doc:
        page_rect = page.rect
        widgets = [widget.rect for widget in page.widgets() or ()]
        words = page.get_text("words")
        for x0, y0, x1, y1, word, block, line, index in words:
            if not re.fullmatch(r"_{4,}", word):
                continue
            rect = pdf.Rect(x0, y0, x1, y1)
            if any(rect.intersects(widget) for widget in widgets):
                continue
            context = [item[4] for item in words if item[5:7] == (block, line) and item[7] < index]
            name = " ".join(context[-5:]).rstrip(" :") or f"Field {len(candidates) + 1}"
            position = (rect * page.rotation_matrix) & page_rect
            x0, y0, x1, y1 = position
            if position.width < page_rect.width * .01 or position.height < page_rect.height * .006:
                continue
            candidates.append({"page":page.number, "rect":[x0/page_rect.width, y0/page_rect.height,
                                                        x1/page_rect.width, y1/page_rect.height],
                               "action":"text", "text":name})
            if len(candidates) >= 100:
                return candidates
    return candidates


def editable_runs(page):
    flags = pdf.TEXTFLAGS_RAWDICT & ~pdf.TEXT_PRESERVE_IMAGES
    bounds = page.rect
    runs = {}
    for block_index, block in enumerate(page.get_text("rawdict", flags=flags, sort=True)["blocks"]):
        for line_index, line in enumerate(block["lines"]):
            # The editor targets horizontal text in the source, including pages rotated in the viewer.
            if line["wmode"] or abs(line["dir"][1]) > .01 or line["dir"][0] < .99:
                continue
            for span_index, span in enumerate(line["spans"]):
                text = "".join(char["c"] for char in span["chars"])
                if not text.strip() or "\ufffd" in text or not span["alpha"] or not span["char_flags"] & 24:
                    continue
                area = (pdf.Rect(span["bbox"]) * page.rotation_matrix) & bounds
                if area.is_empty or len(text) > 1000:
                    continue
                key = f"{block_index}:{line_index}:{span_index}"
                runs[key] = {
                    **span,
                    "text": text,
                    "rect": [round(area.x0 / bounds.width, 7), round(area.y0 / bounds.height, 7),
                             round(area.x1 / bounds.width, 7), round(area.y1 / bounds.height, 7)],
                }
    return runs


def replacement_font(page, run, text, embedded):
    name = run["font"].rsplit("+", 1)[-1]
    if name not in embedded:
        embedded[name] = None
        for xref, _, _, base, *_ in page.get_fonts(full=True):
            if base.rsplit("+", 1)[-1] == name and xref:
                try:
                    _, _, _, buffer = page.parent.extract_font(xref)
                    if buffer and len(buffer) <= 5_000_000:
                        embedded[name] = pdf.Font(fontbuffer=buffer)
                except (ValueError, RuntimeError):
                    pass
                break
    font = embedded[name]
    if font and all(font.has_glyph(ord(char), fallback=False) for char in text):
        return font
    flags = run["flags"]
    family = "cour" if flags & 8 else "tiro" if flags & 4 else "helv"
    style = (bool(flags & 16), bool(flags & 2))
    names = {"cour": ("cour","coit","cobo","cobi"), "tiro": ("tiro","tiit","tibo","tibi"),
             "helv": ("helv","heit","hebo","hebi")}
    base = pdf.Font(names[family][2 * style[0] + style[1]])
    return base if all(base.has_glyph(ord(char), fallback=False) for char in text) else pdf.Font("cjk")


def text_room(page, run, nearby_text, graphics):
    source = pdf.Rect(run["bbox"])
    bounds = page.rect * page.derotation_matrix
    middle = run["origin"][1] - run["size"] * .38
    right = bounds.x1 - min(30, max(6, source.x0 - bounds.x0))
    for rect in nearby_text:
        if rect.x0 >= source.x1 - .5 and rect.y0 <= middle <= rect.y1:
            right = min(right, rect.x0 - 2)
    for rect in graphics:
        if not rect.y0 <= middle <= rect.y1:
            continue
        if rect.x0 >= source.x1:
            right = min(right, rect.x0 - 2)
        elif rect.x0 <= source.x0 and rect.x1 > source.x1:
            right = min(right, rect.x1 - 2)
    return max(source.width, right - source.x0)


def apply_text_edits(page, edits):
    if not edits:
        return
    runs = editable_runs(page)
    replacements = {}
    for edit in edits:
        key = edit.get("target")
        text = edit.get("text")
        if not isinstance(key, str) or key not in runs:
            raise ToolError("The selected text is no longer available. Reopen this PDF and select it again.")
        if not isinstance(text, str) or len(text) > 1000 or any(ord(char) < 32 for char in text):
            raise ToolError("Enter one line of text, up to 1,000 characters.")
        replacements[key] = text

    if all(text == runs[key]["text"] for key, text in replacements.items()):
        return
    if any(page.annots(types=[pdf.PDF_ANNOT_REDACT])):
        raise ToolError("Apply or remove the page's pending redaction annotations before editing its text.")
    embedded = {}
    inserts = []
    neighbors = [pdf.Rect(run["bbox"]) for run in runs.values()]
    graphics = None
    for key, text in replacements.items():
        run = runs[key]
        if text == run["text"]:
            continue
        for char in run["chars"]:
            area = pdf.Rect(char["bbox"])
            if char["synthetic"] or area.is_empty:
                continue
            # A small rectangle through the middle of each glyph avoids adjoining text runs.
            dx, dy = area.width * .4, area.height * .4
            page.add_redact_annot(area + (dx, dy, -dx, -dy), fill=False, cross_out=False)
        if text.strip():
            anchor = pdf.Point(run["origin"])
            font = replacement_font(page, run, text, embedded)
            measure = font.text_length(text, fontsize=run["size"])
            width = max(pdf.Rect(run["bbox"]).width, .1)
            if measure > width:
                if graphics is None:
                    graphics = [pdf.Rect(rect) for kind, rect in page.get_bboxlog()
                                if kind in {"fill-path", "stroke-path", "fill-image", "fill-shade"}]
                width = text_room(page, run, neighbors, graphics)
            stretch = min(1, width / max(measure, .1))
            inserts.append((run, text, anchor, font, stretch))
    page.apply_redactions(images=0, graphics=0, text=0)
    rotation = page.rotation
    try:
        # TextWriter aligns its origin to the current page rotation. PDF text runs use unrotated coordinates.
        page.set_rotation(0)
        for run, text, anchor, font, stretch in inserts:
            writer = pdf.TextWriter(page.rect)
            writer.append(anchor, text, font=font, fontsize=run["size"], right_to_left=bool(run["bidi"] % 2))
            writer.write_text(page, color=pdf.sRGB_to_pdf(run["color"]), opacity=run["alpha"] / 255,
                              morph=(anchor, pdf.Matrix(stretch, 1)) if stretch < 1 else None)
    finally:
        page.set_rotation(rotation)


def redact_document(doc, marks, text):
    if not text and not marks:
        raise ToolError("Enter text to redact or mark areas on a page.")
    areas = {}
    for mark in marks:
        page = document_page(doc, mark.get("page"))
        areas.setdefault(page.number, []).append(visual_rect(page, mark.get("rect")) * page.derotation_matrix)
    found = False
    term = text.casefold()
    def contains(*values):
        return bool(term) and any(term in str(value or "").casefold() for value in values)
    for page in doc:
        selections = areas.get(page.number, []) + (page.search_for(text) if text else [])
        def overlaps(rect):
            return any(rect.intersects(selection) for selection in selections)
        for annotation in list(page.annots() or ()):
            if annotation.type[0] != pdf.PDF_ANNOT_REDACT and (overlaps(annotation.rect) or contains(*annotation.info.values())):
                page.delete_annot(annotation)
                found = True
        for field in list(page.widgets() or ()):
            if overlaps(field.rect) or contains(field.field_name, field.field_label, field.field_value, field.choice_values):
                page.delete_widget(field)
                found = True
        for link in page.get_links():
            if overlaps(link["from"]) or contains(link.get("uri"), link.get("file")):
                page.delete_link(link)
                found = True
        for rect in selections:
            page.add_redact_annot(rect, fill=(0, 0, 0))
        page.apply_redactions(images=2, graphics=2, text=0)
        found = found or bool(selections)
    if not found:
        raise ToolError("The text was not found. Mark an area to redact scanned content.")
    doc.scrub(attached_files=True, embedded_files=True, hidden_text=True, javascript=True, metadata=True,
              redactions=False, remove_links=False, reset_fields=False, reset_responses=True, thumbnails=True, xml_metadata=True)
    return save(doc)


def edit_document(doc, options, kind, assets):
    marks = options.get("marks", [])
    if not isinstance(marks, list) or len(marks) > 200 or any(not isinstance(mark, dict) for mark in marks):
        raise ToolError("Use no more than 200 page changes.")
    if kind == "crop":
        if not marks:
            raise ToolError("Select a crop area first.")
        mark = marks[-1]
        indices = range(len(doc)) if options.get("scope") == "all" else [mark.get("page")]
        for i in indices:
            page = document_page(doc, i)
            area = visual_rect(page, mark.get("rect")) * page.derotation_matrix
            area += (page.cropbox.x0, page.cropbox.y0, page.cropbox.x0, page.cropbox.y0)
            page.set_cropbox(area)
        return save(doc)
    if kind == "redact":
        return redact_document(doc, marks, str(options.get("text") or "").strip())

    changed_fields = 0
    if kind == "forms":
        fills = options.get("fills", {})
        for page in doc:
            for field in page.widgets() or ():
                key = str(field.xref)
                if key not in fills:
                    continue
                value = fills[key]
                if field.field_type in (pdf.PDF_WIDGET_TYPE_CHECKBOX, pdf.PDF_WIDGET_TYPE_RADIOBUTTON):
                    value = field.on_state() if value else "Off"
                field.field_value = value
                field.update()
                changed_fields += 1
    if not marks and not changed_fields and not (kind == "sign" and assets.get("certificate")):
        raise ToolError("Add a change to the document first.")
    if kind == "edit":
        by_page = {}
        for mark in marks:
            if mark.get("action") == "edit-text":
                index = document_page(doc, mark.get("page")).number
                by_page.setdefault(index, []).append(mark)
        for index, edits in by_page.items():
            apply_text_edits(doc[index], edits)
        marks = [mark for mark in marks if mark.get("action") != "edit-text"]
    for mark in marks:
        page = document_page(doc, mark.get("page"))
        area = visual_rect(page, mark.get("rect"))
        rect = area * page.derotation_matrix
        text = str(mark.get("text") or "").strip()
        style = mark.get("style", "regular")
        action = mark.get("action")
        color = ink_color(mark.get("color", "#18362e"))
        if len(text) > 1000:
            raise ToolError("A page element can contain up to 1,000 characters.")
        if kind == "forms":
            field = pdf.Widget()
            field.rect = rect
            field.field_name = text or f"Field {mark.get('page', 0) + 1}-{len(list(page.widgets() or [])) + 1}"
            field.field_type = {"checkbox":pdf.PDF_WIDGET_TYPE_CHECKBOX, "choice":pdf.PDF_WIDGET_TYPE_COMBOBOX,
                                "listbox":pdf.PDF_WIDGET_TYPE_LISTBOX}.get(action, pdf.PDF_WIDGET_TYPE_TEXT)
            field.field_value = "Off" if action == "checkbox" else ""
            if action in {"choice", "listbox"}:
                field.choice_values = [choice.strip() for choice in str(mark.get("choices", "")).split(",") if choice.strip()]
                if not field.choice_values:
                    raise ToolError("Enter at least one choice for the form field.")
            field.field_label = field.field_name
            field.border_color, field.border_width = color, 1
            page.add_widget(field)
        elif action in {"image", "drawn"}:
            data = assets.get(str(mark.get("asset")))
            if not data:
                raise ToolError("Choose an image or draw a signature first.")
            with Image.open(io.BytesIO(data)) as source:
                image = ImageOps.exif_transpose(source) if action == "image" else source
                image.thumbnail((2000, 2000))
                if action == "image":
                    # Match the preview's centered, aspect-preserving image fit.
                    scale = min(area.width / image.width, area.height / image.height)
                    dx = (area.width - image.width * scale) / 2
                    dy = (area.height - image.height * scale) / 2
                    rect = (area + (dx, dy, -dx, -dy)) * page.derotation_matrix
                converted = io.BytesIO()
                image.convert("RGBA").save(converted, format="PNG")
            page.insert_image(rect, stream=converted.getvalue(), rotate=page.rotation, keep_proportion=action != "image")
        elif action == "shape":
            page.draw_rect(rect, color=color, width=2)
        elif action == "ellipse":
            page.draw_oval(rect, color=color, width=2)
        elif action == "note":
            if not text:
                raise ToolError("Enter a note before placing it.")
            page.add_text_annot(rect.top_left, text)
        else:
            if action == "replace":
                source = str(mark.get("find") or "").strip()
                matches = [match for match in page.search_for(source) if match.intersects(rect)] if source else []
                # Replacing only the selected occurrence protects neighboring text.
                if len(matches) != 1:
                    raise ToolError("Drag around one occurrence of the exact text you want to replace.")
                target = matches[0]
                page.add_redact_annot(target, fill=False)
                page.apply_redactions(images=0, graphics=0, text=0)
                rect = target
                area = rect * page.rotation_matrix
            if not text:
                raise ToolError("Enter text before placing it.")
            font = choose_font(text, "italic" if kind == "sign" else style)
            size = numeric(mark.get("size", 24 if kind == "sign" else 12), 5, 120)
            size = min(size, area.height * .76, area.width / max(font.text_length(text, fontsize=1), .1))
            write_visible_text(page, pdf.Point(area.x0, area.y0 + size), text, font, size, color=color)
    doc.subset_fonts()
    return save(doc)


def pdfa(doc):
    with pdf.open() as out:
        for page in doc:
            target = out.new_page(width=page.rect.width, height=page.rect.height)
            target.insert_image(target.rect, stream=jpeg(render(page, 160), 91))
        profile = out.get_new_xref()
        out.update_object(profile, "<< /N 3 /Alternate /DeviceRGB >>")
        out.update_stream(profile, ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
        out.xref_set_key(out.pdf_catalog(), "OutputIntents",
                         f"[<< /Type /OutputIntent /S /GTS_PDFA1 /OutputConditionIdentifier (sRGB) /Info (sRGB) /DestOutputProfile {profile} 0 R >>]")
        out.set_xml_metadata("""<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/">
<pdfaid:part>2</pdfaid:part><pdfaid:conformance>B</pdfaid:conformance>
</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>""")
        return save(out)


def page_text(page, options=None):
    text = page.get_text(sort=True).strip()
    if not text and (options or {}).get("ocr") == "yes":
        return page.get_text(textpage=page.get_textpage_ocr(language="eng", dpi=225, full=True,
                                                           tessdata=ocr_dir("eng")), sort=True).strip()
    return text


def summary(doc, length):
    paragraphs = [re.sub(r"\s+", " ", text) for page in doc if (text := page_text(page))]
    if not paragraphs:
        raise ToolError("There is no selectable text. Run OCR on scanned pages first.")
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", " ".join(paragraphs)) if part.strip()]
    tokens = lambda s: re.findall(r"\b[^\W\d_]{4,}\b", s.lower())
    frequencies = Counter(tokens(" ".join(sentences)))
    def score(sentence):
        terms = set(tokens(sentence))
        return sum(frequencies[word] for word in terms) / max(1, len(terms)) ** .55
    best = sorted(sorted(range(len(sentences)), key=lambda i: score(sentences[i]), reverse=True)[:length])
    return ("# Summary\n\n" + "\n".join(f"- {sentences[i]}" for i in best) + "\n").encode()
