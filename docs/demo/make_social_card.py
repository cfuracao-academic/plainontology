"""Draw the 1280x640 social preview card (GitHub social preview and the docs
site's link previews): docs/assets/images/social-card.png.

    python docs/demo/make_social_card.py

Needs Pillow. Uses Segoe UI and Consolas when present (Windows), else DejaVu.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "assets" / "images" / "social-card.png"
W, H = 1280, 640
BG, PANEL, LINE = "#0d1117", "#161b22", "#30363d"
TEXT, MUTED, ACCENT, AUTO = "#e6edf3", "#9198a1", "#58a6ff", "#6e7681"


def font(names, size):
    for name in names:
        for folder in (Path("C:/Windows/Fonts"), Path("/usr/share/fonts/truetype/dejavu")):
            if (folder / name).exists():
                return ImageFont.truetype(str(folder / name), size)
    return ImageFont.load_default(size)


title = font(["segoeuib.ttf", "DejaVuSans-Bold.ttf"], 76)
body = font(["segoeui.ttf", "DejaVuSans.ttf"], 30)
small = font(["segoeui.ttf", "DejaVuSans.ttf"], 24)
mono = font(["consola.ttf", "DejaVuSansMono.ttf"], 25)

img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)

d.text((72, 52), "PlainOntology", font=title, fill=TEXT)
d.text((72, 164), "The ontology your system already has,", font=body, fill=TEXT)
d.text((72, 204), "as one plain text file people edit and AI agents read.", font=body, fill=TEXT)

# The file, as in the README: [auto] lines are refreshed, the rest are yours.
x0, y0, x1, y1 = 72, 272, 812, 548
d.rounded_rectangle((x0, y0, x1, y1), radius=14, fill=PANEL, outline=LINE, width=2)
lines = [
    ("concept Book ", "[auto: postgres table books]"),
    ("  has isbn : text unique ", "[auto]"),
    ("    length ..13 ", "[auto]"),
    ("  author -> Author required ", "[auto]"),
    ("  synonym \"Title\"", ""),
    ("  label \"Livre\"@fr", ""),
    ("  same_as schema:Book", ""),
]
y = y0 + 22
for code, tag in lines:
    colour = TEXT if tag else ACCENT
    d.text((x0 + 26, y), code, font=mono, fill=colour)
    if tag:
        d.text((x0 + 26 + d.textlength(code, font=mono), y), tag, font=mono, fill=AUTO)
    y += 35

# What goes in and what comes out.
cx = 860
d.text((cx, 284), "From", font=small, fill=MUTED)
for i, s in enumerate(["PostgreSQL, MySQL, SQLite", "JSON Schema, OpenAPI", "dbt, agent tool definitions"]):
    d.text((cx, 318 + i * 32), s, font=small, fill=TEXT)
d.text((cx, 432), "To", font=small, fill=MUTED)
for i, s in enumerate(["OWL/SKOS, SHACL, LinkML", "MCP server for agents"]):
    d.text((cx, 466 + i * 32), s, font=small, fill=TEXT)

d.text((72, 578), "pip install plainontology", font=mono, fill=ACCENT)
note = "Your lines survive every refresh. MIT."
d.text((W - 72 - d.textlength(note, font=small), 580), note, font=small, fill=MUTED)

OUT.parent.mkdir(parents=True, exist_ok=True)
img.save(OUT, optimize=True)
print(OUT, OUT.stat().st_size, "bytes")
