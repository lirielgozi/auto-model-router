"""Build the README picture, light and dark. Run: python docs/images/src/build.py

Needs Python 3.9 or later, Playwright with Chromium, Pillow, and network access for two web fonts.
"""
import io
import json
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

SRC = Path(__file__).resolve().parent


def page(theme, colours):
    # The tile takes the text colour, so it always stands out on the coloured ground
    svg = (SRC / "icon.svg").read_text("utf8").replace('"P"', '"%s"' % colours["ground"])
    icon = ('<svg viewBox="0 0 64 64" width="100%%" height="100%%"><rect width="64" height="64" rx="15" fill="%s"/>%s</svg>'
            % (colours["on"], svg))
    tokens = "".join("--p-%s:%s;" % pair for pair in {**colours, "shade": "#0a1020"}.items())
    text = (SRC / "picture.html").read_text("utf8")
    for key, value in {"theme": theme, "vars": tokens, "icon": icon}.items():
        text = text.replace("{{%s}}" % key, value)
    return text


def main():
    with sync_playwright() as play:
        browser = play.chromium.launch(args=["--disable-gpu"])
        for theme, colours in json.loads((SRC / "palette.json").read_text("utf8")).items():
            tab = browser.new_page(viewport={"width": 830, "height": 470}, device_scale_factor=2, color_scheme=theme)
            tab.set_content(page(theme, colours), wait_until="networkidle")
            tab.evaluate("document.fonts.ready")
            image = Image.open(io.BytesIO(tab.screenshot())).convert("RGB")
            image = image.resize((1400, round(image.height * 1400 / image.width)), Image.LANCZOS)
            target = SRC.parent / ("auto-model-router-%s.webp" % theme)
            image.save(target, quality=66, method=6)
            print(target.name, image.size, target.stat().st_size, "bytes")
        browser.close()


if __name__ == "__main__":
    main()
