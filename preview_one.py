"""One local review using the existing Piyaso Windows profile. No publication."""
import json
import os
from pathlib import Path
import re
import sys
import manual_copy as library
import storage_client as storage

HERE = Path(__file__).resolve().parent
ACCOUNT = 'piyasoo.com'


def validate(item):
    headline = item['headline']
    if library.identifier(headline) != item.get('id') or not headline.strip():
        raise ValueError('Piyaso metin kaydı doğrulanamadı.')
    return item


def queue_item(s3):
    claims = {key for key, _ in library.keys(s3, library.CLAIMS)}
    for key, _ in library.keys(s3, library.STOCK):
        ident = key.split('/')[-1]
        if library.CLAIMS + ident in claims or library.get(s3, library.USED + ident) is not None:
            continue
        item = library.get(s3, key)
        if item and item['id'] + '.json' == ident:
            return validate(item)
    raise library.StockEmpty('Kullanılabilir yeni cümle yok.')


def source():
    if os.getenv('R2_ACCESS_KEY_ID') and os.getenv('R2_SECRET_ACCESS_KEY'):
        s3=storage.client()
        record=library.get(s3,'drafts/piyaso/test-canva/tek-metin.json')
        return validate(record) if record else queue_item(s3)
    from tkinter import Tk, filedialog
    root = Tk()
    root.withdraw()
    path = filedialog.askopenfilename(title='Cloudflare R2 — tek-metin.json dosyasını seçin',
                                      filetypes=[('Piyaso', '*.json')])
    root.destroy()
    if not path:
        raise SystemExit('İptal edildi.')
    return validate(json.loads(Path(path).read_text(encoding='utf-8-sig')))


def render(item, folder):
    import av
    import tiktok_title as title
    from PIL import Image, ImageDraw, ImageFont
    def windows_emoji(symbol):
        face = ImageFont.truetype(str(Path(os.environ['WINDIR'])/'Fonts'/'seguiemj.ttf'),128)
        image = Image.new('RGBA',(320,320))
        ImageDraw.Draw(image).text((160,160),symbol,anchor='mm',font=face,embedded_color=True)
        if not image.getbbox():
            raise ValueError('Emoji okunamadı.')
        return image.crop(image.getbbox())
    if sys.platform == 'win32':
        title.emoji = windows_emoji
    layer = title.title_layer(item['headline'],1080,1920,(390,590,930,1540))
    video = folder/'video.mp4'
    with av.open(str(HERE/'Canva.mp4')) as src, av.open(str(video),'w') as out:
        stream = out.add_stream('libx264',rate=30)
        stream.width,stream.height,stream.pix_fmt = 1080,1920,'yuv420p'
        stream.options = {'preset':'veryfast','crf':'17'}
        count = 0
        for frame in src.decode(video=0):
            pixels = frame.to_ndarray(format='bgr24')
            title.apply(pixels,layer)
            out.mux(stream.encode(av.VideoFrame.from_ndarray(pixels,format='bgr24')))
            count += 1
        out.mux(stream.encode())
    if count != 180:
        raise ValueError('Eksik video.')
    tags = json.loads((HERE/'config.json').read_text(encoding='utf-8'))['hashtags']
    caption = (item['caption']+' '+tags).strip()
    (folder/'caption.txt').write_text(caption,encoding='utf-8')
    return video,caption


def studio(page,video,caption):
    from vendor import tiktokautouploader as uploader
    from tiktok_delivery import Controls
    page.goto('https://www.tiktok.com/@me',wait_until='domcontentloaded')
    expected = re.compile(r'^https://www\.tiktok\.com/@piyasoo\.com/?(?:[?#].*)?$')
    if not expected.fullmatch(page.url):
        print('TikTok menüsünden kendi Profil sayfanızı açın. 2 dakika beklenecek.')
        page.wait_for_url(expected,timeout=120000)
    page.goto(uploader.UPLOAD_URL,wait_until='domcontentloaded')
    uploader._set_video_input(page,str(video))
    uploader._add_description_and_hashtags(page,Controls,str(video),caption,None,False,True)
    if page.locator('div[data-contents="true"]').inner_text().split() != caption.split():
        raise ValueError('Açıklama eşleşmedi.')
    page.wait_for_selector('button:has-text("Sounds")',timeout=90000)
    page.locator('button:has-text("Sounds")').last.click()
    page.locator('button:has-text("Favorites"), button#favourite, div#favourite button').first.click()
    cards=page.locator('div[class*="MusicPanelMusicItem__content"]')
    cards.first.wait_for(timeout=20000)
    names=cards.first.locator('div[class*="MusicPanelMusicItem__infoBasicTitle"]').inner_text().strip()
    if not names or not uploader.select_sound_from_favorites(page,names,Controls,False,True):
        raise ValueError('Favori seçilemedi.')
    page.get_by_role('button',name='Save',exact=True).first.click()
    cards.first.wait_for(state='hidden',timeout=20000)
    return names


def main():
    os.environ['PUBLISH_ENABLED']='false'
    profile=Path.home()/'.piyaso-tiktok'/('profile-'+ACCOUNT)
    if not profile.is_dir():
        raise SystemExit('piyasoo.com profili bulunamadı.')
    item=source()
    folder=HERE/'onizleme'
    folder.mkdir(exist_ok=True)
    print('Tek test videosu hazırlanıyor.',item['headline'])
    video,caption=render(item,folder)
    print(video,caption)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        ctx=pw.chromium.launch_persistent_context(str(profile),headless=False)
        try:
            page=ctx.new_page()
            print('Favori seçimi:',studio(page,video,caption))
            input('Önizlemeyi inceleyin. Paylaşmadan kapatmak için bu pencerede Enter tuşuna basın.')
        finally:
            ctx.close()


if __name__=='__main__':
    main()
