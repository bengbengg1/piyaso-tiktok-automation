"""Optional TikTokAutoUploader delivery for reviewed Piyaso ready drafts."""
import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory

from vendor import tiktokautouploader as uploader


class Controls:
    @staticmethod
    def prepare_for_interaction(element):
        element.scroll_into_view_if_needed()

    @staticmethod
    def click(element):
        element.click()

    @staticmethod
    def type(element, text):
        element.page.keyboard.insert_text(text)


def prepare(page, video, caption, sound):
    if not sound.strip() or not caption.strip():
        raise ValueError('Favori ses ve açıklama gerekli')
    uploader._set_video_input(page, str(video))
    uploader._add_description_and_hashtags(page, Controls, str(video), caption, None, False, True)
    uploader._wait_for_upload_ready(page)
    failed = uploader._add_sound_from_upload_page(page, sound, 'mix', Controls, False, True, 'favorites')
    if failed:
        raise RuntimeError('Ses paneli açılamadı')
    text = page.locator('div[data-contents="true"]').inner_text()
    if text.split() != caption.split():
        raise RuntimeError('Açıklama doğrulanamadı')


def read_draft(draft, folder):
    if not re.fullmatch('[0-9a-f]{28}', draft):
        raise ValueError('Geçersiz taslak kimliği')
    import storage_client as storage
    prefix = 'drafts/piyaso/ready/' + draft + '/'
    def get(name):
        data = storage.download(storage.bucket_name('assets'), prefix + name)
        if not data:
            raise RuntimeError('Eksik dosya ' + name)
        return data
    meta = json.loads(get('metadata.json'))
    caption = get('caption.txt').decode().strip()
    if not caption or meta.get('manual_copy') is not True or not meta.get('library_id') or meta['caption'] != caption:
        raise ValueError('Kütüphane kaydı ve açıklama doğrulanamadı')
    suffix = Path(meta['source_key']).suffix.lower()
    if suffix not in ('.mp4', '.mov', '.mkv'):
        raise ValueError('Geçersiz video')
    video = Path(folder) / ('video' + suffix)
    video.write_bytes(get(video.name))
    return video, caption, meta


def reserve(db, account, draft, sounds):
    db.execute('CREATE TABLE IF NOT EXISTS jobs(account TEXT,draft TEXT,sound TEXT,status TEXT,PRIMARY KEY(account,draft))')
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = db.execute('SELECT sound,status FROM jobs WHERE account=? AND draft=?',(account,draft)).fetchone()
        if existing:
            if existing[1] != 'planned' or existing[0] not in sounds:
                raise ValueError('Önceki işlem kontrol edilmeli')
            return existing[0]
        history = dict(db.execute('SELECT sound,max(rowid) FROM jobs GROUP BY sound'))
        sound = min(sounds, key=lambda s: history.get(s,0))
        db.execute("INSERT INTO jobs VALUES(?,?,?,'planned')",(account,draft,sound))
        return sound


def main():
    p = argparse.ArgumentParser()
    p.add_argument('account')
    p.add_argument('draft', nargs='?')
    p.add_argument('--login',action='store_true')
    p.add_argument('--favorite',action='append',default=[])
    p.add_argument('--publish',action='store_true')
    args = p.parse_args()
    account = args.account.lower().lstrip('@')
    if not re.fullmatch(r'[a-z0-9_][a-z0-9_.]{0,23}', account):
        p.error('Geçersiz hesap')
    root = Path.home()/'.piyaso-tiktok'
    root.mkdir(mode=0o700,exist_ok=True)
    profile = root/('profile-'+account)
    if args.login:
        if args.publish or args.draft:
            p.error('Oturum açma ayrı çalışır')
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            context = pw.chromium.launch_persistent_context(str(profile),headless=False)
            context.new_page().goto('https://www.tiktok.com/login')
            input('Hesabı doğruladıktan sonra Enter tuşuna basın. ')
            context.close()
        return
    sounds = [s.strip() for s in args.favorite if s.strip()]
    if not args.draft or not sounds:
        p.error('Taslak ve en az bir izinli --favorite gerekli')
    with TemporaryDirectory() as folder:
        video, caption, meta = read_draft(args.draft,folder)
        if args.publish and (os.getenv('PUBLISH_ENABLED') != 'true' or
                             meta.get('publish_allowed') is not True or
                             meta.get('human_quality_review_required') is not False or
                             meta.get('commercial_use_authorized') is not True or
                             meta.get('approved_account') != account):
            p.error('Yayın kapalı veya bu hesap için onay eksik')
        db = sqlite3.connect(root/'jobs.sqlite')
        sound = reserve(db,account,args.draft,sounds)
        print(account, args.draft, sound)
        if not args.publish:
            return
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            if not profile.is_dir():
                p.error('Önce hesap oturumu açılmalı')
            context = pw.chromium.launch_persistent_context(str(profile),headless=True)
            page = context.new_page()
            page.goto('https://www.tiktok.com/@me',wait_until='domcontentloaded')
            page.wait_for_url(re.compile(r'^https://www\.tiktok\.com/@'+re.escape(account)+r'/?(?:[?#].*)?$'),timeout=15000)
            page.goto(uploader.UPLOAD_URL, wait_until='domcontentloaded')
            prepare(page,video,caption,sound)
            key = (account,args.draft)
            with db:
                if db.execute("UPDATE jobs SET status='pending' WHERE account=? AND draft=? AND status='planned'",key).rowcount != 1:
                    raise RuntimeError('Yinelenen gönderim engellendi')
            if uploader._submit_upload(page,None,False,True,0.1,0.2) == 'Error':
                raise RuntimeError('Sonuç belirsiz, hesap kontrol edilmeli')
            with db:
                db.execute("UPDATE jobs SET status='submitted' WHERE account=? AND draft=?",key)
            context.close()


if __name__ == '__main__':
    main()
