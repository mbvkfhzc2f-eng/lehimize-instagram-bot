#!/usr/bin/env python3
"""Instagram anahtarını (token) canlı tutar. LINGOOF botundaki yöntemin aynısı.

Meta her yenilemede 60 gün geçerli yeni bir anahtar verir. Yeni anahtar, IG_TOKEN secret'ından türetilen parolayla
AES-256 ile şifrelenip GitHub Actions önbelleğine (.igtok/tok.enc) yazılır; depoya ve günlüğe hiç girmez.

  python3 token_store.py yukle     önbellekteki güncel anahtarı sonraki adımlara IG_TOKEN_CANLI olarak verir
  python3 token_store.py yenile    anahtarı yeniler, yenisini şifreleyip önbelleğe yazar
"""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEPO = Path('.igtok/tok.enc')
API = os.environ.get('IG_API_TABAN', 'https://graph.instagram.com').rstrip('/')


def gizli():
    return os.environ.get('IG_TOKEN', '').strip()


def maskele(deger):
    print(f'::add-mask::{deger}', flush=True)


def openssl(args, veri, parola):
    r = subprocess.run(['openssl', 'enc', '-aes-256-cbc', '-pbkdf2', '-iter', '200000', '-md', 'sha256'] + args + ['-pass', 'env:IGK'],
                       input=veri, capture_output=True, env=dict(os.environ, IGK=parola))
    return r.returncode == 0, r.stdout


def al(yol, params):
    try:
        with urllib.request.urlopen(f'{API}/{yol}?{urllib.parse.urlencode(params)}', timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            mesaj = json.loads(e.read()).get('error', {}).get('message', '')
        except Exception:
            mesaj = ''
        return {'_hata': f'HTTP {e.code} {mesaj}'[:200]}
    except Exception as e:
        return {'_hata': type(e).__name__}


def gecerli(tok):
    d = al('me', {'fields': 'user_id,username', 'access_token': tok})
    return '_hata' not in d and bool(d.get('user_id') or d.get('id'))


def sakli():
    if not DEPO.exists() or not gizli():
        return None
    ok, ham = openssl(['-d', '-in', str(DEPO)], None, gizli())
    tok = ham.decode('utf-8', 'ignore').strip() if ok else ''
    return tok if len(tok) >= 50 and tok.isalnum() else None


def yukle():
    if not gizli():
        print('IG_TOKEN henüz eklenmemiş; bot beklemede.')
        return 0
    tok = sakli()
    if tok:
        maskele(tok)
        if gecerli(tok):
            with open(os.environ['GITHUB_ENV'], 'a') as f:
                f.write(f'IG_TOKEN_CANLI={tok}\n')
            print('Güncel anahtar önbellekten alındı.')
            return 0
    print('IG_TOKEN secret kullanılacak.')
    return 0


def yenile():
    ana = gizli()
    if not ana:
        print('IG_TOKEN henüz eklenmemiş.')
        return 0
    simdiki = sakli() or ana
    maskele(simdiki)
    d = al('refresh_access_token', {'grant_type': 'ig_refresh_token', 'access_token': simdiki})
    yeni = (d.get('access_token') or '').strip()
    if not yeni:
        if gecerli(simdiki):
            # Anahtar 24 saatten gençken Meta yenilemez; üç gün sonra yine denenir.
            print(f'Şimdilik yenilenmedi ama geçerli. {d.get("_hata", "")}')
            return 0
        print('::error::Instagram anahtarı geçersiz ya da süresi dolmuş. README\'deki adımla yenisini üretip IG_TOKEN\'ı güncelle.')
        return 1
    maskele(yeni)
    if yeni != simdiki:
        if not gecerli(yeni):
            print('::error::Yeni anahtar doğrulanamadı; eskisi kullanılmaya devam ediyor.')
            return 1
        DEPO.parent.mkdir(exist_ok=True)
        ok, _ = openssl(['-salt', '-out', str(DEPO)], yeni.encode(), ana)
        if not ok:
            print('::error::Yeni anahtar şifrelenemedi.')
            return 1
        if os.environ.get('GITHUB_OUTPUT'):
            with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
                f.write('kaydet=true\n')
    print(f'Anahtar yenilendi: {int(d.get("expires_in", 0)) // 86400} gün geçerli.')
    return 0


if __name__ == '__main__':
    fn = {'yukle': yukle, 'yenile': yenile}.get(sys.argv[1] if len(sys.argv) > 1 else '')
    sys.exit(fn() if fn else __doc__)
