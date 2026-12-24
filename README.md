# Piyaso · Hazır haritalı videoda yazı değişimi

Tek videonun içinde harita önceden yerleştirilmiş olmalı. VSR eski yazıyı temizler. Sistem kendi cümle kütüphanenden bir başlık alıp videoya ekler. Aynı kayıttaki açıklama ve mevcut etiketler ayrı `caption.txt` dosyasına yazılır. Yeni harita, çerçeve veya ekran kaydı eklenmez.

## Cümle ve yazı stili

- Mevcut `state/manual-copy/` kütüphanesindeki cümleler tek kullanımlıktır. Kullanılabilir cümle kalmazsa iş bekler. Yeni girişler için GitHub Actions içinde manuel reklam kütüphanesini kullan. Her satıra `cümle || açıklama` yazılabilir.
- Cümle video için ayrılır. Video ve açıklama kaydedilince kullanılmış olarak işaretlenir. Yeniden denemede gün değişse bile aynı video aynı cümleyi alır.
- [TikTok Sans](https://github.com/tiktok/TikTokSans) Bold ile beyaz, ortalı ve siyah konturlu yazı kullanılır. Boyut, satır kırılımı ve kontur Piyaso ayarlarıdır. Yazı tipi ve [SIL OFL lisansı](fonts/OFL.txt) projeye dahildir.
- GitHub Actions üzerindeki macOS işi, emojileri Apple Color Emoji ile çizip tamamlanmış şeffaf yazıyı özel R2 dizinine kaydeder. Apple font dosyası dağıtılmaz. Yazı hazır olmadan video işi başlamaz. Ubuntu işi bu yazıyı haritanın dışına yerleştirir.
- iPhone ve macOS sürümleri arasında emoji şekilleri değişebilir. Gerçek macOS çizimini sınayan test, GitHub Actions içinde ayrı çalışır.

## Kullanım

1. Hazır MP4, MOV veya MKV dosyasını özel `piyaso-tiktok-assets` R2 alanında `backgrounds/ready/` klasörüne yükle. Ayrı ekran kaydına gerek yok.
2. `Piyaso - Eski yazıyı temizle ve kütüphaneden cümle ekle` iş akışı her gün Türkiye saatiyle 09.10'da çalışır. Hemen çalıştırmak için GitHub Actions içinden **Run workflow** seç. İsteğe bağlı `source_key` alanına tek dosya yolu girebilirsin. Örneğin `backgrounds/ready/gece.mp4`. Eski `backgrounds/` klasörünün doğrudan altındaki videoları yalnızca bu şekilde seçebilirsin.
3. Özel kopyayı iş akışının özetinde gösterilen `drafts/piyaso/ready/<kimlik>/video.mp4` yolundan al. MOV ve MKV dosyaları kendi uzantılarını korur. Sonucu izle ve kontrol et. Otomatik paylaşım kapalıdır.

Tek dosya yeterlidir. Günlük üst sınır `config.json` içindeki `weekly_plan` ayarından gelir. İşlem en eski hazır dosyalardan başlar. Aynı dosya, ETag ve koruma ayarı tekrar işlenmez. Özgün dosyalar ve eski taslaklar korunur. İşlem hatasında özel `failed.json` kaydı oluşturulur. Hata nedenini giderdikten sonra tek dosya yoluyla tekrar dene. `diagnose_only` bekleyen video ve kullanılabilir cümle sayısını gösterir.

## Haritanın korunması

- Program, önceki hikâye çerçevesinin sabit mavi simgesini ve yanıt kutusunu birkaç karede arar. Bu işaretleri bulamazsa eski iki örneği kapsayan sol bölgeyi korur. Bu alan görüntünün soldan ilk %52'sini ve yukarıdan %30 ile %91 arasını kapsar.
- Harita başka yerdeyse tek dosya için `map_box` alanına soldan uzaklık, üstten uzaklık, genişlik ve yüksekliği yüzdeyle gir. Örneğin `60,30,30,45`. Video boyunca sabit bir alan kullanılır. Hareket eden bir haritada tüm konumları içine alan bir alan seç.
- Korunan alana denk gelen eski yazılar da kalır. Bu alan dışındaki tabelalar veya diğer yazılar model tarafından altyazı sanılabilir. Eski yazı algılanmasa da kütüphaneden seçilen cümle eklenir. Model hatası başarılı temizlik sayılmaz.
- Analiz için sessiz ve maskeli bir geçici video oluşturulur. Tam video, özgün kare zamanları ve ses akışlarıyla kaydedilir. Modelin değişiklik yaptığı bölgeler asıl görüntüye aktarılır. Yazı silinen videonun görüntüsü yeniden kodlanır. Uzun veya yüksek kare hızlı videolarda CPU süresi GitHub Actions sınırına ulaşabilir.

## Kurulum ve test

GitHub Actions için mevcut `R2_ENDPOINT`, `R2_ACCESS_KEY_ID` ve `R2_SECRET_ACCESS_KEY` sırlarını kullan. R2 klasörleri herkese açık olmamalıdır. Depoya özel dosya veya erişim anahtarı koyma.

Emojili cümlelerin yerel çizimi için macOS ve Swift gerekir. Video işleme için Python 3.12, FFmpeg, projenin sabitlenmiş VSR kurulumu ve STTN-DET ağırlıkları gerekir. İş akışı bunları yalnızca sırada dosya varsa kurar. Yerelde VSR kurulumu olan ortamda `VSR_HOME` ve `VSR_PYTHON` değişkenlerini ayarla.

```bash
python -m pip install -r requirements.txt
python render.py hazir.mp4 sonuc.mp4 --headline "Videoya yazılacak kendi cümlen"
python -m unittest discover -p 'test_*.py' -q
```

Eski reklam üretimiyle ilgili belgeler ve `render_day` geçmiş projeler için korunur. Zamanlanmış akış ve `render.py` komutu yukarıdaki tek video düzenini kullanır.

<details>
<summary>Eski reklam stüdyosunun sürüm notları</summary>

> **v20 / hazır VSR-STTN entegrasyonu:** [AI_YAZI_SILME_v20.md](AI_YAZI_SILME_v20.md) içinde gerçek model GitHub Actions testi, özel R2 çıktısı ve bilinen sınırlar açıklanmıştır. v20, canlı model inference başarı iddiasında bulunmaz.

> **GÜNCEL / v19:** [AI_YAZI_SILME_v19.md](AI_YAZI_SILME_v19.md) — gerçek VSR için güvenli manuel deneme, özel R2 önizleme ve 101 test. Model henüz canlı çalıştırılmadı.

> **GÜNCEL / v18:** İlk olarak [BASLA_v18.md](BASLA_v18.md) dosyasını okuyun. Kod ve CI testleri hazırdır; canlı yayın henüz açılmadı.

> **v17:** Canlı hazırlık ve kalan servis izinleri için `CANLI_KURULUM_v17.md` dosyasına bakın. Gerçek hesaplara bağlantı hâlâ sağlanmadı.

# Piyaso TikTok Studio — v16

Daily 2–3 short TikTok videos for Piyaso, with automatically selected video snippets, Piyaso-specific ad copy, native-looking on-video typography, a small application screen-recording overlay, and an optional **Buffer** publication stage. Video storage is **Cloudflare R2**; Supabase is not used.

**Current status (2026-10-30): CODE READY FOR CONFIGURATION, NOT LIVE.** Cloudflare R2 `piyaso-tiktok-assets` exists (user-created) but the Worker, real model runner, Buffer/TikTok and Groq APIs have not been verified. No TikTok post has been scheduled. Do not enable publication before the owner approves a live end-to-end test.

## Components

| Component | Implementation |
|---|---|
| Select scenes from licensed footage | OpenCV-based heuristic `scene_select.py` (motion/sharpness, not semantic understanding) |
| Detect original static text | EasyOCR from one representative frame; unconfident cases require review |
| Remove original text | Video Subtitle Remover (VSR) STTN model; needs separately installed weights and a capable runner |
| New Piyaso copy | `daily_copy.py` with Groq API (optional Ollama provider for manual use); based on user's accepted examples |
| Native TikTok overlays and small app-screen picture | FFmpeg + Pillow |
| Daily plan | Monday–Thursday 2 videos, Friday–Sunday 3; default 18-second clips |
| Store raw media and private receipts | One R2 bucket, private isolated prefixes |
| Serve finished video URLs | Read-only Cloudflare Worker bound only to the dedicated Piyaso bucket, exposing published/ paths |
| Queue TikTok video posts | Buffer GraphQL via `publish.py`, explicitly opt-in |
| Repeat every day | GitHub Actions 09:00 Türkiye time, gated by `LIVE_READY` and `PUBLISH_ENABLED`; GitHub-hosted runner only in a public repo |

## Start here

1. **`R2_SETUP.md`** — existing Cloudflare account, one bucket, credentials, and read-only Worker.
2. **`LIVE_DEPLOYMENT.md`** — remaining Buffer, Groq, GPU, GitHub and compliance steps.
3. **`BUFFER_CONNECT.md`** — connect/verify Buffer and TikTok.
4. **`AI_YAZI_SILME_KURULUM.md`** — get the original VSR model weights and runner.
5. **`NATURAL_TIKTOK_STYLE.md`**, **`PIYASO_REKLAM_DILI.md`** — approved ad styling and copy language.

## Run local tests

```bash
python -m pip install -r requirements-ocr.txt
python -m unittest discover -s tests -q
node --check worker/src/index.js
python preflight.py --live
```

A `--live` preflight failure is expected until real secrets, footage and the VSR environment are installed. Demo clips under `assets/backgrounds/` are synthetic and **cannot be published**. To test local rendering, use `examples/make_demo_assets.py`, then `python render.py --date 2026-11-02 --width 360 --height 640`.

Keep all R2, Groq, and Buffer secrets in GitHub Actions Secrets — not in the repository or chat. Never add private source footage to a public GitHub repository or the public final-video bucket. The existing app/music storage must remain unchanged.

## Current limits

- Cloudflare R2 Standard free tier is account-wide: **10 GB-month, 1M Class A, 10M Class B monthly operations**, with no egress charge; existing music storage counts too. Overages cost money.
- AI inpainting with VSR has **not** been tested against a real installed model on the daily runner.
- Buffer media must remain reachable anonymously until posting time. The Worker is read-only and serves only final approved ad paths; a `workers.dev` endpoint can be used to start without purchasing a domain but has lower production guarantees than a custom domain.
- Video and music must have appropriate commercial use permissions; changing captions does not grant these rights.


## v14: İki medya türü, ana video kategorisi yok

Yeni kurallar için `MEDYA_AYIRMA.md` ve `RELEASE_STATUS_v14.md` dosyalarına bak. Ana videolar sınıflandırılmaz; ekran kayıtları bağımsız eşleştirilir.

## v16 technical fixes

- OCR groups a stable 2–5 line TikTok caption into a single removal region from **one screenshot**. Separate distant text remains flagged for review.
- Removed stale `R2_PUBLIC_BUCKET` and `R2_STATE_BUCKET` references from the publish precheck (all roles use the verified `piyaso-tiktok-assets` bucket).
- Public GitHub repository workflows use `ubuntu-latest`, not a persistent self-hosted runner. A GPU-powered VSR deployment remains a **separate unresolved operational dependency**, not a capability demonstrated by these unit tests. The scheduled job therefore remains disabled until an isolated safe model runner is configured.
- No outside account tokens, Buffer posting, or Cloudflare Worker deployment performed.

Daily R2 sync downloads only today's selected 2–3 authorized main clips; it never downloads the entire video archive.

</details>

[TikTokAutoUploader ile isteğe bağlı favori ses entegrasyonu](TIKTOK_DELIVERY.md)
