# DosDogru
DosDoğru Yol Blog sitesinin repo'su — <https://dosdogruyol.com>

Saf HTML + CSS üreten, JavaScript içermeyen, elle yazılmış bir Python statik site üreteci.

## Yerelde çalıştırma

```sh
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python build.py            # dist/ klasörünü üretir
.venv/bin/python build.py --serve    # derler ve http://localhost:8000 adresinde sunar
.venv/bin/python build.py --drafts   # taslak yazıları da dahil eder
```

## Yeni yazı

`content/posts/YYYY-AA-GG-yazi-adi.md` dosyası oluşturun:

```yaml
---
title: "Yazının başlığı"
date: 2026-12-21
updated: 2026-12-28        # isteğe bağlı
category: Antik İnançlar
tags: [zerdüştlük, iran]
summary: "Listelerde ve paylaşım önizlemelerinde görünen kısa özet."
pinned: false              # isteğe bağlı: ana sayfada en üste sabitler
slug: ozel-adres           # isteğe bağlı: varsayılan, dosya adından gelir
draft: false               # isteğe bağlı: true ise yayımlanmaz
---
```

Gövdede `##` başlıkları (İçindekiler'e girer), `>` alıntı blokları, `[^1]` dipnotları,
tablolar ve ```` ```python ```` kod blokları kullanılabilir.

## Yayınlama

`main` dalına yapılan her push, `.github/workflows/deploy.yml` ile siteyi derleyip GitHub Pages'e yayınlar.
Depo ayarlarında **Settings → Pages → Source: GitHub Actions** seçili olmalı ve özel alan adı
(`dosdogruyol.com`) aynı sayfadan tanımlanmalıdır.
