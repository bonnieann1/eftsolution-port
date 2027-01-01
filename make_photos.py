#!/usr/bin/env python3
"""Smaller WebP copies of the site's photos, so a phone never downloads a desktop file.

    python3 make_photos.py

Run it after adding or replacing a photo in assets/, then run build.py. It needs Pillow,
so it runs on your machine, not on Netlify; the copies are committed. The original JPG
stays in place for social cards and as the fallback.

photos.json records a fingerprint of each original. If a photo is replaced and this has
not been run again, build.py serves the original rather than an out-of-date copy.
"""
import hashlib
import json
import pathlib
import re
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

ROOT = pathlib.Path(__file__).parent
ASSETS = ROOT / "assets"
WIDTHS = [480, 720, 960, 1280, 1600]
LOGO_WIDTHS = [44, 88, 132]


def used() -> list[str]:
    """Every picture an <img> on the site shows, scheduled posts included."""
    names = set()
    for f in [*sorted((ROOT / "pages").glob("*.html")), ROOT / "_header.html", ROOT / "_footer.html"]:
        names |= set(re.findall(r'<img src="/assets/([^"]+)"', f.read_text(encoding="utf-8")))
    return sorted(names)


def make(name: str):
    src = ASSETS / name
    im = Image.open(src)
    im = im.convert("RGBA" if name.endswith(".png") else "RGB")
    want = LOGO_WIDTHS if name == "logo.png" else WIDTHS
    widths = [w for w in want if w < im.width] + ([im.width] if im.width <= max(want) else [])
    for w in widths:
        h = round(im.height * w / im.width)
        copy = im if w == im.width else im.resize((w, h), Image.LANCZOS)
        copy.save(ASSETS / f"{src.stem}-{w}.webp", "WEBP", quality=80, method=6)
    return name, {"sha256": hashlib.sha256(src.read_bytes()).hexdigest(), "widths": widths}


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as pool:
        made = dict(pool.map(make, used()))
    (ROOT / "photos.json").write_text(json.dumps(made, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{len(made)} picture(s), {sum(len(m['widths']) for m in made.values())} copies")
