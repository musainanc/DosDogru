#!/usr/bin/env python3
"""DosDoğru Yol — elle yazılmış statik site üreteci.

content/ altındaki Markdown dosyalarını templates/ altındaki Jinja2
şablonlarıyla birleştirir ve dist/ klasörüne saf HTML + CSS üretir.
Üretilen sitede JavaScript yoktur.

Kullanım:
    python build.py                 # dist/ klasörünü sıfırdan üretir
    python build.py --drafts        # taslak (draft: true) yazıları da dahil eder
    python build.py --serve [PORT]  # derler ve http://localhost:PORT adresinde sunar
"""

from __future__ import annotations

import argparse
import hashlib
import html
import re
import shutil
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import quote, urlsplit
from xml.sax.saxutils import escape as xml_escape

import markdown
import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

# ---------------------------------------------------------------------------
# Ayarlar
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent
POSTS_DIR = ROOT / "content" / "posts"
PAGES_DIR = ROOT / "content" / "pages"
TEMPLATES_DIR = ROOT / "templates"
STATIC_DIR = ROOT / "static"
DIST = ROOT / "dist"

SITE = {
    "title": "DosDoğru Yol",
    "tagline": "Dinler tarihi üzerine notlar, incelemeler ve okumalar",
    "description": (
        "Dinler tarihi, kutsal metinler ve inanç gelenekleri üzerine "
        "kaynaklı, sade ve reklamsız yazılar."
    ),
    # Sitenin yayınlandığı tam adres (sonda / olmadan). Alt klasörde yayınlanan
    # siteler için klasör de yazılır; bağlantılar buna göre otomatik ayarlanır.
    # Kendi alan adınıza geçerseniz yalnızca burayı değiştirmeniz yeterli,
    # ör. "https://ornek.com".
    "url": "https://musainanc.github.io/DosDogru",
    "lang": "tr",
    "locale": "tr_TR",
    "posts_per_page": 10,
    "rss_limit": 20,
    "related_limit": 4,
    "words_per_minute": 200,
}

# (Bağlantı metni, adres, bölüm anahtarı) — bölüm anahtarı etkin menü öğesini belirler.
NAV = [
    ("Yazılar", "/", "anasayfa"),
    ("Arşiv", "/arsiv/", "arsiv"),
    ("Kategoriler", "/kategoriler/", "kategori"),
    ("Etiketler", "/etiketler/", "etiket"),
    ("Hakkımda", "/hakkimda/", "hakkimda"),
    ("İletişim", "/iletisim/", "iletisim"),
]

# Türkiye 2016'dan beri kalıcı olarak UTC+3 kullanıyor.
TZ = timezone(timedelta(hours=3))

# Site adresindeki klasör kısmı: "https://kullanici.github.io/Depo" -> "/Depo",
# kök alan adında "". Şablonlar ve içerik bağlantıları kök-göreli ("/yazi/...")
# yazılır; derleme sırasında bu önek eklenir.
BASE_PATH = urlsplit(SITE["url"]).path.rstrip("/")

# Sabit sayfaların kullanamayacağı, üreteç tarafından ayrılmış adresler.
RESERVED_SLUGS = {"yazi", "kategori", "kategoriler", "etiket", "etiketler", "arsiv", "page"}

AYLAR = [
    "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
    "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık",
]


class BuildError(Exception):
    """Kullanıcıya gösterilecek, anlaşılır derleme hatası."""


# ---------------------------------------------------------------------------
# Yardımcılar: slug, tarih, sıralama
# ---------------------------------------------------------------------------

_TR_ASCII = str.maketrans({
    "ç": "c", "Ç": "c", "ğ": "g", "Ğ": "g", "ı": "i", "I": "i", "İ": "i",
    "ö": "o", "Ö": "o", "ş": "s", "Ş": "s", "ü": "u", "Ü": "u",
    "â": "a", "Â": "a", "î": "i", "Î": "i", "û": "u", "Û": "u",
})


def slugify(text: str, separator: str = "-") -> str:
    """'Karşılaştırmalı Din' -> 'karsilastirmali-din'."""
    text = str(text).translate(_TR_ASCII).lower()
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", separator, text).strip(separator)
    return text or "bolum"


_TR_ALFABE = "abcçdefgğhıijklmnoöprsştuüvyz"


def tr_sort_key(text: str) -> list[int]:
    """Türk alfabesine göre sıralama anahtarı (ç, ğ, ı, ö, ş, ü doğru yerde)."""
    text = text.replace("I", "ı").replace("İ", "i").lower()
    return [_TR_ALFABE.index(c) if c in _TR_ALFABE else 100 + ord(c) for c in text]


def tarih_uzun(d: date) -> str:
    """date(2026, 12, 21) -> '21 Aralık 2026'."""
    return f"{d.day} {AYLAR[d.month - 1]} {d.year}"


def parse_date(value, source: Path, field_name: str) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        raise BuildError(
            f"{rel(source)}: '{field_name}' alanı geçerli bir tarih değil "
            f"(beklenen biçim: YYYY-AA-GG, bulunan: {value!r})"
        ) from None


def rel(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def to_datetime(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=TZ)


# ---------------------------------------------------------------------------
# Veri yapıları
# ---------------------------------------------------------------------------

@dataclass
class Term:
    """Bir kategori ya da etiket."""
    name: str
    slug: str
    url: str
    posts: list["Post"] = field(default_factory=list)


@dataclass
class Post:
    source: Path
    title: str
    date: date
    updated: date | None
    category: Term
    tags: list[Term]
    summary: str
    pinned: bool
    draft: bool
    slug: str
    url: str
    content: str
    toc: str
    word_count: int
    reading_time: int
    prev: "Post | None" = None   # daha eski yazı
    next: "Post | None" = None   # daha yeni yazı
    related: list["Post"] = field(default_factory=list)

    @property
    def lastmod(self) -> date:
        return self.updated or self.date


@dataclass
class Page:
    source: Path
    title: str
    summary: str
    slug: str
    url: str
    content: str
    toc: str


# ---------------------------------------------------------------------------
# Markdown okuma ve dönüştürme
# ---------------------------------------------------------------------------

_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)(.*)\Z", re.S)


def read_source(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8").lstrip("\ufeff").replace("\r\n", "\n")
    match = _FRONTMATTER_RE.match(text)
    if not match:
        raise BuildError(f"{rel(path)}: dosya '---' ile başlayan bir YAML ön bilgisi içermiyor")
    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except (yaml.YAMLError, ValueError) as exc:
        # ValueError: YAML'ın kendisi geçersiz tarihleri (ör. 2026-13-45) çözerken fırlatır.
        raise BuildError(f"{rel(path)}: YAML ön bilgisi okunamadı:\n{exc}") from None
    if not isinstance(meta, dict):
        raise BuildError(f"{rel(path)}: YAML ön bilgisi 'anahtar: değer' biçiminde olmalı")
    return meta, match.group(2)


def _toc_slugify(value: str, separator: str) -> str:
    return slugify(value, separator)


def new_markdown() -> markdown.Markdown:
    return markdown.Markdown(
        extensions=["toc", "footnotes", "fenced_code", "codehilite", "tables", "sane_lists"],
        extension_configs={
            "toc": {
                "slugify": _toc_slugify,
                "toc_depth": "2-4",
                "permalink": "§",
                "permalink_class": "baglanti-isareti",
                "permalink_title": "Bu bölümün bağlantısı",
            },
            "footnotes": {
                "SEPARATOR": "-",
                "BACKLINK_TEXT": "↑",
                "BACKLINK_TITLE": "Metindeki {} numaralı dipnota dön",
            },
            "codehilite": {
                "css_class": "kod",
                "guess_lang": False,
            },
        },
        output_format="html",
    )


def _toc_to_html(tokens: list[dict]) -> str:
    """Markdown'un başlık ağacını iç içe <ol> listesine çevirir."""
    items = []
    for tok in tokens:
        children = _toc_to_html(tok["children"]) if tok["children"] else ""
        # tok["name"] toc eklentisi tarafından zaten HTML-kaçışlı verilir.
        items.append(f'<li><a href="#{tok["id"]}">{tok["name"]}</a>{children}</li>')
    return "<ol>" + "".join(items) + "</ol>"


def _count_headings(tokens: list[dict]) -> int:
    return sum(1 + _count_headings(t["children"]) for t in tokens)


_TAG_RE = re.compile(r"<[^>]+>")
_WORD_RE = re.compile(r"\w+", re.UNICODE)


def render_markdown(body: str) -> tuple[str, str, int]:
    """Markdown -> (html, içindekiler_html, kelime_sayısı)."""
    md = new_markdown()
    content = md.convert(body)
    # Geniş tablolar mobilde taşmasın diye kaydırılabilir bir kaba al.
    content = content.replace("<table>", '<div class="tablo"><table>').replace("</table>", "</table></div>")
    tokens = getattr(md, "toc_tokens", [])
    toc = _toc_to_html(tokens) if _count_headings(tokens) >= 2 else ""
    plain = html.unescape(_TAG_RE.sub(" ", content))
    words = len(_WORD_RE.findall(plain))
    return content, toc, words


def first_paragraph_text(content: str, limit: int = 180) -> str:
    match = re.search(r"<p>(.*?)</p>", content, re.S)
    if not match:
        return ""
    text = " ".join(html.unescape(_TAG_RE.sub("", match.group(1))).split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + "…"


# ---------------------------------------------------------------------------
# İçerik yükleme
# ---------------------------------------------------------------------------

_DATED_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-(.+)$")


def _as_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [str(value).strip()]


def load_posts(include_drafts: bool) -> list[Post]:
    categories: dict[str, Term] = {}
    tags: dict[str, Term] = {}
    posts: list[Post] = []
    seen_slugs: dict[str, Path] = {}

    for path in sorted(POSTS_DIR.glob("*.md")):
        meta, body = read_source(path)
        draft = bool(meta.get("draft", False))
        if draft and not include_drafts:
            continue

        name_match = _DATED_NAME_RE.match(path.stem)
        title = str(meta.get("title") or "").strip()
        if not title:
            raise BuildError(f"{rel(path)}: 'title' alanı zorunludur")

        post_date = parse_date(meta.get("date"), path, "date")
        if post_date is None and name_match:
            post_date = parse_date(name_match.group(1), path, "date")
        if post_date is None:
            raise BuildError(f"{rel(path)}: 'date' alanı zorunludur (ya da dosya adı YYYY-AA-GG- ile başlamalı)")
        updated = parse_date(meta.get("updated"), path, "updated")
        if updated is not None and updated <= post_date:
            updated = None  # yayın tarihinden önceki/aynı "güncelleme" anlamsız

        category_name = str(meta.get("category") or "").strip()
        if not category_name:
            raise BuildError(f"{rel(path)}: 'category' alanı zorunludur")
        cat_slug = slugify(category_name)
        category = categories.setdefault(
            cat_slug, Term(category_name, cat_slug, f"/kategori/{cat_slug}/")
        )

        post_tags: list[Term] = []
        for tag_name in _as_list(meta.get("tags")):
            tag_slug = slugify(tag_name)
            term = tags.setdefault(tag_slug, Term(tag_name, tag_slug, f"/etiket/{tag_slug}/"))
            if term not in post_tags:
                post_tags.append(term)

        slug = str(meta.get("slug") or "").strip()
        slug = slugify(slug) if slug else slugify(name_match.group(2) if name_match else path.stem)
        if slug in seen_slugs:
            raise BuildError(
                f"{rel(path)}: '{slug}' adresi {rel(seen_slugs[slug])} ile çakışıyor; "
                f"birine farklı bir 'slug' verin"
            )
        seen_slugs[slug] = path

        content, toc, words = render_markdown(body)
        summary = str(meta.get("summary") or "").strip() or first_paragraph_text(content)

        post = Post(
            source=path,
            title=title,
            date=post_date,
            updated=updated,
            category=category,
            tags=post_tags,
            summary=summary,
            pinned=bool(meta.get("pinned", False)),
            draft=draft,
            slug=slug,
            url=f"/yazi/{slug}/",
            content=content,
            toc=toc,
            word_count=words,
            reading_time=max(1, round(words / SITE["words_per_minute"])),
        )
        posts.append(post)
        category.posts.append(post)
        for term in post_tags:
            term.posts.append(post)

    # En yeni yazı en üstte; aynı gün yazılanlarda dosya adı belirleyici.
    posts.sort(key=lambda p: (p.date, p.source.name), reverse=True)
    for term in [*categories.values(), *tags.values()]:
        term.posts.sort(key=lambda p: (p.date, p.source.name), reverse=True)

    link_neighbours(posts)
    find_related(posts)
    return posts


def link_neighbours(posts: list[Post]) -> None:
    for i, post in enumerate(posts):
        post.next = posts[i - 1] if i > 0 else None
        post.prev = posts[i + 1] if i + 1 < len(posts) else None


def find_related(posts: list[Post]) -> None:
    """Ortak etiket sayısına göre benzer yazılar (eşitlikte aynı kategori, sonra yenilik)."""
    for post in posts:
        own = {t.slug for t in post.tags}
        scored = []
        for other in posts:
            if other is post:
                continue
            shared = len(own & {t.slug for t in other.tags})
            if shared:
                same_cat = other.category is post.category
                scored.append(((shared, same_cat, other.date), other))
        scored.sort(key=lambda item: item[0], reverse=True)
        post.related = [p for _, p in scored[: SITE["related_limit"]]]


def load_pages() -> list[Page]:
    pages = []
    for path in sorted(PAGES_DIR.glob("*.md")):
        meta, body = read_source(path)
        title = str(meta.get("title") or "").strip()
        if not title:
            raise BuildError(f"{rel(path)}: 'title' alanı zorunludur")
        slug = slugify(str(meta.get("slug") or path.stem))
        if slug in RESERVED_SLUGS:
            raise BuildError(f"{rel(path)}: '{slug}' adresi site tarafından kullanılıyor, başka bir 'slug' seçin")
        content, toc, _ = render_markdown(body)
        summary = str(meta.get("summary") or "").strip() or first_paragraph_text(content)
        pages.append(Page(path, title, summary, slug, f"/{slug}/", content, toc))
    return pages


# ---------------------------------------------------------------------------
# Çıktı
# ---------------------------------------------------------------------------

def url_to_file(url: str) -> Path:
    """'/yazi/ornek/' -> dist/yazi/ornek/index.html; '/404.html' -> dist/404.html."""
    path = url.lstrip("/")
    if not path or path.endswith("/"):
        path += "index.html"
    return DIST / path


def write(url: str, text: str) -> None:
    target = url_to_file(url)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def absolute(url: str) -> str:
    return SITE["url"].rstrip("/") + url


_HTML_TAG_RE = re.compile(r"<[a-zA-Z][^<>]*>")
_ROOT_ATTR_RE = re.compile(r'(\s(?:href|src)=")/(?!/)')


def with_base_path(html_text: str) -> str:
    """Kök-göreli bağlantılara (href="/...", src="/...") site klasörünü ekler.

    Yalnızca gerçek HTML etiketlerinin içine bakılır; kod örneklerindeki
    kaçışlı metinler (&lt;a href="/..."&gt;) değiştirilmez.
    """
    if not BASE_PATH:
        return html_text
    return _HTML_TAG_RE.sub(
        lambda tag: _ROOT_ATTR_RE.sub(rf"\1{BASE_PATH}/", tag.group(0)), html_text
    )


def share_links(post: Post) -> list[tuple[str, str]]:
    u = quote(absolute(post.url), safe="")
    t = quote(post.title, safe="")
    return [
        ("X", f"https://x.com/intent/tweet?text={t}&url={u}"),
        ("Bluesky", f"https://bsky.app/intent/compose?text={t}%20{u}"),
        ("Facebook", f"https://www.facebook.com/sharer/sharer.php?u={u}"),
        ("LinkedIn", f"https://www.linkedin.com/sharing/share-offsite/?url={u}"),
        ("WhatsApp", f"https://wa.me/?text={t}%20{u}"),
        ("Telegram", f"https://t.me/share/url?url={u}&text={t}"),
        ("E-posta", f"mailto:?subject={t}&body={u}"),
    ]


def page_url(n: int) -> str:
    return "/" if n == 1 else f"/page/{n}/"


class Renderer:
    def __init__(self, posts: list[Post]):
        self.env = Environment(
            loader=FileSystemLoader(TEMPLATES_DIR),
            autoescape=select_autoescape(["html", "xml"]),
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
            keep_trailing_newline=True,
        )
        self.env.filters["tarih"] = tarih_uzun
        css = STATIC_DIR / "style.css"
        css_version = hashlib.sha1(css.read_bytes()).hexdigest()[:10] if css.exists() else "0"
        years = [p.date.year for p in posts] or [date.today().year]
        first, last = min(years), max(max(years), date.today().year)
        self.env.globals.update(
            site=SITE,
            nav=NAV,
            css_version=css_version,
            year_range=str(first) if first == last else f"{first}–{last}",
            absolute=absolute,
        )
        self.urls: list[tuple[str, date | None]] = []  # site haritası için

    def render(self, template: str, url: str, *, sitemap: bool = True,
               lastmod: date | None = None, **ctx) -> None:
        ctx.setdefault("page_title", "")
        ctx.setdefault("description", SITE["description"])
        ctx.setdefault("og_type", "website")
        ctx.setdefault("section", "")
        ctx.setdefault("article", None)
        html_text = self.env.get_template(template).render(url=url, **ctx)
        write(url, with_base_path(html_text))
        if sitemap:
            self.urls.append((url, lastmod))


def build_index(r: Renderer, posts: list[Post]) -> None:
    pinned = [p for p in posts if p.pinned]
    stream = [p for p in posts if not p.pinned]
    per_page = SITE["posts_per_page"]
    total = max(1, -(-len(stream) // per_page))
    for n in range(1, total + 1):
        chunk = stream[(n - 1) * per_page: n * per_page]
        pagination = {
            "current": n,
            "total": total,
            "prev_url": page_url(n - 1) if n > 1 else None,
            "next_url": page_url(n + 1) if n < total else None,
            "pages": [(i, page_url(i)) for i in range(1, total + 1)],
        }
        r.render(
            "index.html",
            page_url(n),
            sitemap=(n == 1),
            lastmod=posts[0].lastmod if posts and n == 1 else None,
            page_title="" if n == 1 else f"Yazılar — Sayfa {n}",
            section="anasayfa",
            pinned=pinned if n == 1 else [],
            posts=chunk,
            pagination=pagination,
        )


def build_posts(r: Renderer, posts: list[Post]) -> None:
    for post in posts:
        r.render(
            "post.html",
            post.url,
            lastmod=post.lastmod,
            page_title=post.title,
            description=post.summary,
            og_type="article",
            post=post,
            article=post,
            share=share_links(post),
        )


def build_pages(r: Renderer, pages: list[Page]) -> None:
    for page in pages:
        r.render(
            "page.html",
            page.url,
            page_title=page.title,
            description=page.summary,
            section=page.slug,
            page=page,
        )
    not_found = Page(
        source=Path("404"),
        title="Sayfa bulunamadı",
        summary="Aradığınız sayfa bu arşivde yok.",
        slug="404",
        url="/404.html",
        content=(
            "<p>Aradığınız sayfa bu arşivde bulunamadı. Adres değişmiş, "
            "yazı kaldırılmış ya da bağlantıda bir yazım hatası olabilir.</p>"
            '<p>Tüm yazılara <a href="/arsiv/">arşivden</a> ya da '
            '<a href="/kategoriler/">kategorilerden</a> ulaşabilirsiniz.</p>'
        ),
        toc="",
    )
    r.render("page.html", "/404.html", sitemap=False, page_title=not_found.title,
             description=not_found.summary, page=not_found)


def build_archive(r: Renderer, posts: list[Post]) -> None:
    years: dict[int, list[Post]] = {}
    for post in posts:
        years.setdefault(post.date.year, []).append(post)
    r.render(
        "archive.html",
        "/arsiv/",
        lastmod=posts[0].lastmod if posts else None,
        page_title="Arşiv",
        description=f"{SITE['title']} sitesindeki tüm yazıların yıllara göre dizini.",
        section="arsiv",
        years=sorted(years.items(), reverse=True),
        total=len(posts),
    )


def collect_terms(posts: list[Post], kind: str) -> list[Term]:
    terms: dict[str, Term] = {}
    for post in posts:
        for term in ([post.category] if kind == "kategori" else post.tags):
            terms[term.slug] = term
    return sorted(terms.values(), key=lambda t: tr_sort_key(t.name))


def build_taxonomies(r: Renderer, posts: list[Post]) -> None:
    labels = {
        "kategori": ("Kategoriler", "Kategori", "/kategoriler/"),
        "etiket": ("Etiketler", "Etiket", "/etiketler/"),
    }
    for kind, (plural, singular, index_url) in labels.items():
        terms = collect_terms(posts, kind)
        r.render(
            "taxonomy.html",
            index_url,
            page_title=plural,
            description=f"{SITE['title']} sitesindeki {plural.lower()} ve yazı sayıları.",
            section=kind,
            kind=kind,
            plural=plural,
            singular=singular,
            index_url=index_url,
            terms=terms,
            term=None,
        )
        for term in terms:
            r.render(
                "taxonomy.html",
                term.url,
                lastmod=term.posts[0].lastmod,
                page_title=f"{singular}: {term.name}",
                description=f"“{term.name}” {singular.lower()} altındaki yazılar.",
                section=kind,
                kind=kind,
                plural=plural,
                singular=singular,
                index_url=index_url,
                terms=[],
                term=term,
            )


_PERMALINK_RE = re.compile(r'<a class="baglanti-isareti"[^>]*>.*?</a>')
_REL_URL_RE = re.compile(r'(href|src)="/(?!/)')


def feed_html(content: str) -> str:
    """RSS okuyucular için: § bağlantılarını sil, kök-göreli adresleri mutlaklaştır."""
    content = _PERMALINK_RE.sub("", content)
    return _REL_URL_RE.sub(lambda m: f'{m.group(1)}="{SITE["url"]}/', content)


def build_rss(posts: list[Post]) -> None:
    items = []
    for post in posts[: SITE["rss_limit"]]:
        link = absolute(post.url)
        categories = "".join(
            f"\n      <category>{xml_escape(t.name)}</category>" for t in [post.category, *post.tags]
        )
        items.append(f"""    <item>
      <title>{xml_escape(post.title)}</title>
      <link>{link}</link>
      <guid isPermaLink="true">{link}</guid>
      <pubDate>{format_datetime(to_datetime(post.date))}</pubDate>{categories}
      <description>{xml_escape(post.summary)}</description>
      <content:encoded>{xml_escape(feed_html(post.content))}</content:encoded>
    </item>""")
    # Tekrarlanabilir derleme için "şimdi" yerine en son yazının tarihi kullanılır.
    last = format_datetime(to_datetime(posts[0].lastmod)) if posts else format_datetime(datetime.now(TZ))
    feed = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:content="http://purl.org/rss/1.0/modules/content/">
  <channel>
    <title>{xml_escape(SITE["title"])}</title>
    <link>{absolute("/")}</link>
    <description>{xml_escape(SITE["description"])}</description>
    <language>{SITE["lang"]}</language>
    <lastBuildDate>{last}</lastBuildDate>
    <atom:link href="{absolute("/rss.xml")}" rel="self" type="application/rss+xml"/>
{chr(10).join(items)}
  </channel>
</rss>
"""
    write("/rss.xml", feed)


def build_sitemap(urls: list[tuple[str, date | None]]) -> None:
    entries = []
    for url, lastmod in urls:
        lm = f"\n    <lastmod>{lastmod.isoformat()}</lastmod>" if lastmod else ""
        entries.append(f"  <url>\n    <loc>{xml_escape(absolute(url))}</loc>{lm}\n  </url>")
    write("/sitemap.xml", (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(entries)
        + "\n</urlset>\n"
    ))
    write("/robots.txt", f"User-agent: *\nAllow: /\n\nSitemap: {absolute('/sitemap.xml')}\n")


def check_no_script() -> None:
    """Güvenlik ağı: üretilen hiçbir HTML dosyasında <script> olmamalı."""
    offenders = [rel(p) for p in DIST.rglob("*.html") if re.search(r"<script\b", p.read_text("utf-8"), re.I)]
    if offenders:
        raise BuildError("Şu dosyalarda <script> etiketi bulundu (site JavaScript içermemeli):\n  "
                         + "\n  ".join(offenders))


def build(include_drafts: bool = False) -> None:
    started = time.perf_counter()

    if DIST.exists():
        shutil.rmtree(DIST)
    if STATIC_DIR.exists():
        shutil.copytree(STATIC_DIR, DIST)
    else:
        DIST.mkdir()

    posts = load_posts(include_drafts)
    pages = load_pages()
    r = Renderer(posts)

    build_index(r, posts)
    build_posts(r, posts)
    build_pages(r, pages)
    build_archive(r, posts)
    build_taxonomies(r, posts)
    build_rss(posts)
    build_sitemap(r.urls)
    check_no_script()

    n_cat = len(collect_terms(posts, "kategori"))
    n_tag = len(collect_terms(posts, "etiket"))
    drafts = sum(p.draft for p in posts)
    elapsed = time.perf_counter() - started
    print(
        f"Tamam: {len(posts)} yazı{f' ({drafts} taslak)' if drafts else ''}, "
        f"{len(pages)} sayfa, {n_cat} kategori, {n_tag} etiket "
        f"-> {rel(DIST)}/ ({elapsed:.2f} sn)"
    )


def serve(port: int) -> None:
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    class Handler(SimpleHTTPRequestHandler):
        """Siteyi canlıdaki gibi BASE_PATH altında sunar (ör. /DosDogru/)."""

        def do_GET(self):
            if BASE_PATH and not (self.path == BASE_PATH or self.path.startswith(BASE_PATH + "/")):
                self.send_response(302)
                self.send_header("Location", BASE_PATH + "/")
                self.end_headers()
                return
            super().do_GET()

        def translate_path(self, path):
            return super().translate_path(path[len(BASE_PATH):] or "/")

    handler = partial(Handler, directory=str(DIST))
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        print(f"Önizleme: http://localhost:{port}{BASE_PATH}/  (durdurmak için Ctrl+C)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print()


def main() -> int:
    parser = argparse.ArgumentParser(description="DosDoğru Yol statik site üreteci")
    parser.add_argument("--drafts", action="store_true", help="taslak yazıları da derle")
    parser.add_argument("--serve", nargs="?", type=int, const=8000, metavar="PORT",
                        help="derledikten sonra dist/ klasörünü yerelde sun (varsayılan 8000)")
    args = parser.parse_args()
    try:
        build(include_drafts=args.drafts)
    except BuildError as exc:
        print(f"Derleme hatası: {exc}", file=sys.stderr)
        return 1
    if args.serve:
        serve(args.serve)
    return 0


if __name__ == "__main__":
    sys.exit(main())
