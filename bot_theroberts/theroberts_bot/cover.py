"""Render an original branded editorial cover; no third-party photographs."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def create_cover(title, category, path):
    image = Image.new("RGB", (1200, 630))
    draw = ImageDraw.Draw(image)
    for y in range(630):
        draw.line((0, y, 1200, y), fill=(18 + y // 35, 15 + y // 60, 43 + y // 14))
    for x, y, radius in [(1100, 80, 200), (1090, 580, 260)]:
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline=(87, 52, 148), width=3)
    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    def font(size):
        try:
            return ImageFont.truetype(font_path, size)
        except OSError:
            return ImageFont.load_default(size=size)
    draw.text((64, 48), "THE ROBERT'S", font=font(28), fill=(232, 218, 255))
    draw.rectangle((64, 107, 164, 114), fill=(177, 113, 255))
    draw.text((64, 144), category.upper(), font=font(19), fill=(190, 167, 224))
    for size in range(58, 23, -2):
        headline_font = font(size)
        lines, current = [], ""
        for word in title.split():
            candidate = (current + " " + word).strip()
            if current and draw.textlength(candidate, font=headline_font) > 1060:
                lines.append(current)
                current = word
            else:
                current = candidate
        if current:
            lines.append(current)
        if len(lines) * (size + 15) <= 300 and all(draw.textlength(line, font=headline_font) <= 1060 for line in lines):
            break
    else:
        raise ValueError("El titular no cabe en la portada")
    y = 212
    for line in lines:
        draw.text((64, y), line, font=headline_font, fill=(255, 255, 255))
        y += size + 15
    draw.line((64, 560, 1136, 560), fill=(100, 75, 142), width=2)
    draw.text((64, 585), "THEROBERTS.IO", font=font(20), fill=(223, 208, 245))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG")
    return path
