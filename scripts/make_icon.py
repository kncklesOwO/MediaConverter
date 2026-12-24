"""Draws assets/icon.ico: a grey tile with a play mark and conversion arrows."""
from pathlib import Path
from PIL import Image, ImageDraw

S = 1024
img = Image.new("RGBA", (S, S))
d = ImageDraw.Draw(img)
d.rounded_rectangle((40, 40, S - 40, S - 40), 120, fill="#4a4a4a")
d.polygon([(400, 330), (400, 694), (700, 512)], fill="#ffffff")
box = (180, 180, S - 180, S - 180)
d.arc(box, 200, 330, fill="#c8c8c8", width=64)
d.arc(box, 20, 150, fill="#c8c8c8", width=64)
d.polygon([(870, 230), (880, 470), (672, 372)], fill="#c8c8c8")
d.polygon([(154, 794), (144, 554), (352, 652)], fill="#c8c8c8")
out = Path(__file__).resolve().parent.parent / "assets"
img.resize((256, 256), Image.LANCZOS).save(
    out / "icon.ico", sizes=[(s, s) for s in (16, 20, 24, 32, 48, 64, 128, 256)])
