from playwright.sync_api import sync_playwright
from tiktok_delivery import prepare
from tempfile import TemporaryDirectory
from pathlib import Path
with sync_playwright() as p, TemporaryDirectory() as tmp:
 b=p.chromium.launch(executable_path='/usr/bin/chromium')
 page=b.new_page(offline=True)
 page.set_default_timeout(3000)
 page.set_content("""<input type="file" accept="video/*"><div data-contents="true" contenteditable="true"></div>
 <button aria-disabled="false">Post</button><button>Sounds</button><button>Favorites</button>
 <div class="MusicPanelMusicItem__content"><div class="MusicPanelMusicItem__infoBasicTitle">Example</div>
 <button onclick="document.title='selected'">select</button></div>
 <button onclick="document.title+=' saved'">Save</button>""")
 video=Path(tmp)/'video.mp4'
 video.write_bytes(b'fixture')
 prepare(page,video,'Örnek metin #Piyaso','Example')
 assert page.title()=='selected saved',page.title()
 print(page.title())
 b.close()
