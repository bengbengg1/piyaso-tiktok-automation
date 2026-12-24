"""MIT, Haziq Khalid. TikTokAutoUploader 470888f59f0fd57349ae5ebce150475285abced0.
Selected functions from tiktokautouploader/function.py. Favorites and mix only.
"""
import time
UPLOAD_URL = "https://www.tiktok.com/tiktokstudio/upload?from=upload&lang=en"
DRAFT_URL = "https://www.tiktok.com/tiktokstudio/content?tab=draft"
CONTENT_URL = "https://www.tiktok.com/tiktokstudio/content"


class TikTokUploadError(RuntimeError):
    """Raised when a TikTok upload fails or cannot be confirmed.

    Replaces sys.exit() so callers can catch upload failures without
    SystemExit propagating to the host process (critical in async
    and multi-threaded environments).
    """
    pass


def select_sound_from_favorites(page, sound_name, sim=None, stealth=False, suppressprint=False):
    """
    Selects a sound from the favorites tab by searching through the list.
    Returns True if sound was found and selected, False otherwise.
    """
    try:
        if stealth:
            time.sleep(1)
        try:
            page.click('button:has-text("Favorites")')
        except Exception:
            try:
                page.click("button#favourite")
            except Exception:
                page.click("div.TUXTabBar-item#favourite button")

        time.sleep(1)
        if stealth:
            time.sleep(1)

        page.wait_for_selector('div[class*="MusicPanelMusicItem__content"]', timeout=50000)
        time.sleep(2.5)

        music_cards = page.locator('div[class*="MusicPanelMusicItem__content"]')
        card_count = music_cards.count()

        if not suppressprint:
            print(f"Found {card_count} favorite sounds, searching for '{sound_name}'...")

        keywords = sound_name.split()
        keywords_lower = [kw.lower() for kw in keywords if kw.strip()]

        if not suppressprint and len(keywords_lower) > 1:
            print(f"Searching for sounds containing all keywords: {keywords_lower}")

        found = False
        for i in range(card_count):
            try:
                card = music_cards.nth(i)
                title_element = card.locator('div[class*="MusicPanelMusicItem__infoBasicTitle"]')
                title_text = title_element.inner_text() if title_element.count() > 0 else ""
                other_element = card.locator('div[class*="MusicPanelMusicItem__infoBasicDesc"]')
                other_text = other_element.inner_text() if other_element.count() > 0 else ""

                combined_text = f"{title_text} {other_text}".strip().lower()
                all_keywords_match = all(kw in combined_text for kw in keywords_lower)

                if all_keywords_match and combined_text:
                    display_title = title_text if title_text else "Unknown"
                    if not suppressprint:
                        print(f"Found matching sound: '{display_title} {other_text}'")

                    if stealth:
                        time.sleep(0.5)

                    if sim:
                        sim.prepare_for_interaction(card)
                        time.sleep(0.3)
                        sim.click(card)
                    else:
                        card.hover()
                        time.sleep(0.3)
                        card.click()

                    card.locator("button").last.click()
                    if stealth:
                        time.sleep(1)

                    found = True
                    break
            except Exception:
                continue

        return found

    except Exception as e:
        if not suppressprint:
            print(f"Error in favorites search: {e}")
        return False


def _set_video_input(page, video):
    try:
        page.set_input_files('input[type="file"][accept="video/*"]', f"{video}")
    except Exception:
        raise TikTokUploadError(
            "ERROR: FAILED TO INPUT FILE. Possible Issues: Wifi too slow, file directory wrong, or check documentation to see if captcha is solvable"
        )


def _add_description_and_hashtags(page, sim, video, description, hashtags, stealth, suppressprint):
    page.wait_for_selector('div[data-contents="true"]')

    time.sleep(0.5)
    if page.locator("button:has-text('Cancel')").is_visible():
        print("Tutorial pop-up detected, dismissing...")
        page.click("button:has-text('Cancel')")
    if page.locator("button:has-text('Got it')").is_visible():
        page.click("button:has-text('Got it')")

    desc_box = page.locator('div[data-contents="true"]')
    sim.click(desc_box)

    if not suppressprint:
        print(
            "Entered File, waiting for tiktok to load onto their server, this may take a couple of minutes, depending on your video length"
        )

    time.sleep(0.5)
    if description is None:
        raise TikTokUploadError("ERROR: PLEASE INCLUDE A DESCRIPTION")

    for _ in range(len(video) + 2):
        page.keyboard.press("Backspace")
        page.keyboard.press("Delete")

    time.sleep(0.5)
    sim.type(desc_box, description)

    if hashtags is not None:
        for hashtag in hashtags:
            if hashtag[0] != "#":
                hashtag = "#" + hashtag

            page.keyboard.type(hashtag)
            time.sleep(0.5)
            try:
                if stealth:
                    time.sleep(2)
                page.click(f'span.hash-tag-topic:has-text("{hashtag}")', timeout=1000)
            except Exception:
                try:
                    page.click("span.hash-tag-topic", timeout=1000)
                except Exception:
                    page.keyboard.press("Backspace")
                    try:
                        page.click("span.hash-tag-topic", timeout=1000)
                    except Exception:
                        if not suppressprint:
                            print(f"Tik tok hashtag not working for {hashtag}, moving onto next")
                        page.keyboard.type(f"{hashtag[-1]} ")

    if not suppressprint:
        print("Description and Hashtags added")


def _wait_for_upload_ready(page):
    content_check_btn = page.locator(
        "div.common-modal-footer > button[data-type='neutral']", has_text="Cancel"
    )
    if content_check_btn.is_visible():
        content_check_btn.click()

    try:
        page.wait_for_selector('button:has-text("Post")[aria-disabled="false"]', timeout=1200000)
    except Exception:
        raise TikTokUploadError(
            "ERROR: TIK TOK TOOK TOO LONG TO UPLOAD YOUR FILE (>20min). Try again, if issue persists then try a lower file size or different wifi connection"
        )


def _pick_sound(page, sound_name, sim, stealth, suppressprint, search_mode):
    sound_found = False
    if search_mode == "favorites":
        sound_found = select_sound_from_favorites(
            page,
            sound_name,
            sim=sim,
            stealth=stealth,
            suppressprint=suppressprint,
        )
    else:
        raise ValueError("Favorites only")

    if not sound_found:
        raise TikTokUploadError(f"ERROR: SOUND '{sound_name}' NOT FOUND")


def _add_sound_from_upload_page(page, sound_name, sound_aud_vol, sim, stealth, suppressprint, search_mode):
    sound_fail = False
    if sound_name is None:
        return sound_fail

    try:
        if stealth:
            time.sleep(2)
        sounds_btn = page.locator("button:has-text('Sounds')").last
        sim.click(sounds_btn)
    except Exception:
        sound_fail = True

    if sound_fail:
        return sound_fail

    time.sleep(1.5)
    _pick_sound(page, sound_name, sim, stealth, suppressprint, search_mode)

    if sound_aud_vol != "mix":
        try:
            raise ValueError("Mix only")
        except Exception:
            raise TikTokUploadError("ERROR ADJUSTING SOUND VOLUME: please try again or use the default 'mix'.")

    page.wait_for_selector("button:has-text('Save')")
    if stealth:
        time.sleep(1)
    page.locator("button:has-text('Save')").first.click()

    if not suppressprint:
        print("Added sound")

    return sound_fail


def _submit_upload(page, schedule, stealth, suppressprint, post_success_wait, schedule_success_wait):
    try:
        if schedule is None:
            if stealth:
                time.sleep(1)
            try:
                # 1. Le bot clique sur le bouton "Publier" classique
                page.click('button:has-text("Post")[data-e2e="post_video_button"]', timeout=2000)

                # --- LE CORRECTIF EST ICI ---
                try:
                    # 2. Si la pop-up "Continue to post?" apparaît, il clique sur "Post now"
                    page.locator('button:has-text("Post now")').click(timeout=3000)
                except Exception:
                    pass # S'il n'y a pas de pop-up, il continue tranquillement
                # ----------------------------

                page.wait_for_url(url=CONTENT_URL, timeout=2000)

            except Exception:
                # Sécurisation du deuxième clic (fallback)
                try:
                    page.click('button:has-text("Post")[aria-disabled="false"]', timeout=2000)
                except Exception:
                    pass

                # --- LE CORRECTIF (2ème vérification au cas où) ---
                try:
                    page.locator('button:has-text("Post now")').click(timeout=3000)
                except Exception:
                    pass
                # --------------------------------------------------

                try:
                    page.wait_for_url(url=CONTENT_URL, timeout=2000)
                except Exception:
                    print(
                        "POSSIBLE ERROR: Cannot confirm if uploaded successfully, Please check account in a minute or two to confirm"
                    )
                    return "Error"

            uploaded = False
            checks = 0
            while not uploaded:
                if page.locator(':has-text("Leaving the page does not interrupt")').nth(0).is_visible():
                    time.sleep(post_success_wait)
                    break
                time.sleep(0.2)
                checks += 1
                if checks == 25:
                    break
        else:
            if stealth:
                time.sleep(1)

            # Clic pour valider la programmation
            page.click('button:has-text("Schedule")', timeout=10000)

            # --- LE CORRECTIF POUR LE SCHEDULE EST ICI ---
            try:
                page.locator('button:has-text("Post now")').click(timeout=3000)
            except Exception:
                pass
            # ---------------------------------------------

            uploaded = False
            checks = 0
            while not uploaded:
                if page.locator(':has-text("Leaving the page does not interrupt")').nth(0).is_visible():
                    time.sleep(schedule_success_wait)
                    break
                time.sleep(0.2)
                checks += 1
                if checks == 25:
                    break

        if not suppressprint:
            print("Done uploading video, NOTE: it may take a minute or two to show on TikTok")
    except Exception:
        time.sleep(2)
        raise TikTokUploadError(
            "POSSIBLE ERROR UPLOADING: Cannot confirm if uploaded successfully, Please check account in a minute or two to confirm."
        )

    time.sleep(1)
    page.close()
    return None
