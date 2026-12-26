"""Draws the icons (run once, output is committed)."""
import sys
from PIL import Image, ImageDraw
def icon(n):
    s = 8 * n
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0)); d = ImageDraw.Draw(im); u = s / 32
    d.rounded_rectangle((0, 0, s - 1, s - 1), 7 * u, fill="#0f5e54")
    d.polygon([(10*u, 6*u), (22*u, 6*u), (22*u, 26*u), (16*u, 20.5*u), (10*u, 26*u)], fill="#f6f4ee")
    return im.resize((n, n), Image.LANCZOS)
for path, sizes in ((sys.argv[1] + "/app/static", (192, 512)), (sys.argv[1] + "/extension", (16, 48, 128))):
    for n in sizes: icon(n).save(f"{path}/icon-{n}.png")
