"""Малює icon.ico — помаранчеве «сонце» з темною стрілкою вниз (як логотип у програмі, ui/index.html)."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent / "icon.ico"
S = 1024  # малюємо великим і зменшуємо — так краї гладкі
K = S / 64  # координати взято з SVG-логотипа (viewBox 0 0 64 64)


def draw():
    # діагональний градієнт #f7bd46 → #e2782a
    top, bottom = (247, 189, 70), (226, 120, 42)
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    for i in range(2 * S):
        t = i / (2 * S - 1)
        color = tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)) + (255,)
        gd.line([(i, 0), (0, i)], fill=color, width=2)

    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).ellipse([2 * K, 2 * K, 62 * K, 62 * K], fill=255)
    img.paste(grad, (0, 0), mask)

    # м'який блік зверху
    shine = Image.new("L", (S, S), 0)
    ImageDraw.Draw(shine).ellipse([9 * K, 8 * K, 43 * K, 26 * K], fill=56)
    shine = shine.filter(ImageFilter.GaussianBlur(S / 60))
    white = Image.new("RGBA", (S, S), (255, 255, 255, 255))
    img.paste(white, (0, 0), Image.composite(shine, Image.new("L", (S, S), 0), mask))

    # стрілка і «лоток» — товсті лінії з круглими кінцями
    d = ImageDraw.Draw(img)
    ink, w = (27, 23, 20, 255), int(5.5 * K)

    def line(points):
        pts = [(x * K, y * K) for x, y in points]
        d.line(pts, fill=ink, width=w, joint="curve")
        for x, y in pts:
            d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=ink)

    line([(32, 16), (32, 37)])
    line([(23.5, 29), (32, 37.5), (40.5, 29)])
    line([(21, 46), (43, 46)])
    return img


if __name__ == "__main__":
    draw().save(OUT, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("saved", OUT)
