#!/usr/bin/env python3
"""Drive'daki "Lehimize AI Videolar" klasörünü okur. Klasör "Bağlantıya sahip olan herkes: Görüntüleyen" olmalı.

Klasör düzeni (elle de Claude'la da aynı kalsın):
  NN Başlık.mp4                        ana klasörde, NN iki haneli sıra numarası
  Kapaklar/NN kapak.jpg                Reel kapağı (9:16 JPEG)
  Paylaşım metinleri/NN Başlık - metin Google Dokümanı, açıklamanın tamamı

Google hesabı ya da API anahtarı gerekmez; yalnızca herkese açık görüntüleme adresleri kullanılır.
Klasör kimliği DRIVE_KLASOR secret'ında durur, günlüğe ve depoya yazılmaz.
"""
import html
import os
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

DRIVE = os.environ.get('DRIVE_TABAN', 'https://drive.google.com').rstrip('/')
DOCS = os.environ.get('DOCS_TABAN', 'https://docs.google.com').rstrip('/')
INDIR = os.environ.get('INDIR_TABAN', 'https://drive.usercontent.google.com').rstrip('/')
UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36',
      'Accept-Language': 'tr,en;q=0.8'}

VIDEO = re.compile(r'^(\d{2,3})\s+(.+?)\.mp4$', re.I)
KAPAK = re.compile(r'^(\d{2,3})\s+kapak\.jpe?g$', re.I)
METIN = re.compile(r'^(\d{2,3})\s+(.+?)\s+-\s+metin$', re.I)


class DriveHatasi(RuntimeError):
    pass


def nfc(s):
    return unicodedata.normalize('NFC', s).strip()


def _ac(url, sure=60):
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=sure)
    except urllib.error.HTTPError as e:
        raise DriveHatasi(f'Drive {e.code} döndürdü') from None
    except urllib.error.URLError as e:
        raise DriveHatasi(f'Drive bağlantı hatası: {e.reason}') from None


def listele(klasor):
    """Klasördeki öğeler: [(ad, kimlik, tür)]; tür: klasor, belge ya da dosya."""
    sayfa = _ac(f'{DRIVE}/embeddedfolderview?id={urllib.parse.quote(klasor)}').read().decode('utf-8', 'replace')
    ogeler = []
    for parca in re.split(r'<div class="flip-entry"', sayfa)[1:]:
        kimlik = re.search(r'id="entry-([\w-]+)"', parca)
        adres = re.search(r'<a href="([^"]+)"', parca)
        ad = re.search(r'<div class="flip-entry-title">(.*?)</div>', parca, re.S)
        if not (kimlik and ad):
            continue
        a = adres.group(1) if adres else ''
        tur = 'klasor' if '/folders/' in a else 'belge' if '/document/' in a else 'dosya'
        ogeler.append((nfc(html.unescape(ad.group(1))), kimlik.group(1), tur))
    if not ogeler:
        raise DriveHatasi('Klasör boş görünüyor. Paylaşım "Bağlantıya sahip olan herkes: Görüntüleyen" mi?')
    return ogeler


def rehber(klasor):
    """Numaraya göre videolar, kapaklar ve metinler: {'14': {'ad': 'Lan', 'video': (ad, id), 'kapak': …, 'metin': …}}"""
    ana = listele(klasor)
    alt = {ad.casefold(): kid for ad, kid, tur in ana if tur == 'klasor'}
    ogeler = [(ad, kid) for ad, kid, tur in ana if tur != 'klasor']
    for ad in ('kapaklar', 'paylaşım metinleri'):
        if ad in alt:
            ogeler += [(a, k) for a, k, t in listele(alt[ad]) if t != 'klasor']
    sonuc = {}
    for ad, kid in ogeler:
        if (m := KAPAK.match(ad)):
            sonuc.setdefault(m[1], {})['kapak'] = (ad, kid)
        elif (m := METIN.match(ad)):
            sonuc.setdefault(m[1], {})['metin'] = (ad, kid)
        elif (m := VIDEO.match(ad)) and 'kopya' not in ad.casefold():
            kayit = sonuc.setdefault(m[1], {})
            # Aynı numaradan iki video varsa adında "yeni" geçen kazanır.
            if 'video' not in kayit or 'yeni' in ad.casefold():
                kayit['video'] = (ad, kid)
                kayit['ad'] = re.sub(r'\s+yeni$', '', m[2], flags=re.I)
    return sonuc


def _uygun(yol, tur):
    with open(yol, 'rb') as f:
        bas = f.read(16)
    return bas[4:8] == b'ftyp' if tur == 'mp4' else bas[:3] == b'\xff\xd8\xff'


def indir(kimlik, yol, tur):
    """Dosyayı indirir ve gerçekten mp4/jpg olduğunu denetler (Drive bazen dosya yerine uyarı sayfası döndürür)."""
    k = urllib.parse.quote(kimlik)
    son = None
    for url in (f'{INDIR}/download?id={k}&export=download&confirm=t', f'{DRIVE}/uc?export=download&id={k}&confirm=t'):
        try:
            with _ac(url, 300) as r, open(yol, 'wb') as f:
                while (blok := r.read(1 << 20)):
                    f.write(blok)
            if _uygun(yol, tur):
                return os.path.getsize(yol)
            son = 'dosya yerine başka bir sayfa geldi (paylaşım kapalı olabilir)'
        except DriveHatasi as e:
            son = str(e)
    raise DriveHatasi(son or 'indirilemedi')


def metin(kimlik):
    """Google Dokümanının düz metni: tek boş satırlı paragraflar, 5'ten fazla hashtag varsa ilk 5'i."""
    ham = _ac(f'{DOCS}/document/d/{urllib.parse.quote(kimlik)}/export?format=txt').read().decode('utf-8-sig', 'replace')
    return duzelt(ham)


def duzelt(ham):
    ham = nfc(ham.replace('\r\n', '\n').replace('\r', '\n').replace('\u00a0', ' ').replace('\\#', '#'))
    ham = re.sub(r'[ \t]+\n', '\n', ham)
    ham = re.sub(r'\n\s*\n+', '\n\n', ham).strip()
    sayac = 0

    def tut(m):
        nonlocal sayac
        sayac += 1
        return m[0] if sayac <= 5 else ''
    return re.sub(r'[ \t]+\n', '\n', re.sub(r'#\w*[^\W\d_]\w*', tut, ham)).strip()
