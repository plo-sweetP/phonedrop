"""The PhoneDrop icon: a violet-to-pink gradient with a white 'send' arrow.

Used for the web app icon, the tray icon and the Windows .ico file.
Run directly to write packaging/phonedrop.ico.
"""

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

STOPS = [(0x6d, 0x5d, 0xfc), (0xb1, 0x4d, 0xff), (0xff, 0x5c, 0xa8)]


def _lut(ch):
    out = []
    for i in range(256):
        t = i / 255 * 2
        a, b = (STOPS[0], STOPS[1]) if t <= 1 else (STOPS[1], STOPS[2])
        t = t if t <= 1 else t - 1
        out.append(int(a[ch] + (b[ch] - a[ch]) * t))
    return out


def draw_icon(size, rounded=False):
    """Return an RGBA icon. rounded=True gives a rounded-square tile (for Windows)."""
    s = size * 4  # draw large, then downscale for smooth edges
    g = Image.linear_gradient("L").resize((s, s))
    diag = ImageChops.add(g, g.rotate(90), scale=2)  # top-left -> bottom-right
    img = Image.merge("RGB", [diag.point(_lut(c)) for c in range(3)]).convert("RGBA")
    d = ImageDraw.Draw(img)
    pad, unit = s * 0.2, s * 0.6 / 24
    w = int(unit * 2.3)

    def stroke(points):
        pts = [(pad + x * unit, pad + y * unit) for x, y in points]
        d.line(pts, fill="white", width=w, joint="curve")
        for x, y in (pts[0], pts[-1]):
            d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill="white")

    stroke([(12, 15), (12, 3)])
    stroke([(7, 8), (12, 3), (17, 8)])
    stroke([(5, 13), (5, 18), (5.4, 19.5), (6.5, 20.6), (8, 21), (16, 21),
            (17.5, 20.6), (18.6, 19.5), (19, 18), (19, 13)])

    if rounded:
        mask = Image.new("L", (s, s), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.22), fill=255)
        img.putalpha(mask)
    return img.resize((size, size), Image.LANCZOS)


def write_ico(path):
    img = draw_icon(256, rounded=True)
    img.save(str(path), format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "packaging" / "phonedrop.ico"
    out.parent.mkdir(exist_ok=True)
    write_ico(out)
    print("wrote", out)
