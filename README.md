# DosDogru
DosDoğru Yol Blog sitesinin repo'su — <https://musainanc.github.io/DosDogru/>

Saf HTML + CSS üreten, JavaScript içermeyen, elle yazılmış bir Python statik site üreteci.

## Yerelde çalıştırma

```sh
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python build.py            # dist/ klasörünü üretir
.venv/bin/python build.py --serve    # derler ve http://localhost:8000/DosDogru/ adresinde sunar
.venv/bin/python build.py --drafts   # taslak yazıları da dahil eder
```

## Yeni yazı

`content/posts/` içinde istediğiniz adla bir `.md` dosyası oluşturun (ör. `Yeni yazım.md`).
Dosya adının siteye hiçbir etkisi yoktur; tarih, başlık ve adres dosyanın başındaki bilgilerden gelir:

```yaml
---
title: "Yazının başlığı"
date: 21-12-2026
updated: 28-12-2026        # isteğe bağlı
category: Antik İnançlar
tags: [zerdüştlük, iran]
summary: "Listelerde ve paylaşım önizlemelerinde görünen kısa özet."
pinned: false              # isteğe bağlı: ana sayfada en üste sabitler
slug: ozel-adres           # isteğe bağlı: varsayılan, başlıktan üretilir
draft: false               # isteğe bağlı: true ise yayımlanmaz
---
```

`slug` yazmazsanız adres başlıktan üretilir; yayımlanmış bir yazının başlığını değiştirirken
eski bağlantıların bozulmaması için eski adresi `slug` alanına yazın.

Gövdede `##` başlıkları (İçindekiler'e girer), `>` alıntı blokları, `[^1]` dipnotları,
tablolar ve ```` ```python ```` kod blokları kullanılabilir.

## Yayınlama

`main` dalına yapılan her push, `.github/workflows/deploy.yml` ile siteyi derleyip GitHub Pages'e yayınlar.
Depo ayarlarında **Settings → Pages → Source: GitHub Actions** seçili olmalıdır.

Sitenin adresi `build.py` içindeki `SITE["url"]` ayarından gelir. Site bir alt klasörde
(`/DosDogru/`) yayınlandığı için derleme, bütün iç bağlantılara bu klasörü otomatik ekler;
şablonlarda ve yazılarda bağlantıları yine `/yazi/...`, `/arsiv/` gibi kök-göreli yazın.
İleride kendi alan adınıza geçerseniz `SITE["url"]` değerini (ör. `https://ornek.com`) değiştirmeniz,
`static/CNAME` dosyasına alan adını yazmanız ve alan adını Pages ayarlarından tanımlamanız yeterlidir.
