"""Run against a started Paperwork instance using the locally installed browser."""
import os
from io import BytesIO
from pathlib import Path

from app import create_sample, pdf
from conversions import find_browser
from PIL import Image
from playwright.sync_api import sync_playwright, expect

base = f"http://127.0.0.1:{os.environ.get('PAPERWORK_PORT', '8765')}"
destination = Path(".test-output")
destination.mkdir(exist_ok=True)

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path=find_browser(), headless=True)
    page = browser.new_page(viewport={"width":1440, "height":900}, accept_downloads=True)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(base)
    expect(page.get_by_role("heading", name="Your PDF workspace")).to_be_visible()
    expect(page.locator(".tool-card")).to_have_count(35)
    page.evaluate("document.fonts.ready")
    page.screenshot(path=str(destination / "desktop.png"))
    page.keyboard.press("/")
    expect(page.get_by_role("searchbox")).to_be_focused()
    page.get_by_role("searchbox").fill("azure nonexistent")
    expect(page.get_by_text("No tools found")).to_be_visible()
    page.get_by_role("searchbox").fill("merge")
    page.get_by_role("link", name="Merge PDF").click()
    page.get_by_role("button", name="Merge PDF", exact=True).click()
    expect(page.get_by_text("Choose at least 2 files.")).to_be_visible()
    page.get_by_role("button", name="Try a sample").click()
    expect(page.locator(".file-row")).to_have_count(2)
    page.get_by_role("button", name="Move file down").first.click()
    expect(page.locator(".file-row").first).to_contain_text("sample-appendix.pdf")
    page.get_by_role("button", name="Merge PDF", exact=True).click()
    with page.expect_download() as download:
        page.get_by_role("link", name="Download result").click()
    with pdf.open(download.value.path()) as merged:
        assert len(merged) == 6
    page.screenshot(path=str(destination / "merge.png"))

    page.goto(base + "/#tool/edit")
    page.get_by_role("button", name="Try a sample").click()
    expect(page.get_by_role("heading", name="Page preview")).to_be_visible()
    original = page.get_by_role("button", name="Edit text: Project brief", exact=True)
    original.click()
    inline = page.get_by_role("textbox", name="Edit selected PDF text")
    expect(inline).to_have_value("Project brief")
    inline.fill("Canceled change")
    inline.press("Escape")
    original.click()
    expect(inline).to_have_value("Project brief")
    inline.fill("Revised project brief")
    with page.expect_response(lambda result: "/api/preview" in result.url and result.ok):
        inline.press("Enter")
    expect(page.get_by_text("Page 1 · Revised project brief")).to_be_visible()
    page.screenshot(path=str(destination / "inline-edit.png"))
    page.get_by_label("Page action").select_option("text")
    page.get_by_label("Text", exact=True).fill("Verified in the browser")
    page.get_by_role("button", name="Place in center of page").click()
    expect(page.get_by_role("heading", name="Page changes")).to_be_visible()
    placed_text = page.get_by_role("button", name="Move Verified in the browser")
    placed_text.press("Shift+ArrowRight")
    text_left = placed_text.evaluate("element => parseFloat(element.closest('[data-placement]').style.left) / 100")
    assert text_left > .29

    page.get_by_label("Page action").select_option("shape")
    paper = page.locator("#paper")
    bounds = paper.bounding_box()
    def paper_point(x, y):
        return bounds["x"] + bounds["width"] * x, bounds["y"] + bounds["height"] * y
    page.mouse.move(*paper_point(.11, .24))
    page.mouse.down()
    page.mouse.move(*paper_point(.23, .33), steps=5)
    page.mouse.up()
    rectangle = page.get_by_role("button", name="Move Rectangle", exact=True)
    expect(rectangle).to_be_visible()
    def dimensions(control):
        return control.evaluate("""element => {
            const {left, top, width, height} = element.closest('[data-placement]').style;
            return [left, top, width, height].map(parseFloat);
        }""")
    original_box = dimensions(rectangle)
    page.mouse.move(*paper_point(.17, .28))
    page.mouse.down()
    page.mouse.move(*paper_point(.43, .36), steps=8)
    page.mouse.up()
    moved_box = dimensions(rectangle)
    assert abs(moved_box[0] - original_box[0] - 26) < .5
    assert abs(moved_box[1] - original_box[1] - 8) < .5
    expect(page.get_by_role("button", name="Move Rectangle", exact=True)).to_have_count(1)

    def drag_corner(label, x, y):
        grip = page.get_by_role("button", name=label, exact=True).bounding_box()
        page.mouse.move(grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2)
        page.mouse.down()
        page.mouse.move(*paper_point(x, y), steps=7)
        page.mouse.up()

    drag_corner("Resize Rectangle, bottom right corner", .55, .47)
    resized_rect = dimensions(rectangle)
    assert resized_rect[:2] == moved_box[:2]
    assert resized_rect[2] > moved_box[2] and resized_rect[3] > moved_box[3]

    page.get_by_label("Page action").select_option("image")
    image = BytesIO()
    Image.new("RGB", (60,60), "#115b44").save(image, format="PNG")
    page.locator("#option-mark-image").set_input_files({
        "name":"sample.png","mimeType":"image/png","buffer":image.getvalue()})
    page.mouse.move(*paper_point(.65, .21))
    page.mouse.down()
    page.mouse.move(*paper_point(.79, .31), steps=5)
    page.mouse.up()
    placed_image = page.get_by_role("button", name="Move Image", exact=True)
    expect(placed_image.locator("img")).to_have_js_property("naturalWidth", 60)
    original_image = dimensions(placed_image)
    drag_corner("Resize Image, top left corner", .6, .14)
    resized_image = dimensions(placed_image)
    assert resized_image[2] > original_image[2] and resized_image[3] > original_image[3]
    assert abs(sum(resized_image[::2]) - sum(original_image[::2])) < .01
    assert abs(sum(resized_image[1::2]) - sum(original_image[1::2])) < .01
    page.screenshot(path=str(destination / "resize-elements.png"))

    page.get_by_role("button", name="Next page").click()
    expect(page.get_by_text("Page 2 of 3")).to_be_visible()
    page.get_by_role("button", name="Save PDF", exact=True).click()
    with page.expect_download() as download:
        page.get_by_role("link", name="Download result").click()
    with pdf.open(download.value.path()) as edited:
        assert "Verified in the browser" in edited[0].get_text()
        assert "Revised project brief" in edited[0].get_text()
        assert "Project brief" not in edited[0].get_text()
        assert "Prepare document drafts" in edited[0].get_text()
        size = edited[0].rect
        shape = next(item["rect"] for item in edited[0].get_drawings() if item["type"] == "s")
        actual = [shape.x0 / size.width, shape.y0 / size.height, shape.width / size.width, shape.height / size.height]
        assert all(abs(a * 100 - b) < .1 for a, b in zip(actual, resized_rect))
        imported_image = pdf.Rect(edited[0].get_image_info()[0]["bbox"])
        expected_width = min(resized_image[2] * size.width, resized_image[3] * size.height) / 100
        assert abs(imported_image.width - expected_width) < 1
        assert abs(imported_image.height - expected_width) < 1
        expected_x = (resized_image[0] + resized_image[2] / 2) * size.width / 100
        expected_y = (resized_image[1] + resized_image[3] / 2) * size.height / 100
        assert abs((imported_image.x0 + imported_image.x1) / 2 - expected_x) < 1
        assert abs((imported_image.y0 + imported_image.y1) / 2 - expected_y) < 1
        assert abs(edited[0].search_for("Verified in the browser")[0].x0 / size.width - text_left) < .003
    page.screenshot(path=str(destination / "editor.png"))

    page.goto(base + "/#tool/html-pdf")
    page.locator("#file").set_input_files({"name":"source.html","mimeType":"text/html","buffer":b"<h1>Browser HTML test</h1>"})
    page.get_by_role("button", name="HTML to PDF", exact=True).click()
    with page.expect_download(timeout=30000) as download:
        page.get_by_role("link", name="Download result").click(timeout=28000)
    with pdf.open(download.value.path()) as printed:
        assert "Browser HTML test" in printed[0].get_text()

    page.goto(base + "/#tool/markdown-pdf")
    page.locator("#source-editor").fill("# Browser Markdown\n\nGenerated from the live editor.")
    expect(page.locator("#source-preview")).to_contain_text("Browser Markdown")
    page.get_by_role("button", name="Generate PDF", exact=True).click()
    with page.expect_download(timeout=30000) as download:
        page.get_by_role("link", name="Download result").click(timeout=28000)
    with pdf.open(download.value.path()) as printed:
        assert "Browser Markdown" in printed[0].get_text()

    page.goto(base + "/#tool/forms")
    with pdf.open() as blank:
        blank.new_page().insert_text((48, 70), "Email: ___________________")
        template = blank.tobytes()
    page.locator("#file").set_input_files({"name":"form.pdf","mimeType":"application/pdf","buffer":template})
    page.get_by_role("button", name="Detect text fields").click()
    expect(page.get_by_text("Added 1 suggested field.", exact=False)).to_be_visible()
    page.get_by_role("button", name="PDF forms", exact=True).click()
    with page.expect_download() as download:
        page.get_by_role("link", name="Download result").click()
    with pdf.open(download.value.path()) as form:
        assert next(form[0].widgets()).field_name == "Email"

    page.set_viewport_size({"width":390,"height":844})
    page.goto(base + "/#tools")
    page.get_by_role("searchbox").fill("")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.screenshot(path=str(destination / "mobile.png"))
    page.get_by_role("button", name="Toggle navigation").click()
    page.get_by_role("link", name="Secure", exact=True).click()
    expect(page.get_by_role("heading", name="Secure")).to_be_visible()
    page.get_by_role("link", name="Protect PDF").click()
    page.locator("#file").set_input_files({"name":"sample.pdf","mimeType":"application/pdf","buffer":create_sample()})
    page.get_by_label("New password").fill("browser-password")
    page.get_by_role("button", name="Protect PDF", exact=True).click()
    with page.expect_download() as download:
        page.get_by_role("link", name="Download result").click()
    with pdf.open(download.value.path()) as encrypted:
        assert encrypted.needs_pass and encrypted.authenticate("browser-password")
    assert not errors, errors
    browser.close()
print("Browser smoke checks passed at desktop and mobile sizes.")
