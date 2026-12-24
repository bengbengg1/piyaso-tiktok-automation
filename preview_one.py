"""One local review using the existing Piyaso Windows profile. No publication."""
import json
import os
from pathlib import Path
from studio_preview import studio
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


def render(item, folder, title_png=None):
    """Use the same Apple title layer and video encoder as the private queue."""
    import tiktok_title as title
    import clean_video
    if title_png is None:
        title_png = title.prepare(item['headline'])
    bounds = (390,590,930,1540)
    layer = title.place(title_png,1080,1920,bounds)
    video = folder/'video.mp4'
    count = clean_video._restore(str(HERE/'Canva.mp4'),None,None,str(video),bounds,layer)
    if count != 180:
        raise ValueError('Eksik video.')
    tags = json.loads((HERE/'config.json').read_text(encoding='utf-8'))['hashtags']
    caption = (item['caption']+' '+tags).strip()
    (folder/'caption.txt').write_text(caption,encoding='utf-8')
    return video,caption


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
