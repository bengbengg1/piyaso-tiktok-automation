"""Render the user's headline in TikTok Sans with a classic outlined style."""
from functools import lru_cache
from pathlib import Path
from io import BytesIO
import os
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import regex

FONT = Path(__file__).resolve().parent / 'fonts' / 'TikTokSans.ttf'
GLYPHS = regex.compile(r'(?=\p{Extended_Pictographic}|\p{Regional_Indicator}|[0-9#*]\ufe0f?\u20e3)\X')
SCALE = 2
CANVAS = (1080, 1920)


@lru_cache(maxsize=96)
def font(size):
    face = ImageFont.truetype(str(FONT), size)
    face.set_variation_by_name('Bold')
    return face


@lru_cache(maxsize=64)
def emoji(symbol):
    if sys.platform != "darwin":
        raise RuntimeError("Apple Color Emoji için macOS başlık adımı gerekli")
    result = subprocess.run(["/usr/bin/swift", str(Path(__file__).with_name("apple_emoji.swift"))],
                            input=symbol.encode(), stdout=subprocess.PIPE, check=True, timeout=90,
                            env={k: v for k, v in os.environ.items() if not k.startswith('R2_')})
    icon = Image.open(BytesIO(result.stdout)).convert("RGBA")
    box = icon.getbbox()
    if not box:
        raise ValueError('Emoji görüntülenemedi')
    return icon.crop(box)


def _runs(text):
    start = 0
    for match in GLYPHS.finditer(text):
        if start < match.start():
            yield text[start:match.start()], False
        yield match.group(), True
        start = match.end()
    if start < len(text):
        yield text[start:], False


def _width(face, text):
    return sum(face.size * 1.06 if icon else face.getlength(part)
               for part, icon in _runs(text))


def _wrap(face, words, room):
    # Among solutions with the fewest lines, prefer similar line lengths.
    widths = [_width(face, word) for word in words]
    space = face.getlength(' ')
    best = {len(words): (0, 0, [])}
    for i in reversed(range(len(words))):
        length = 0
        for j in range(i, len(words)):
            length += widths[j] + (space if j > i else 0)
            if length > room:
                break
            if j+1 not in best:
                continue
            n, cost, tail = best[j+1]
            option = (n+1, cost+(room-length)**2, [' '.join(words[i:j+1]), *tail])
            if i not in best or option[:2] < best[i][:2]:
                best[i] = option
    return best[0][2] if 0 in best else None


def safe_box(w, h, protected):
    """Prefer the upper centre. Move below a high map only if necessary."""
    left, right = round(w/9), round(w*8/9)
    top, bottom = round(h/8), round(h*.283)
    if protected:
        x, y, xx, yy = protected
        gap = max(2, round(h*.014))
        if left < xx and x < right and top < yy and bottom+gap > y:
            bottom = y-gap
            if bottom-top < h*.09:
                top, bottom = yy+gap, round(h*.642)
                right = round(w*.72)
    if bottom <= top:
        raise ValueError('Harita dışında güvenli yazı alanı yok')
    return left, top, right, bottom


def layout(headline, w, h, protected):
    if not headline.strip() or len(headline) > 220:
        raise ValueError('Geçerli bir video cümlesi gerekli')
    x, y, right, bottom = safe_box(w, h, protected)
    paragraphs = [line.split() for line in headline.splitlines() if line.strip()]
    for size in range(round(w*.061), max(4, round(w*.023))-1, -1):
        face = font(size*SCALE)
        stroke = max(1, round(face.size*.073))
        room = (right-x)*SCALE - 2*stroke - face.size*.12
        groups = [_wrap(face, words, room) for words in paragraphs]
        if any(group is None for group in groups):
            continue
        lines = [line for group in groups for line in group]
        pitch = round(face.size*1.24)
        if len(lines) <= 5 and len(lines)*pitch+2*stroke <= (bottom-y)*SCALE:
            return (x,y,right,bottom), lines, face, pitch, stroke
    raise ValueError('Cümle haritayı kapatmadan okunabilecek boyutta sığmıyor')


def title_layer(headline, w, h, protected):
    """Create one reusable, tightly cropped BGRA layer for the whole video."""
    (x,y,right,bottom), lines, face, pitch, stroke = layout(headline, w, h, protected)
    width, height = (right-x)*SCALE, (bottom-y)*SCALE
    image = Image.new('RGBA', (width, height))
    draw = ImageDraw.Draw(image)
    baseline = (height - len(lines)*pitch)/2 + pitch*.80
    for line in lines:
        xx = (width - _width(face, line))/2
        for part, is_icon in _runs(line):
            if is_icon:
                icon = emoji(part).copy()
                icon.thumbnail((face.size, face.size), Image.Resampling.LANCZOS)
                image.alpha_composite(icon, (round(xx+(face.size*1.06-icon.width)/2),
                                             round(baseline-face.size*.36-icon.height/2)))
                xx += face.size*1.06
            else:
                draw.text((round(xx),round(baseline)), part, anchor='ls', font=face,
                          fill='white', stroke_width=stroke, stroke_fill='black')
                xx += face.getlength(part)
        baseline += pitch
    bounds = image.getbbox()
    if not bounds or bounds[0] <= 0 or bounds[1] <= 0 or bounds[2] >= width or bounds[3] >= height:
        raise ValueError('Yazı güvenli alan dışına taştı')
    image = image.resize((right-x, bottom-y), Image.Resampling.LANCZOS)
    data = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGBA2BGRA)
    return (x,y,right,bottom), data


def prepare(headline):
    """Only a complete title is stored privately, never the emoji glyphs."""
    _, data = title_layer(headline, *CANVAS, None)
    ok, png = cv2.imencode('.png', data)
    if not ok:
        raise RuntimeError('Başlık kaydedilemedi')
    return png.tobytes()


def place(png, w, h, protected):
    """Fit the pre-rendered title within the available space above the map."""
    data = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED)
    x0, y0, x1, y1 = safe_box(*CANVAS, None)
    if data is None or data.shape != (y1-y0, x1-x0, 4) or not data[:, :, 3].any():
        raise ValueError('Hazır başlık dosyası geçersiz')
    x, y, right, bottom = safe_box(w, h, protected)
    scale = min((right-x)/data.shape[1], (bottom-y)/data.shape[0])
    width, height = round(data.shape[1]*scale), round(data.shape[0]*scale)
    left = (x+right-width)//2
    top = (y+bottom-height)//2
    return (left, top, left+width, top+height), cv2.resize(
        data, (width, height), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)


def apply(pixels, layer):
    (x,y,right,bottom), data = layer
    target = pixels[y:bottom, x:right]
    alpha = data[:, :, 3:].astype(np.uint16)
    target[:] = (data[:, :, :3]*alpha + target*(255-alpha) + 127)//255
