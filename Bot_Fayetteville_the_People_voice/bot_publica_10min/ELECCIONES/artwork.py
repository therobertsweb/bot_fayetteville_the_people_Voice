"""Draw an original geometric desk banner; no external images or logos."""
from io import BytesIO
import hashlib
import textwrap
from PIL import Image, ImageDraw, ImageFont


def banner(desk, article=None):
    if article is not None:
        return article_image(desk, article)
    image = Image.new('RGB', (1200, 630), '#102439')
    draw = ImageDraw.Draw(image)
    font_path = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
    title = ImageFont.truetype(font_path, 60)
    small = ImageFont.truetype(font_path, 28)
    draw.rectangle((70, 76, 78, 554), fill='#63d1c5')
    draw.text((120, 135), 'ARKANSAS', font=title, fill='white')
    draw.text((120, 218), 'ELECTION DESK', font=title, fill='white')
    labels = dict(noticias='NEWS & SOURCES', oficial='OFFICIAL RESOURCES', boletin='ELECTION BRIEFING')
    draw.text((124, 351), labels[desk], font=small, fill='#63d1c5')
    draw.text((124, 485), 'Independent source monitoring', font=small, fill='#becbd8')
    draw.rounded_rectangle((920, 190, 1100, 400), radius=15, outline='#63d1c5', width=5)
    draw.line((958, 250, 989, 283, 1060, 221), fill='white', width=9)
    draw.line((955, 334, 1065, 334), fill='#63d1c5', width=5)
    out = BytesIO()
    image.save(out, format='PNG')
    return out.getvalue()


def article_image(desk, article):
    """Unique, reproducible original artwork tied to each article's topic."""
    seed = hashlib.sha256(article['key'].encode()).digest()
    palettes = [('#102439', '#63d1c5'), ('#29234b', '#efb95f'), ('#163d32', '#b6de84'),
                ('#462832', '#f7a785'), ('#153953', '#84c9ef'), ('#34332a', '#efdb93')]
    background, accent = palettes[seed[0] % len(palettes)]
    image = Image.new('RGB', (1200, 630), background)
    draw = ImageDraw.Draw(image)
    font_path = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
    title = ImageFont.truetype(font_path, 43)
    small = ImageFont.truetype(font_path, 23)
    draw.text((64, 48), 'ARKANSAS ELECTION DESK', font=small, fill=accent)
    for i, line in enumerate(textwrap.wrap(article['payload']['title'], width=30)[:5]):
        draw.text((64, 136 + i * 57), line, font=title, fill='white')
    labels = dict(noticias='ELECTION NEWS', oficial='VOTER RESOURCES', boletin='DAILY BRIEFING')
    draw.text((66, 550), labels[desk] + '  |  ' + article['source_date'][:10], font=small, fill=accent)
    x, y = 800 + seed[1] % 35, 175 + seed[2] % 40
    # Different subjects use different visual motifs, rather than recoloring a logo.
    topic = article['payload']['title'].lower()
    motif = 0 if any(w in topic for w in ('vot', 'ballot', 'election')) else seed[3] % 3
    if desk == 'oficial':
        motif = 1
    elif desk == 'boletin':
        motif = 2
    if motif == 0:
        draw.rounded_rectangle((x, y, x+260, y+265), radius=22, fill=accent)
        draw.rectangle((x+44, y+48, x+217, y+177), fill=background)
        draw.line((x+75,y+110,x+108,y+140,x+186,y+80), fill='white', width=12)
        draw.line((x+66,y+218,x+198,y+218), fill=background, width=10)
    elif motif == 1:
        draw.polygon([(x-15,y+85),(x+130,y),(x+275,y+85)], fill=accent)
        for offset in (25, 98, 171):
            draw.rectangle((x+offset,y+106,x+offset+40,y+245), fill=accent)
        draw.rectangle((x-6,y+255,x+266,y+275), fill=accent)
    else:
        draw.rounded_rectangle((x,y,x+260,y+265), radius=14, outline=accent, width=6)
        for i in range(4):
            draw.rectangle((x+28,y+30+i*55,x+65,y+62+i*55), fill=accent)
            draw.line((x+87,y+42+i*55,x+225,y+42+i*55), fill='white', width=5)
    # Article-specific pattern prevents duplicate images even for similar headlines.
    for i in range(14):
        px = 755 + i * 27
        height = 8 + seed[i+4] % 30
        draw.rectangle((px, 510-height, px+12, 510), fill=accent)
    out = BytesIO()
    image.save(out, format='PNG')
    return out.getvalue()
