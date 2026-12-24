#!/usr/bin/env python3
"""Render docs/social-preview.png (1280x640) — GitHub social preview / og:image."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1280, 640
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "social-preview.png"

BOLD = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Black.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]
REGULAR = [
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]


def font(paths, size):
    for p in paths:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception:  # noqa: BLE001
                pass
    return ImageFont.load_default()


def main() -> None:
    img = Image.new("RGB", (W, H), "#0c1220")
    d = ImageDraw.Draw(img)
    for y in range(H):  # vertical gradient background
        t = y / float(H)
        d.line(
            [(0, y), (W, y)],
            fill=(int(12 + 11 * t), int(18 + 20 * t), int(32 + 38 * t)),
        )
    d.ellipse([W - 420, -230, W + 160, 350], fill=(20, 56, 104))
    d.ellipse([W - 300, -140, W + 60, 220], fill=(18, 86, 126))

    f_title = font(BOLD, 116)
    f_sub = font(REGULAR, 34)
    f_chip = font(BOLD, 21)
    f_url = font(BOLD, 27)

    d.text((80, 84), "RevCAD", font=f_title, fill="#ffffff")
    d.text((86, 236), "AI CAD for 3D printing on macOS", font=f_sub, fill="#9fd3ff")
    d.text(
        (86, 286),
        "chat  ·  iPhone LiDAR scan  ·  photo  ·  technical drawing",
        font=f_sub,
        fill="#c8d6ea",
    )
    d.text((86, 330), "→  parametric B-rep  →  STEP + STL", font=f_sub, fill="#ffd479")

    chips = [
        "Open source · MIT",
        "macOS 15+ · Apple Silicon",
        "offline / DeepSeek / CLI agents",
        "3D preview",
    ]
    x, y = 86, 424
    for c in chips:
        w = d.textlength(c, font=f_chip)
        pad = 16
        box = [x, y, x + w + 2 * pad, y + 44]
        d.rounded_rectangle(box, radius=22, fill=(30, 48, 78), outline=(70, 120, 180), width=2)
        d.text((x + pad, y + 9), c, font=f_chip, fill="#dbe9ff")
        x = int(box[2]) + 14
        if x > W - 140:
            x, y = 86, y + 58

    d.text((86, H - 76), "github.com/vadimivanenko/revcad", font=f_url, fill="#ffffff")
    img.save(OUT)
    print("wrote", OUT, img.size)


if __name__ == "__main__":
    main()
