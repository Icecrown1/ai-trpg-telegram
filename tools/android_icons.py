"""Иконка и заставка Android-приложения из игровой иллюстрации короны.

Запуск из корня репозитория (нужен Pillow):  python tools/android_icons.py
Перезаписывает стандартные картинки Capacitor в web/android/app/src/main/res.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "web/android/app/src/main/res"
ART = ROOT / "web/public/art/crown.webp"
BG = (10, 6, 2)  # --bg клиента, #0a0602

DENSITY = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}


def crown(side: int) -> Image.Image:
    """Квадрат с короной по центру (корона в исходнике — 150..695 × 85..395 из 840×560)."""
    src = Image.open(ART).convert("RGB")
    # квадрат 580×580 с центром на короне (x 420, y 240): сверху на 50px выходит за рамку — добивается фоном
    sq = Image.new("RGB", (580, 580), BG)
    sq.paste(src.crop((130, 0, 710, 530)), (0, 50))
    return sq.resize((side, side), Image.LANCZOS)


def faded(img: Image.Image) -> Image.Image:
    """Края растворяются в фоне — для заставки, где квадрат лежит на тёмном поле."""
    w, h = img.size
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).ellipse((w * 0.08, h * 0.08, w * 0.92, h * 0.92), fill=255)
    m = m.filter(ImageFilter.GaussianBlur(w * 0.08))
    out = Image.new("RGB", (w, h), BG)
    out.paste(img, (0, 0), m)
    return out


def round_mask(img: Image.Image) -> Image.Image:
    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).ellipse((0, 0, img.size[0] - 1, img.size[1] - 1), fill=255)
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    out.paste(img, (0, 0), m)
    return out


def main():
    for dens, k in DENSITY.items():
        d = RES / f"mipmap-{dens}"
        legacy = round(48 * k)
        crown(legacy).save(d / "ic_launcher.png")
        round_mask(crown(legacy)).save(d / "ic_launcher_round.png")
        # адаптивная: слой 108dp, видимая зона — круг ~66dp в центре
        fg_side = round(108 * k)
        fg = Image.new("RGBA", (fg_side, fg_side), (0, 0, 0, 0))
        inner = round(64 * k)  # в безопасную зону 66dp
        fg.paste(crown(inner), ((fg_side - inner) // 2, (fg_side - inner) // 2))
        fg.save(d / "ic_launcher_foreground.png")

    # фон адаптивной иконки — цвет игры
    bg_xml = RES / "values/ic_launcher_background.xml"
    bg_xml.write_text('<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
                      '    <color name="ic_launcher_background">#0A0602</color>\n</resources>\n',
                      encoding="utf-8")

    # заставки: тёмный фон, корона по центру
    for p in RES.glob("drawable*/splash.png"):
        w, h = Image.open(p).size
        canvas = Image.new("RGB", (w, h), BG)
        side = int(min(w, h) * 0.6)
        canvas.paste(faded(crown(side)), ((w - side) // 2, (h - side) // 2))
        canvas.save(p)
    print("ok")


if __name__ == "__main__":
    main()
