#!/usr/bin/env python3
"""Bir sonraki paylaşım için botu zamanında uyandırır.

GitHub'ın zamanlayıcısı günde yalnız 3-5 kez ve saatlerce gecikmeyle çalışıyor. Bu yüzden bot kendi çalar saatini kurar:
"Uyandırma" iş akışı, bekleme süresi tanımlı ortamlardan (bekle-360, bekle-60) geçerek saate yaklaşır, sonra paylaşımı
başlatır. Bu bekleme GitHub'ın kendi özelliğidir; sırada makine çalışmaz.

  python3 uyandir.py                       sıradaki işe göre bir sonraki adımı kurar
  python3 uyandir.py <ortam> <başlangıç>   beklemenin gerçekten yapıldığını denetler, sonra bir sonraki adımı kurar
"""
import os
import subprocess
import sys
import time
from datetime import timedelta

import bot

ORTAMLAR = (360, 60)          # dakika; depoda aynı adla (bekle-360) ve aynı süreyle tanımlı olmalı
ONCE = 60                     # paylaşım işi en geç bu kadar dakika önce başlasın


def adim(sira, durum, cfg, simdi, bekledi=False):
    """('paylas', None), ('bekle', dakika) ya da (None, None). bekledi: bu çağrı bir beklemenin sonunda mı?"""
    plan = bot.takvim(sira, durum, cfg, simdi)
    if not plan:
        return None, None
    kalan = (plan[0][0] - simdi).total_seconds() / 60 - ONCE
    if kalan < -ONCE - 5 and not bekledi:
        return 'bekle', ORTAMLAR[-1]      # paylaşım bitti ama iş hâlâ duruyor: hata olmuş, hemen değil bir saat sonra dene
    for dk in ORTAMLAR:
        if kalan >= dk:
            return 'bekle', dk
    return 'paylas', None


def baslat(akis, **girdi):
    k = ['gh', 'workflow', 'run', akis, '--ref', 'main']
    for a, d in girdi.items():
        k += ['-f', f'{a}={d}']
    r = subprocess.run(k, capture_output=True, text=True)
    if r.returncode:
        bot.bildir('Uyandırma kurulamadı', r.stderr.strip()[:300], 'warning')
    return r.returncode


def main():
    if not os.environ.get('IG_TOKEN'):
        print('IG_TOKEN henüz eklenmemiş; uyandırma kurulmadı.')
        return 0
    bekledi = len(sys.argv) == 3
    if bekledi:
        beklenen, gecen = int(sys.argv[1].rsplit('-', 1)[-1]), (time.time() - float(sys.argv[2])) / 60
        if gecen < beklenen * 0.9:
            # Ortamın bekleme süresi silinmişse adımlar peş peşe çalışıp dururdu
            bot.bildir('Bekleme süresi tanımlı değil', f'{sys.argv[1]} ortamında {beklenen} dk "Wait timer" olmalı '
                       f'(Settings › Environments). Şu an {gecen:.0f} dk beklendi.')
            return 1
    ne, dk = adim(bot.oku('sira.json', []), bot.durum_oku(), bot.oku('config.json'), bot.saat.simdi(), bekledi)
    if ne == 'paylas':
        print('Saat yaklaştı, paylaşım başlatılıyor.')
        return baslat('paylas.yml', kip='paylas')
    if ne == 'bekle':
        print(f'{dk} dakika sonra yeniden bakılacak.')
        return baslat('uyandirma.yml', ortam=f'bekle-{dk}', basladi=int(time.time()))
    print('Sırada iş yok.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
