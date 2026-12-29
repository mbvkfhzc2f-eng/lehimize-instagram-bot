#!/usr/bin/env python3
"""Lehimize AI Instagram botu.

sira.json'daki gönderileri Instagram'ın resmî API'siyle paylaşır:
  * "zaman" alanı olan gönderi o saatte gider; saati geçmişse atlanmaz, ilk fırsatta gider ("son" geçmişse atlanır).
  * "zaman" alanı olmayan Reels sırayla, her gün config.json'daki "reels_saati"nde gider.
Videolar, kapaklar ve metinler Drive klasöründen (drive.py), görseller media/ klasöründen gelir. İş akışı dosyaları GitHub
Pages'te geçici olarak yayınlar; Instagram dosyayı oradan kendisi çeker.

GitHub'ın zamanlayıcısı saatlerce gecikebildiği için bot erken uyanır, hazırlığını yapar ve saatini bekler.

  python3 bot.py hazirla   sıradaki işleri belirler, dosyalarını _site/ içine koyar (_plan.json)
  python3 bot.py paylas    _plan.json'daki işleri saatinde paylaşır, durum.json'a yazar
  python3 bot.py kontrol   hesabı, izinleri, Drive'ı ve sıradaki işleri denetler; hiçbir şey paylaşmaz
  python3 bot.py dogrula   sıradaki işler için Instagram'da hazırlık kaydı açar ama YAYINLAMAZ

Ortam: IG_TOKEN (secret), IG_TOKEN_CANLI (token_store.py), DRIVE_KLASOR (secret), SITE_ADRESI (Pages adresi),
SIMDI_PAYLAS=1 ise "zaman"ı gelmemiş açılış gönderileri de hemen gider.
Yalnızca Python standart kütüphanesi kullanılır.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import drive

KOK = Path(os.environ.get('BOT_KOK') or Path(__file__).resolve().parent)
TZ = ZoneInfo('Europe/Istanbul')
SITE = KOK / '_site'
PLAN = KOK / '_plan.json'
API_TABAN = os.environ.get('IG_API_TABAN', 'https://graph.instagram.com').rstrip('/')
ACIKLAMA_EN_FAZLA = 2200
HASHTAG_EN_FAZLA = 5
DENEME_EN_FAZLA = 3
TURLER = ('reels', 'carousel', 'gorsel', 'hikaye')


# ---------------------------------------------------------------- küçük yardımcılar
class Saat:
    """Testte sahte saatle değiştirilebilsin diye zaman buradan geçer."""
    def simdi(self):
        return datetime.now(TZ)

    def uyu(self, sn):
        time.sleep(max(0, sn))


saat = Saat()


def oku(ad, varsayilan=None):
    p = KOK / ad
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else varsayilan


def yaz(ad, veri):
    (KOK / ad).write_text(json.dumps(veri, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def zaman(s):
    return datetime.fromisoformat(s).replace(tzinfo=TZ) if s else None


def bildir(baslik, mesaj, seviye='error'):
    tek = str(mesaj).replace('%', '%25').replace('\r', '').replace('\n', '%0A')
    print(f'::{seviye} title={baslik}::{tek}', flush=True)
    ozet = os.environ.get('GITHUB_STEP_SUMMARY')
    if ozet:
        with open(ozet, 'a', encoding='utf-8') as f:
            f.write(f'### {baslik}\n\n{mesaj}\n\n')


def cikti(ad, deger):
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as f:
            f.write(f'{ad}={deger}\n')


def etiketler(metin):
    return re.findall(r'#\w*[^\W\d_]\w*', metin)


def imza(metin):
    """Açıklamanın karşılaştırma için sade hâli: harf ve rakamlar, ilk 90 karakter."""
    return re.sub(r'\W+', '', unicodedata.normalize('NFKC', metin or '').casefold())[:90]


def denetle(is_):
    """Gönderinin biçimini denetler; sorun varsa açıklamasını döndürür."""
    if is_.get('tur') not in TURLER:
        return f'bilinmeyen tür: {is_.get("tur")}'
    ac = is_.get('aciklama', '')
    if len(ac) > ACIKLAMA_EN_FAZLA:
        return f'açıklama {len(ac)} karakter (sınır {ACIKLAMA_EN_FAZLA})'
    if len(etiketler(ac)) > HASHTAG_EN_FAZLA:
        return f'{len(etiketler(ac))} hashtag var (sınır {HASHTAG_EN_FAZLA})'
    if is_['tur'] == 'reels' and not is_.get('video'):
        return 'video adı yok'
    if is_['tur'] == 'carousel' and not 2 <= len(is_.get('medya') or []) <= 20:
        return 'carousel için 2-20 görsel gerekli'
    if is_['tur'] in ('gorsel', 'hikaye') and not is_.get('medya'):
        return 'görsel yok'
    if len(is_.get('ortaklar') or []) > 3:
        return 'en fazla 3 ortak hesap olabilir'
    return None


# ---------------------------------------------------------------- Instagram API
class Api:
    def __init__(self, token, surum):
        self.token = token
        self.taban = f'{API_TABAN}/{surum}'

    def cagir(self, yontem, yol, params=None):
        govde = urllib.parse.urlencode(dict(params or {}, access_token=self.token)).encode()
        url = f'{self.taban}/{yol}'
        ist = urllib.request.Request(f'{url}?{govde.decode()}') if yontem == 'GET' else urllib.request.Request(url, data=govde, method='POST')
        son = None
        for deneme in range(3):
            try:
                with urllib.request.urlopen(ist, timeout=90) as r:
                    return json.loads(r.read().decode())
            except urllib.error.HTTPError as e:
                ayrinti = e.read().decode(errors='replace').replace(self.token, '***')
                try:
                    h = json.loads(ayrinti).get('error', {})
                    ayrinti = ' · '.join(str(x) for x in (h.get('error_user_msg') or h.get('message'), h.get('code'), h.get('error_subcode')) if x)
                except Exception:
                    pass
                # Yayınlama isteği tekrarlanmaz: sonucu belirsizse aynı gönderi iki kez çıkabilir.
                if e.code >= 500 and deneme < 2 and not yol.endswith('media_publish'):
                    son = f'{e.code} {ayrinti}'
                    saat.uyu(15 * (deneme + 1))
                    continue
                raise RuntimeError(f'Instagram {e.code} ({yol.split("/")[-1]}): {ayrinti[:400]}') from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                son = str(e).replace(self.token, '***')
                if yol.endswith('media_publish'):
                    break
                saat.uyu(15 * (deneme + 1))
        raise RuntimeError(f'Instagram bağlantı hatası ({yol.split("/")[-1]}): {son}')


def baglan(cfg):
    token = (os.environ.get('IG_TOKEN_CANLI') or os.environ.get('IG_TOKEN', '')).strip()
    if not token:
        return None, None, None
    api = Api(token, cfg.get('api_surumu', 'v24.0'))
    ben = api.cagir('GET', 'me', {'fields': 'user_id,username,account_type'})
    if ben.get('username', '').lower() != cfg['ig_kullanici'].lower():
        raise RuntimeError(f'Anahtar @{ben.get("username")} hesabına ait, @{cfg["ig_kullanici"]} olmalı.')
    return api, ben.get('user_id') or ben.get('id'), ben


def hazir_bekle(api, cid, sure):
    gecen, adim = 0, 5
    while gecen <= sure:
        d = api.cagir('GET', cid, {'fields': 'status_code,status'})
        if d.get('status_code') in ('FINISHED', 'PUBLISHED'):
            return
        if d.get('status_code') in ('ERROR', 'EXPIRED'):
            raise RuntimeError(f'Instagram dosyayı işleyemedi: {d.get("status")}')
        saat.uyu(adim)
        gecen += adim
        adim = min(adim + 5, 20)
    raise RuntimeError(f'Instagram dosyayı {sure} saniyede işleyemedi')


def hazirla_kayit(api, ig, is_, cfg):
    """Instagram'daki hazırlık kaydını (container) oluşturur, işlenmesini bekler; yayınlamaz."""
    sure = int(cfg.get('video_bekleme_sn', 900))
    ortak = {}
    if is_.get('ortaklar'):
        ortak['collaborators'] = json.dumps([u.lstrip('@') for u in is_['ortaklar']])
    if is_.get('yapay_zeka'):        # Instagram'ın yapay zekâ etiketi yalnız paylaşırken konabiliyor
        ortak['is_ai_generated'] = 'true'
    ac, url = is_.get('aciklama', ''), is_['url']
    if is_['tur'] == 'reels':
        p = {'media_type': 'REELS', 'video_url': url['video'], 'caption': ac, 'share_to_feed': 'true', **ortak}
        if url.get('kapak'):
            p['cover_url'] = url['kapak']
    elif is_['tur'] == 'hikaye':
        p = {'media_type': 'STORIES', 'image_url': url['medya'][0]}
    elif is_['tur'] == 'gorsel':
        p = {'image_url': url['medya'][0], 'caption': ac, **ortak}
        if is_.get('alt'):
            p['alt_text'] = is_['alt'][0][:1000]
    else:
        cocuk = []
        for i, u in enumerate(url['medya']):
            q = {'image_url': u, 'is_carousel_item': 'true'}
            if i < len(is_.get('alt') or []):
                q['alt_text'] = is_['alt'][i][:1000]
            cocuk.append(api.cagir('POST', f'{ig}/media', q)['id'])
        for c in cocuk:
            hazir_bekle(api, c, 180)
        p = {'media_type': 'CAROUSEL', 'children': ','.join(cocuk), 'caption': ac, **ortak}
    cid = api.cagir('POST', f'{ig}/media', p)['id']
    hazir_bekle(api, cid, sure)
    return cid


def yayinla(api, ig, cid):
    """Hazır kaydı yayınlar. Instagram "hazır" dedikten sonra bile bazen birkaç saniye "henüz hazır değil" (2207027) diyor.
    Bu hata gönderinin çıkmadığını söylüyor, o yüzden aynı kaydı kısa aralıkla yeniden denemek güvenli."""
    for deneme in range(8):
        try:
            return api.cagir('POST', f'{ig}/media_publish', {'creation_id': cid})['id']
        except RuntimeError as e:
            if '2207027' not in str(e) or deneme == 7:
                raise
            saat.uyu(15)


def zaten_var(api, ig, is_, gun=10):
    """Aynı açıklamayla son günlerde paylaşılmış gönderi (elle atılmış ya da kaydı kaçmış olabilir)."""
    if not is_.get('aciklama'):
        return None
    for m in api.cagir('GET', f'{ig}/media', {'fields': 'id,caption,permalink,timestamp', 'limit': '25'}).get('data', []):
        if imza(m.get('caption')) == imza(is_['aciklama']):
            return m
    return None


# ---------------------------------------------------------------- sıra ve takvim
def durum_oku():
    d = oku('durum.json', {}) or {}
    for k in ('paylasilan', 'slotlar', 'hatalar', 'atlanan'):
        d.setdefault(k, {})
    return d


def slot_zamani(gun, cfg):
    s, d = (int(x) for x in cfg['reels_saati'].split(':'))
    return datetime(gun.year, gun.month, gun.day, s, d, tzinfo=TZ)


def takvim(sira, durum, cfg, simdi, gun_sayisi=60):
    """Bekleyen her gönderinin planlanan zamanı, zaman sırasıyla: [(zaman, slot anahtarı ya da None, iş)]"""
    bitti = set(durum['paylasilan']) | set(durum['atlanan'])
    bekleyen = [i for i in sira if i['id'] not in bitti and not i.get('beklet')]
    plan = [(zaman(i['zaman']), None, i) for i in bekleyen if i.get('zaman')]
    kuyruk = [i for i in bekleyen if not i.get('zaman')]
    gun = (simdi - timedelta(hours=float(cfg.get('gecikme_saat', 5)))).date()
    ilk = zaman(cfg.get('reels_baslangic'))
    for n in range(gun_sayisi):
        if not kuyruk:
            break
        z = slot_zamani(gun + timedelta(days=n), cfg)
        anahtar = f'{z:%Y-%m-%d %H:%M}'
        if anahtar in durum['slotlar'] or simdi - z > timedelta(hours=float(cfg.get('gecikme_saat', 5))) or (ilk and z < ilk):
            continue
        plan.append((z, anahtar, kuyruk.pop(0)))
    return sorted(plan, key=lambda x: x[0])


def suresi_gecti(is_, simdi):
    return bool(is_.get('son')) and simdi > zaman(is_['son'])


def takvim_yaz(sira, durum, cfg):
    simdi = saat.simdi()
    ad = {'reels': 'Reel', 'carousel': 'Kaydırmalı', 'gorsel': 'Tek görsel', 'hikaye': 'Hikâye'}
    s = ['# Lehimize AI Instagram takvimi', '', f'Son güncelleme: {simdi:%d.%m.%Y %H:%M}', '', '## Sıradakiler', '',
         '| Tarih | Tür | Gönderi |', '|---|---|---|']
    for z, _, i in takvim(sira, durum, cfg, simdi):
        s.append(f'| {z:%d.%m.%Y %H:%M} | {ad[i["tur"]]} | {i["baslik"]} |')
    s += ['', '## Paylaşılanlar', '', '| Tarih | Tür | Gönderi |', '|---|---|---|']
    adlar = {i['id']: i for i in sira}
    for k, p in sorted(durum['paylasilan'].items(), key=lambda kv: kv[1]['zaman'], reverse=True):
        i = adlar.get(k, {'baslik': k, 'tur': 'gorsel'})
        b = f'[{i["baslik"]}]({p["link"]})' if p.get('link') else i['baslik']
        s.append(f'| {datetime.fromisoformat(p["zaman"]):%d.%m.%Y %H:%M} | {ad[i["tur"]]} | {b} |')
    if durum['atlanan']:
        s += ['', '## Atlananlar', ''] + [f'- {adlar.get(k, {}).get("baslik", k)}: {v}' for k, v in durum['atlanan'].items()]
    yol, metin = KOK / 'TAKVIM.md', '\n'.join(s) + '\n'
    # Yalnız saati değişen dosya için depoya boş yere kayıt atılmasın
    sade = lambda t: re.sub(r'Son güncelleme: .*', '', t)
    if not yol.exists() or sade(yol.read_text(encoding='utf-8')) != sade(metin):
        yol.write_text(metin, encoding='utf-8')


def yeni_videolar(sira, durum, cfg):
    """Drive'a konan yeni numaralı videoları sıranın sonuna ekler. Kapağı ya da metni eksik olanı bildirir."""
    klasor = os.environ.get('DRIVE_KLASOR', '').strip()
    if not klasor or not cfg.get('drive_yeni_videolar', True):
        return None, []
    r = drive.rehber(klasor)
    bilinen = {i['id'] for i in sira} | {f'v{n}' for n in cfg.get('drive_atla', [])}
    eklenen, eksik = [], []
    for no in sorted(r):
        k = r[no]
        if 'video' not in k or f'v{no}' in bilinen:
            continue
        yok = [ad for ad in ('kapak', 'metin') if ad not in k]
        if yok:
            eksik.append(f'{no} {k["ad"]}: {" ve ".join(yok)} yok')
            continue
        sira.append({'id': f'v{no}', 'tur': 'reels', 'baslik': k['ad'], 'no': no, 'video': k['video'][0], 'kapak': k['kapak'][0],
                     'yapay_zeka': bool(cfg.get('reels_yapay_zeka_etiketi', False)), 'aciklama': drive.metin(k['metin'][1])})
        eklenen.append(f'{no} {k["ad"]}')
    if eklenen:
        yaz('sira.json', sira)
        print('Drive\'dan sıraya eklendi: ' + ', '.join(eklenen))
    durum['drive_eksik'] = eksik
    for e in eksik:
        bildir('Drive\'da eksik dosya', e, 'warning')
    return r, eklenen


# ---------------------------------------------------------------- hazırlık
def basa_al(yol):
    """mp4'te moov kutusu sonda ise başa alır (Instagram başta istiyor)."""
    sira_ = []
    with open(yol, 'rb') as f:
        while (b := f.read(8)) and len(b) == 8:
            n, ad = int.from_bytes(b[:4], 'big'), b[4:]
            sira_.append(ad)
            if ad == b'moov' or ad == b'mdat' and b'moov' in sira_:
                break
            if n == 1:
                n = int.from_bytes(f.read(8), 'big') - 8
            if n < 8:
                break
            f.seek(n - 8, 1)
    if b'mdat' not in sira_ or b'moov' in sira_ and sira_.index(b'moov') < sira_.index(b'mdat'):
        return False
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        exe = shutil.which('ffmpeg')
    if not exe:
        subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'imageio-ffmpeg'], check=True)
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
    gecici = str(yol) + '.tmp.mp4'
    subprocess.run([exe, '-v', 'error', '-y', '-i', str(yol), '-c', 'copy', '-movflags', '+faststart', gecici], check=True)
    os.replace(gecici, yol)
    return True


def dosyalari_koy(is_, rehber_):
    """İşin dosyalarını _site/<id>/ altına koyar, göreli adreslerini döndürür."""
    hedef = SITE / is_['id']
    hedef.mkdir(parents=True, exist_ok=True)
    if is_['tur'] != 'reels':
        liste = is_['medya'] if isinstance(is_['medya'], list) else [is_['medya']]
        yollar = []
        for m in liste:
            shutil.copyfile(KOK / 'media' / m, hedef / Path(m).name)
            yollar.append(f'{is_["id"]}/{Path(m).name}')
        return {'medya': yollar}
    if not rehber_:
        raise drive.DriveHatasi('DRIVE_KLASOR secret\'ı yok')
    k = rehber_.get(is_['no'])
    if not k or 'video' not in k:
        raise drive.DriveHatasi(f'{is_["no"]} numaralı video klasörde yok')
    boy = drive.indir(k['video'][1], hedef / 'video.mp4', 'mp4')
    if basa_al(hedef / 'video.mp4'):
        print('  video başlangıcı düzeltildi')
    y = {'video': f'{is_["id"]}/video.mp4'}
    if 'kapak' in k:
        drive.indir(k['kapak'][1], hedef / 'kapak.jpg', 'jpg')
        y['kapak'] = f'{is_["id"]}/kapak.jpg'
    print(f'  {is_["baslik"]}: video {boy / 1e6:.0f} MB hazır')
    return y


def hazirla(yalniz=None):
    cfg, durum, sira = oku('config.json'), durum_oku(), oku('sira.json', [])
    simdi = saat.simdi()
    PLAN.unlink(missing_ok=True)
    shutil.rmtree(SITE, ignore_errors=True)
    if not (os.environ.get('IG_TOKEN') or os.environ.get('IG_TOKEN_CANLI')):
        print('IG_TOKEN henüz eklenmemiş; bot beklemede.')
        cikti('var', '0')
        return
    for i in sira:
        if i['id'] not in durum['paylasilan'] and i['id'] not in durum['atlanan'] and suresi_gecti(i, simdi):
            durum['atlanan'][i['id']] = f'son tarihi geçti ({i["son"]})'
    rehber_ = None
    try:
        rehber_, _ = yeni_videolar(sira, durum, cfg)
    except drive.DriveHatasi as e:
        bildir('Drive okunamadı', str(e), 'warning')
    ufuk = simdi + timedelta(minutes=float(cfg.get('bekleme_dk', 320)))
    hepsi = takvim(sira, durum, cfg, simdi)
    if yalniz:                                             # kontrol ve doğrulama: ilk birkaç iş
        secilen = yalniz(hepsi)
    elif os.environ.get('SIMDI_PAYLAS') == '1':
        secilen = [(min(z, simdi), s, i) for z, s, i in hepsi if i.get('zaman')]
    else:
        secilen = [x for x in hepsi if x[0] <= ufuk]
    plan = []
    for z, slot, i in secilen:
        sorun = denetle(i)
        if sorun:
            bildir('Gönderi hatalı', f'{i["baslik"]}: {sorun}', 'warning')
            durum['atlanan'][i['id']] = sorun
            continue
        try:
            yollar = dosyalari_koy(i, rehber_)
        except (drive.DriveHatasi, OSError, subprocess.CalledProcessError) as e:
            bildir('Dosya hazırlanamadı', f'{i["baslik"]}: {e}', 'error')
            durum['son_hata'] = {'zaman': simdi.isoformat(timespec='seconds'), 'gonderi': i['id'], 'hata': str(e)[:400]}
            shutil.rmtree(SITE / i['id'], ignore_errors=True)
            continue
        plan.append({'zaman': z.isoformat(), 'slot': slot, 'is': i, 'yol': yollar})
    yaz('durum.json', durum)
    takvim_yaz(sira, durum, cfg)
    yaz('_plan.json', plan)
    cikti('var', '1' if plan else '0')
    if plan:
        (SITE / 'index.html').write_text('<!doctype html><meta charset="utf-8"><title>Lehimize AI</title>', encoding='utf-8')
        for p in plan:
            print(f'Hazır: {datetime.fromisoformat(p["zaman"]):%d.%m %H:%M} · {p["is"]["tur"]} · {p["is"]["baslik"]}')
    else:
        s = hepsi[0] if hepsi else None
        print('Şu an iş yok.' + (f' Sıradaki: {s[0]:%d.%m %H:%M} · {s[2]["baslik"]}' if s else ' Sıra bitti, Drive\'a yeni video koy.'))


# ---------------------------------------------------------------- paylaşım
def adresle(p):
    taban = os.environ.get('SITE_ADRESI', '').strip().rstrip('/')
    if not taban:
        depo = os.environ.get('GITHUB_REPOSITORY', '')
        sahip, _, ad = depo.partition('/')
        taban = f'https://{sahip.lower()}.github.io/{ad}'
    y = p['yol']
    u = {k: ([f'{taban}/{urllib.parse.quote(x)}' for x in v] if isinstance(v, list) else f'{taban}/{urllib.parse.quote(v)}') for k, v in y.items()}
    return dict(p['is'], url=u)


def yayinda_mi(is_):
    adresler = [a for v in is_['url'].values() for a in (v if isinstance(v, list) else [v])]
    for a in adresler:
        for deneme in range(12):                           # Pages yayını birkaç saniye gecikebilir
            try:
                with urllib.request.urlopen(urllib.request.Request(a, method='HEAD'), timeout=30) as r:
                    if r.status == 200 and int(r.headers.get('Content-Length') or 1) > 0:
                        break
            except Exception:
                pass
            saat.uyu(10)
        else:
            raise RuntimeError(f'Dosya Pages\'te görünmüyor: {a.rsplit("/", 2)[-2]}/{a.rsplit("/", 1)[-1]}')


def kaydet(mesaj):
    """durum.json, sira.json ve TAKVIM.md'yi depoya işler (yalnız GitHub Actions'ta)."""
    if not os.environ.get('GITHUB_ACTIONS'):
        return
    def git(*a):
        return subprocess.run(['git', *a], cwd=KOK, capture_output=True, text=True)
    git('add', 'durum.json', 'sira.json', 'TAKVIM.md')
    if git('diff', '--cached', '--quiet').returncode == 0:
        return
    git('commit', '-m', mesaj)
    for _ in range(4):
        if git('push', 'origin', 'HEAD:main').returncode == 0:
            return
        git('pull', '--rebase', '-X', 'theirs', 'origin', 'main')
        time.sleep(3)
    bildir('Durum kaydedilemedi', 'durum.json depoya yazılamadı; aynı gönderi yine de iki kez gitmez (açıklama denetimi).', 'warning')


def tazele(durum, is_):
    """Uzun beklemeden sonra depoyu günceller. Gönderi silinmiş, bekletilmiş ya da paylaşılmışsa None döner."""
    if os.environ.get('GITHUB_ACTIONS'):
        kaydet('Durum')
        subprocess.run(['git', 'pull', '-q', '--rebase', '-X', 'theirs', 'origin', 'main'], cwd=KOK, capture_output=True)
        durum = durum_oku()
    yeni = next((x for x in oku('sira.json', []) if x['id'] == is_['id']), None)
    if not yeni or yeni.get('beklet') or is_['id'] in durum['paylasilan'] or is_['id'] in durum['atlanan']:
        print(f'{is_["baslik"]}: sıradan çıkarılmış, paylaşılmıyor.')
        return durum, None
    return durum, dict(is_, **{k: yeni[k] for k in ('aciklama', 'alt', 'ortaklar', 'yapay_zeka', 'hikaye') if k in yeni})


def isle(durum, p, sonuc, simdi):
    i = p['is']
    durum['paylasilan'][i['id']] = {'zaman': simdi.isoformat(timespec='seconds'), 'tur': i['tur'], **sonuc}
    if p.get('slot'):
        durum['slotlar'][p['slot']] = i['id']
    durum['hatalar'].pop(i['id'], None)
    durum.pop('son_hata', None)


def paylas():
    cfg, durum = oku('config.json'), durum_oku()
    plan = oku('_plan.json', []) or []
    api, ig, ben = baglan(cfg)
    if not api:
        print('IG_TOKEN henüz eklenmemiş.')
        return 0
    print(f'Hesap: @{ben.get("username")} ({ben.get("account_type", "?")}) · {saat.simdi():%d.%m.%Y %H:%M}', flush=True)
    hata, onceki = 0, None
    for p in plan:
        i, hedef = p['is'], datetime.fromisoformat(p['zaman'])
        if i['id'] in durum['paylasilan']:
            continue
        if onceki:                                         # peş peşe gönderiler arasında kısa ara
            hedef = max(hedef, onceki + timedelta(minutes=float(i.get('ara_dk', cfg.get('ara_dk', 10)))))
        erken = hedef - timedelta(minutes=float(cfg.get('on_hazirlik_dk', 8)) if i['tur'] == 'reels' else 2)
        bekle = (erken - saat.simdi()).total_seconds()
        if bekle > 0:
            print(f'{i["baslik"]}: {hedef:%H:%M} bekleniyor ({bekle / 60:.0f} dk)', flush=True)
            saat.uyu(bekle)
            if bekle > 180:                                # beklerken sıra değişmiş olabilir
                durum, i = tazele(durum, i)
                if not i:
                    continue
                p['is'] = i
        try:
            is_ = adresle(p)
            var = zaten_var(api, ig, i)
            if var:
                isle(durum, p, {'id': var['id'], 'link': var.get('permalink'), 'elle': True}, saat.simdi())
                print(f'Zaten paylaşılmış: {i["baslik"]} → {var.get("permalink")}')
            else:
                yayinda_mi(is_)
                cid = None
                for deneme in range(2):                    # hazırlık geçici hata verirse bir kez daha
                    try:
                        cid = hazirla_kayit(api, ig, is_, cfg)
                        break
                    except RuntimeError as e:
                        if deneme:
                            raise
                        print(f'  (Not) hazırlık yinelenecek: {e}', flush=True)
                        saat.uyu(60)
                kalan = (hedef - saat.simdi()).total_seconds()
                if kalan > 0:
                    saat.uyu(kalan)
                mid = yayinla(api, ig, cid)
                sonuc = {'id': mid}
                try:
                    sonuc['link'] = api.cagir('GET', mid, {'fields': 'permalink'}).get('permalink')
                except RuntimeError:
                    pass
                isle(durum, p, sonuc, saat.simdi())
                print(f'Paylaşıldı: {i["baslik"]} → {sonuc.get("link") or mid}', flush=True)
                yaz('durum.json', durum)
                if i['tur'] == 'reels' and cfg.get('reels_hikayede') and i.get('hikaye', True):
                    try:
                        c2 = api.cagir('POST', f'{ig}/media', {'media_type': 'STORIES', 'video_url': is_['url']['video']})['id']
                        hazir_bekle(api, c2, int(cfg.get('video_bekleme_sn', 900)))
                        durum['paylasilan'][i['id']]['hikaye'] = yayinla(api, ig, c2)
                    except RuntimeError as e:
                        bildir('Reel hikâyeye konamadı', f'{i["baslik"]}: {e}', 'warning')
            onceki = saat.simdi()
        except RuntimeError as e:
            hata += 1
            n = durum['hatalar'][i['id']] = durum['hatalar'].get(i['id'], 0) + 1
            durum['son_hata'] = {'zaman': saat.simdi().isoformat(timespec='seconds'), 'gonderi': i['id'], 'hata': str(e)[:400]}
            if n >= DENEME_EN_FAZLA:
                durum['atlanan'][i['id']] = f'{n} kez hata verdi: {str(e)[:200]}'
            bildir('Paylaşılamadı', f'{i["baslik"]} ({n}. deneme): {e}')
        yaz('durum.json', durum)
        takvim_yaz(oku('sira.json', []), durum, cfg)
        kaydet(f'Paylaşım: {i["baslik"]}')
    return 1 if hata else 0


# ---------------------------------------------------------------- kontrol ve doğrulama
def rapor_yaz(satirlar):
    metin = '\n'.join(['# Son kontrol', '', f'{saat.simdi():%d.%m.%Y %H:%M}', ''] + satirlar) + '\n'
    (KOK / 'KONTROL.md').write_text(metin, encoding='utf-8')
    print(metin)


def kontrol():
    """Hiçbir şey paylaşmadan her parçayı dener, sonucu KONTROL.md'ye yazar."""
    cfg, durum, sira = oku('config.json'), durum_oku(), oku('sira.json', [])
    s, sorun = [], 0
    try:
        api, ig, ben = baglan(cfg)
        if not api:
            s.append('- ⛔ IG_TOKEN eklenmemiş.')
            sorun += 1
        else:
            s.append(f'- ✅ Instagram: @{ben["username"]}, hesap türü {ben.get("account_type", "?")}')
            try:
                k = api.cagir('GET', f'{ig}/content_publishing_limit', {'fields': 'quota_usage,config'}).get('data', [{}])[0]
                s.append(f'- ✅ Paylaşım izni var. Son 24 saatte API ile {k.get("quota_usage", 0)} gönderi.')
            except RuntimeError as e:
                s.append(f'- ⛔ Paylaşım izni okunamadı: {e}')
                sorun += 1
    except RuntimeError as e:
        s.append(f'- ⛔ Instagram: {e}')
        sorun += 1
    try:
        r, eklenen = yeni_videolar(sira, durum, cfg)
        if r is None:
            s.append('- ⛔ DRIVE_KLASOR eklenmemiş.')
            sorun += 1
        else:
            eksik = [i['no'] for i in sira if i['tur'] == 'reels' and i['id'] not in durum['paylasilan'] and 'video' not in r.get(i['no'], {})]
            s.append(f'- {"⛔" if eksik else "✅"} Drive: {sum("video" in v for v in r.values())} video görünüyor.'
                     + (f' Sırada olup bulunamayan: {", ".join(eksik)}' if eksik else '')
                     + (f' Yeni eklenen: {", ".join(eklenen)}' if eklenen else ''))
            sorun += bool(eksik)
    except drive.DriveHatasi as e:
        s.append(f'- ⛔ Drive: {e}')
        sorun += 1
    for i in sira:
        if (n := denetle(i)):
            s.append(f'- ⛔ {i["baslik"]}: {n}')
            sorun += 1
    s += ['', 'Sıradaki işler:', ''] + [f'- {z:%d.%m %H:%M} · {i["baslik"]}' for z, _, i in takvim(sira, durum, cfg, saat.simdi())[:6]]
    yaz('durum.json', durum)
    takvim_yaz(sira, durum, cfg)
    rapor_yaz(s)
    # Anahtarlar daha eklenmemişken kırmızı çarpı ve hata e-postası çıkmasın
    return 1 if sorun and os.environ.get('IG_TOKEN') and os.environ.get('DRIVE_KLASOR') else 0


def dogrula():
    """_plan.json'daki işler için hazırlık kaydı açar, yayınlamaz."""
    cfg, plan, s, sorun = oku('config.json'), oku('_plan.json', []) or [], [], 0
    api, ig, ben = baglan(cfg)
    if not api:
        rapor_yaz(['- ⛔ IG_TOKEN eklenmemiş.'])
        return 1
    s.append(f'- ✅ Instagram: @{ben["username"]}, hesap türü {ben.get("account_type", "?")}')
    for p in plan:
        try:
            is_ = adresle(p)
            yayinda_mi(is_)
            hazirla_kayit(api, ig, is_, cfg)
            s.append(f'- ✅ {is_["baslik"]}: Instagram dosyaları kabul etti (yayınlanmadı)')
        except RuntimeError as e:
            s.append(f'- ⛔ {p["is"]["baslik"]}: {e}')
            sorun += 1
    rapor_yaz(s)
    return 1 if sorun else 0


def ornekler(hepsi):
    """Doğrulama için her türden ilk iş."""
    gorulen, sec = set(), []
    for x in hepsi:
        if x[2]['tur'] not in gorulen:
            gorulen.add(x[2]['tur'])
            sec.append(x)
    return sec


if __name__ == '__main__':
    komut = sys.argv[1] if len(sys.argv) > 1 else ''
    if komut == 'hazirla':
        hazirla(ornekler if os.environ.get('MOD') == 'dogrula' else None)
    elif komut in ('paylas', 'kontrol', 'dogrula'):
        sys.exit({'paylas': paylas, 'kontrol': kontrol, 'dogrula': dogrula}[komut]())
    else:
        sys.exit(__doc__)
