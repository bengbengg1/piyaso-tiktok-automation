from pathlib import Path
import os
import re

HERE = Path(__file__).resolve().parent
ACCOUNT = 'piyasoo.com'


# Extra protection for known TikTok Studio publish controls during preview.
GUARD = r"""
(() => {
  const forbidden = /^(post|post now|publish|schedule|paylaş|şimdi paylaş|yayınla|planla|zamanla)$/i;
  const protect = e => {
    const b = e.target.closest?.('button,[role=button],[data-e2e="post_video_button"]');
    if (b && (b.dataset.e2e === 'post_video_button' || forbidden.test(b.innerText.trim()))) {
      e.preventDefault();
      e.stopImmediatePropagation();
    }
  };
  window.addEventListener('click', protect, true);
  window.addEventListener('submit', e => {e.preventDefault(); e.stopImmediatePropagation()}, true);
})();
"""

def studio(page,video,caption):
    from vendor import tiktokautouploader as uploader
    from tiktok_delivery import Controls
    page.goto('https://www.tiktok.com/@me',wait_until='domcontentloaded')
    expected = re.compile(r'^https://www\.tiktok\.com/@piyasoo\.com/?(?:[?#].*)?$')
    if not expected.fullmatch(page.url):
        print('TikTok menüsünden kendi Profil sayfanızı açın. 2 dakika beklenecek.')
        page.wait_for_url(expected,timeout=120000)
    page.add_init_script(GUARD)
    page.goto(uploader.UPLOAD_URL,wait_until='domcontentloaded')
    uploader._set_video_input(page,str(video))
    uploader._add_description_and_hashtags(page,Controls,str(video),caption,None,False,True)
    if page.locator('div[data-contents="true"]').inner_text().split() != caption.split():
        raise ValueError('Açıklama eşleşmedi.')


def main():
    os.environ['PUBLISH_ENABLED']='false'
    profile=Path.home()/'.piyaso-tiktok'/('profile-'+ACCOUNT)
    video=HERE/'video.mp4'
    caption=(HERE/'caption.txt').read_text(encoding='utf-8').strip()
    if not video.is_file() or not caption:
        raise SystemExit('Video veya açıklama eksik. Paketin tamamını ayıklayın.')
    if not profile.is_dir():
        raise SystemExit('piyasoo.com oturumu bulunamadı. İlk kurulumdaki Windows kullanıcısını seçin.')
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        ctx=pw.chromium.launch_persistent_context(str(profile),headless=False,locale='en-US')
        try:
            page=ctx.pages[0] if ctx.pages else ctx.new_page()
            print('TikTok Studio açılıyor. Paylaşım yapılmayacak.')
            try:
                studio(page,video,caption)
                print('Önizleme hazır. Müzik eklenmedi.')
            except Exception as exc:
                print('Önizleme tamamlanamadı.',type(exc).__name__)
                print('Tarayıcıyı kontrol edin. Sessiz önizleme video.mp4 dosyasında.')
            input('Paylaş düğmesine basmayın. Kapatmak için buraya dönüp Enter tuşuna basın.')
        finally:
            ctx.close()


if __name__=='__main__':
    main()
