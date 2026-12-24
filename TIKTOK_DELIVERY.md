# Piyaso ve TikTokAutoUploader

Kaynak [TikTokAutoUploader](https://github.com/haziq-exe/TikTokAutoUploader/blob/470888f59f0fd57349ae5ebce150475285abced0/tiktokautouploader/function.py), MIT. Lisans ve seçilen kaynak fonksiyonlar vendor/tiktokautouploader içinde. Favori seçimi, dosya, açıklama, ses paneli, hazır olma kontrolü ve gönderim kodu bu sürümden alınmıştır. Genel müzik araması ve ses düzeyi değiştirme kapalıdır. Hazırlık zaman aşımı 20 dakikadır. Standart Playwright kullanılır. CAPTCHA çözme, gizleme ve proxy araçları dahil edilmez.

## Kullanım

Piyaso bağımlılıklarına ek olarak aşağıdaki komutları çalıştırın.

```
python -m pip install -r requirements-tiktok.txt
python -m playwright install chromium
python -m unittest test_tiktok_delivery
```

check_tiktok_offline.py, /usr/bin/chromium bulunan Linux ortamında örnek bir sayfa kullanır. Gerçek TikTok bağlantısı kurmaz.

Mevcut R2 yapılandırmasıyla aşağıdaki komut yalnızca plan oluşturur. TASLAK yerine drafts/piyaso/ready/ altındaki 28 karakterlik kimliği yazın. Hazır video, caption.txt ve metadata.json birlikte doğrulanır. Dört hesap için aynı makinede ayrı hesap adları kullanın.

```
python tiktok_delivery.py hesap1 TASLAK --favorite "Sanatçı Parça" --favorite "Diğer Sanatçı Parça"
```

Yalnız ilgili hesabın favorilerindeki ticari kullanımına izin verilen ses adlarını belirtin. Otomatik favori listesi aktarımı yok. Kaynak kod görünen kartlarda tüm kelimelerin bulunduğu ilk sonucu seçer. Benzer başlıklar karışabilir. Liste genelinde en uzun süredir planlanmayan ses önceliklidir. Aynı hesap ve taslak yeniden planlandığında seçim korunur. Durum ve profiller kullanıcının ~/.piyaso-tiktok dizinindedir. Bu dizini paylaşmayın. Geçici Actions makineleri için kalıcı durum sağlamaz.

## Yayın sınırı

Bu isteğe bağlı komut mevcut Buffer veya günlük görevleri değiştirmez. Mevcut clean_queue taslakları inceleme bekler ve yayınlanamaz. Canlı yol için onay sisteminin metadata.json içinde publish_allowed=true, human_quality_review_required=false, commercial_use_authorized=true ve approved_account alanında hedef hesap adını doğrulaması gerekir. Bu değişiklik onay vermez. Ayrıca PUBLISH_ENABLED=true, --publish ve önceden aynı makinede python tiktok_delivery.py hesap1 --login ile açılmış hesap oturumu gerekir. Yayın herkese açık olabilir. Her hesap kendi favorilerini görür. Arayüz veya doğrulama değişiklikleri işlemi engelleyebilir. Belirsiz gönderimler pending kalır ve yeniden gönderilmez. Kaynak gönderim işlevi yavaş yanıtta ikinci tıklama deneyebilir. Gerçek hesapta sınanmamıştır.
