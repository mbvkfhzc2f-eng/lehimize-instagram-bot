# Lehimize AI Instagram botu

[@lehimize](https://www.instagram.com/lehimize/) hesabının paylaşımlarını Instagram'ın resmî API'siyle, saatinde yapar. GitHub'ın sunucularında ücretsiz çalışır; bilgisayarın açık olması gerekmez.

- **Her gün 19.00'da bir Reel.** Sıradaki videoyu Drive'daki "Lehimize AI Videolar" klasöründen kendisi alır, kapağı ve metniyle paylaşır, hikâyeye de koyar.
- **Kendi çalar saatini kurar.** GitHub'ın zamanlayıcısı günde 3-5 kez ve saatlerce gecikmeyle çalıştığı için bot ona güvenmez; "Uyandırma" iş akışı 6 ve 1 saatlik bekleme adımlarıyla saate yaklaşır (`uyandir.py`).
- **Takvim:** [TAKVIM.md](TAKVIM.md). Bot her çalışmada günceller.
- **Aynı gönderi iki kez gitmez.** Elle paylaştığın gönderiyi de açıklamasından tanır.
- **Hata olursa haber verir.** Depoda bir kayıt (Issues) açar, GitHub sana e-posta gönderir. Bot kendisi yeniden dener, düzelince kaydı kapatır.
- **Yapay zekâ etiketi:** Gerçekçi yapay zekâ görüntüsü olan gönderilere Instagram'ın etiketini koyar. 2 Aralık 2026'dan beri etiketsiz gerçekçi yapay zekâ içeriği önerilere girmiyor ve etiket API'de yalnız paylaşırken konabiliyor.

## Yeni video eklemek

Drive klasörüne üç dosya koy, bot sıranın sonuna kendisi ekler:

| Nereye | Dosya adı |
|---|---|
| Ana klasör | `21 Başlık.mp4` |
| Kapaklar | `21 kapak.jpg` |
| Paylaşım metinleri | `21 Başlık - metin` (Google Dokümanı) |

Numara iki haneli olsun. Kapağı ya da metni eksik olan video sıraya girmez, bot eksiği [KONTROL.md](KONTROL.md)'ye yazar. Klasörün paylaşımı "Bağlantıya sahip olan herkes: Görüntüleyen" kalmalı; bu yüzden içine özel dosya koyma.

## Anahtarlar

**Settings › Secrets and variables › Actions** altında iki secret var:

| Ad | Değer |
|---|---|
| `IG_TOKEN` | Meta'daki LINGOOF Bot uygulamasının @lehimize için ürettiği anahtar |
| `DRIVE_KLASOR` | Drive klasörünün kimliği (adresteki `folders/` sonrası) |

Instagram anahtarı üç günde bir kendiliğinden yenilenir. Bozulursa: [Meta paneli](https://developers.facebook.com/apps/1133077682509852/use_cases/customize/API-Setup/?use_case_enum=INSTAGRAM_BUSINESS) › Generate access tokens › lehimize › **Generate token**, sonra `IG_TOKEN`'ı güncelle.

## Bekleme ortamları

**Settings › Environments** altında iki ortam var ve "Wait timer" süreleri adlarıyla aynı olmalı: `bekle-360` (360 dk) ve `bekle-60` (60 dk). Silinirse bot GitHub'ın zamanlayıcısıyla, gecikmeli çalışır.

## Elle çalıştırmak

**Actions › Instagram paylaşımı › Run workflow**:

- `kontrol`: hesabı, izinleri, Drive'ı ve sırayı dener, sonucu KONTROL.md'ye yazar. Paylaşmaz.
- `dogrula`: Instagram dosyaları kabul ediyor mu diye bakar. Yayınlamaz.
- `simdi`: tarihi belli gönderileri (açılış gönderileri) beklemeden paylaşır.
- `paylas`: normal çalışma.

**Durdurmak:** Actions › Instagram paylaşımı › ⋯ › Disable workflow.

## Dosyalar

- `sira.json`: gönderiler. `zaman` varsa o saatte gider, yoksa Reel sırasına girer. `beklet: true` gönderiyi bekletir, `ortaklar: ["hesap"]` ortak gönderi yapar.
- `config.json`: Reel saati, gecikme payı, hikâye ve etiket ayarları.
- `durum.json`: neyin ne zaman paylaşıldığı.
- `bot.py`, `drive.py`, `token_store.py`, `uyandir.py`: kod. Yalnız Python standart kütüphanesi.
