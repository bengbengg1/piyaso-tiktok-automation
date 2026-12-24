"""Exercise the real preview helper against an offline fixture only."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright
import studio_preview

HTML = """<!doctype html><meta charset="utf-8">
<input type="file" accept="video/*">
<div data-contents="true" contenteditable="true"></div>
<button data-e2e="post_video_button" onclick="document.title='posted'">Post</button>
<button onclick="document.querySelector('#favourite').hidden=false">Sounds</button>
<button hidden id="favourite" onclick="document.querySelector('section').hidden=false">Favorites</button>
<section hidden>
<div class="MusicPanelMusicItem__content">
<div class="MusicPanelMusicItem__infoBasicTitle">Deneme A</div>
<button onclick="document.title='A'">Select</button></div>
<div class="MusicPanelMusicItem__content">
<div class="MusicPanelMusicItem__infoBasicTitle">Deneme B</div>
<button onclick="document.title='B'">Select</button></div>
<button onclick="document.querySelector('section').hidden=true;document.title+=' saved'">Save</button>
</section>"""


class Fixture:
    url = 'https://www.tiktok.com/@piyasoo.com'

    def __init__(self, page):
        self.page = page

    def goto(self, url, **kwargs):
        return self.page.goto('https://fixture.invalid/studio', **kwargs)

    def __getattr__(self, key):
        return getattr(self.page, key)


def main():
    with sync_playwright() as pw, TemporaryDirectory() as tmp:
        chrome = shutil.which('google-chrome') or shutil.which('chromium')
        browser = pw.chromium.launch(executable_path=chrome)
        page = browser.new_page(offline=True, service_workers='block')
        page.set_default_timeout(4000)
        blocked = []

        def isolate(route):
            if route.request.url == 'https://fixture.invalid/studio':
                return route.fulfill(content_type='text/html', body=HTML)
            blocked.append(route.request.method)
            route.abort()

        page.route('**/*', isolate)
        video = Path(tmp)/'fixture.mp4'
        video.write_bytes(b'not a real video')
        caption = 'Önizleme #deneme'
        studio_preview.studio(Fixture(page), video, caption)
        assert page.locator('#favourite').is_hidden()
        assert page.title() == ''
        assert page.locator('[data-contents]').inner_text() == caption
        page.get_by_text('Post', exact=True).click()
        assert page.title() == ''
        assert not blocked
        print('Offline fixture: music panel untouched, caption matched, Post blocked, zero external requests.')
        browser.close()


if __name__ == '__main__':
    main()
