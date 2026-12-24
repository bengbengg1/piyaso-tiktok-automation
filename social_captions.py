"""Stable caption selection for scheduled drafts, independent of video titles."""
from datetime import datetime

CAPTIONS = (
    'Uygulamanın adı Piyasoo',
    'Bir tur atıp dönecektik. Piyasoo’yu kim açtı şimdi?',
    'Soracaklar için uygulama Piyasoo',
    '“Nereye gidiyoruz?” sorusunu bu akşam Piyasoo’ya bıraktık',
    'Herkes nerede diye merak edenlere Piyasoo',
    'Gruba tek bir Piyasoo ekran görüntüsü attım. Herkes hazır',
    'Biz bulduk, siz de bulun. Piyasoo',
    'Kahveler alındı, sıra Piyasoo’dan rota seçmeye geldi',
    'Uygulamayı soranlar olmuş, Piyasoo',
    'Piyasoo’da yoklama alıyoruz. “Evdeyim” diyenler nerede?',
    'Bunu da bizden duymuş olmayın… Piyasoo',
    'Sakin bir akşam geçirecektik. Sonra biri Piyasoo’yu açtı',
    'Piyasoo’yu indirdikten sonra sorumluluk kabul etmiyoruz',
    'Bugün direksiyon sende, Piyasoo bende',
    'Piyasanın yeni adresi Piyasoo',
    'Bizim grubun karar verme süresi Piyasoo’dan önce 3 saatti',
    'Piyasoo’yu indirip sonra teşekkür edersiniz',
    'Piyasoo’da bir post gördük diye bütün ekip toplandı',
    'Bir arkadaşım önerdi, Piyasoo bağımlısı olduk',
    'Piyasoo’yu gruba atan arkadaşın bu akşam kahvesi benden',
    'Piyasoo’yu kim yaptıysa eline sağlık',
    'Arabaya binince ilk soru artık “Piyasoo’ya baktın mı?”',
    'Piyasoo açık, biz hâlâ “Siz nereye isterseniz” diyoruz',
    'Piyasoo’da gördüğümüz yere tesadüfen uğrayacağız',
    'Önce Piyasoo’ya bir bakalım, sonra eve döneriz söz',
    'Piyasoo’yu açtım. Bizimkiler çoktan ikinci turda',
    'Piyasoo’da bu akşam hangi semt önde?',
)


def channel_times(channel, config, day):
    weekday = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")[day.weekday()]
    overrides = config.get("weekday_times", {}).get(channel, {})
    if weekday in overrides:
        return overrides[weekday]
    return config.get('channel_times', {}).get(channel, config['posting_times']['2'])


def scheduled_caption(channel, scheduled_at, config):
    when = datetime.fromisoformat(scheduled_at)
    times = channel_times(channel, config, when.date())
    slot = times.index(when.strftime('%H:%M'))
    offset = config['draft_channels'].index(channel) * 4
    index = (when.toordinal() * len(times) + slot + offset) % len(CAPTIONS)
    return CAPTIONS[index]
