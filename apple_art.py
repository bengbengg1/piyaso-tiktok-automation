"""Read a pinned sprite sheet without sending any caption or glyph choices."""
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
from urllib.request import urlopen
from urllib.error import URLError
from PIL import Image

BASE = 'https://raw.githubusercontent.com/iamcal/emoji-data/e77759c296ed37beb0dbd63908b43d8619509c6d/'
HASHES = {
    'emoji.json': '8736d721991e48c41c57acc46b65e5d32258a45e4bcdebcc6012f420f81e775d',
    'sheet_apple_64.png': '41d18ec0793a7cfde47c06b994e9848de39ad50bf0abb453cb2fe9d845eea543',
}


def fetch(name):
    for attempt in range(3):
        try:
            with urlopen(BASE + name, timeout=30) as response:
                data = response.read(32 * 1024 * 1024)
            if sha256(data).hexdigest() != HASHES[name]:
                raise RuntimeError('Emoji kaynağı doğrulanamadı')
            return data
        except (URLError, TimeoutError):
            if attempt == 2:
                raise


@lru_cache(maxsize=1)
def atlas():
    index = {}
    for entry in json.loads(fetch('emoji.json')):
        for row in [entry, *entry.get('skin_variations', {}).values()]:
            if row['has_img_apple']:
                key = ''.join(chr(int(n, 16)) for n in row['unified'].split('-'))
                index[key.replace('\ufe0f', '')] = (row['sheet_x'], row['sheet_y'])
    sheet = Image.open(BytesIO(fetch('sheet_apple_64.png'))).convert('RGBA')
    return index, sheet


@lru_cache(maxsize=128)
def emoji(symbol):
    index, sheet = atlas()
    coords = index.get(symbol.replace('\ufe0f', ''))
    if coords is None:
        raise ValueError('Apple setinde desteklenmeyen emoji')
    x, y = (n * 66 + 1 for n in coords)
    icon = sheet.crop((x, y, x+64, y+64))
    if not icon.getbbox():
        raise ValueError('Boş emoji görseli')
    return icon.crop(icon.getbbox()).resize((128, 128), Image.Resampling.LANCZOS)
