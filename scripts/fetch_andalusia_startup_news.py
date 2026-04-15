"""Recopila noticias de startups andaluzas y las publica en Slack.

Fuentes:
  - Feeds RSS de medios especializados y regionales
  - Búsqueda web vía DuckDuckGo HTML (sin API key)
  - Opcional: feeds de LinkedIn vía RSS.app (si se configuran en LINKEDIN_RSS_FEEDS)

Se ejecuta desde GitHub Actions. Publica el resumen diario en un canal Slack
mediante un Incoming Webhook (variable de entorno SLACK_WEBHOOK_URL).
"""
from __future__ import annotations

import html
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable
from urllib.parse import quote_plus, urlparse

import feedparser
import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------

ANDALUSIA_KEYWORDS = [
    "andaluc", "andalusian",
    "sevilla", "málaga", "malaga", "granada", "córdoba", "cordoba",
    "cádiz", "cadiz", "huelva", "almería", "almeria", "jaén", "jaen",
    "marbella", "jerez", "torremolinos", "estepona", "algeciras",
    "pta ", "parque tecnológico de andalucía", "cartuja", "malaga techpark",
]

STARTUP_KEYWORDS = [
    "startup", "scaleup", "emprende", "emprendedor", "ronda de financiación",
    "ronda de financiacion", "serie a", "serie b", "seed", "venture",
    "capital riesgo", "aceleradora", "incubadora", "unicornio", "spin-off",
    "spin off", "pre-seed", "preseed", "fintech", "insurtech", "proptech",
    "healthtech", "edtech", "foodtech", "agritech",
]

# Feeds RSS. Se ignoran silenciosamente los que fallen.
RSS_FEEDS: list[tuple[str, str]] = [
    ("Novobrief", "https://novobrief.com/feed/"),
    ("El Referente", "https://www.elreferente.es/feeds/actualidad.xml"),
    ("Startups.es", "https://startups.es/feed/"),
    ("Emprendedores", "https://www.emprendedores.es/rss/portada.xml"),
    ("Europa Press Andalucía", "https://www.europapress.es/rss/rss.aspx?ch=00315"),
    ("Diario de Sevilla - Economía", "https://www.diariodesevilla.es/rss/section/economia"),
    ("SUR - Málaga", "https://www.diariosur.es/rss/atom/?section=malaga"),
    ("Málaga Hoy - Economía", "https://www.malagahoy.es/rss/section/economia"),
    ("Diario de Cádiz - Economía", "https://www.diariodecadiz.es/rss/section/economia"),
    ("Ideal Granada - Economía", "https://www.ideal.es/rss/atom/?section=economia"),
]

DDG_QUERIES = [
    "startups andaluzas",
    "startup Málaga financiación",
    "startup Sevilla ronda",
    "emprendedores Andalucía",
]

SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL", "").strip()
LINKEDIN_RSS_FEEDS = [
    url.strip()
    for url in os.environ.get("LINKEDIN_RSS_FEEDS", "").split(",")
    if url.strip()
]
MAX_ITEMS = int(os.environ.get("MAX_ITEMS", "12"))
LOOKBACK_HOURS = int(os.environ.get("LOOKBACK_HOURS", "30"))
REQUEST_TIMEOUT = 15
USER_AGENT = (
    "Mozilla/5.0 (compatible; AndaluciaStartupsBot/1.0; "
    "+https://github.com/vilazares/tareas-claude)"
)


# ---------------------------------------------------------------------------
# Modelo
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NewsItem:
    title: str
    url: str
    source: str
    published: datetime | None
    summary: str

    def key(self) -> str:
        return re.sub(r"\W+", "", self.title.lower())[:80]


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------


def log(msg: str) -> None:
    print(f"[news] {msg}", flush=True)


def matches_andalusia_and_startup(text: str) -> bool:
    low = text.lower()
    has_region = any(k in low for k in ANDALUSIA_KEYWORDS)
    has_startup = any(k in low for k in STARTUP_KEYWORDS)
    return has_region and has_startup


def matches_andalusia(text: str) -> bool:
    low = text.lower()
    return any(k in low for k in ANDALUSIA_KEYWORDS)


def clean_html(raw: str) -> str:
    if not raw:
        return ""
    text = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    return html.unescape(text)


def parse_published(entry) -> datetime | None:
    for attr in ("published_parsed", "updated_parsed"):
        value = getattr(entry, attr, None) or entry.get(attr) if hasattr(entry, "get") else None
        if value:
            try:
                return datetime.fromtimestamp(time.mktime(value), tz=timezone.utc)
            except (TypeError, ValueError, OverflowError):
                continue
    return None


# ---------------------------------------------------------------------------
# Recolección
# ---------------------------------------------------------------------------


def collect_from_rss(feeds: Iterable[tuple[str, str]], strict: bool) -> list[NewsItem]:
    cutoff = datetime.now(tz=timezone.utc) - timedelta(hours=LOOKBACK_HOURS)
    items: list[NewsItem] = []
    for source, url in feeds:
        log(f"RSS <- {source}")
        try:
            parsed = feedparser.parse(url, agent=USER_AGENT)
        except Exception as exc:  # noqa: BLE001 - tolerante a cualquier fallo externo
            log(f"  ! error leyendo {source}: {exc}")
            continue
        if parsed.bozo and not parsed.entries:
            log(f"  ! feed inválido {source}")
            continue
        for entry in parsed.entries[:40]:
            title = clean_html(entry.get("title", "")).strip()
            link = entry.get("link", "").strip()
            if not title or not link:
                continue
            summary = clean_html(entry.get("summary", ""))[:400]
            published = parse_published(entry)
            if published and published < cutoff:
                continue
            haystack = f"{title} {summary}"
            if strict:
                if not matches_andalusia_and_startup(haystack):
                    continue
            else:
                if not matches_andalusia(haystack):
                    continue
            items.append(
                NewsItem(
                    title=title,
                    url=link,
                    source=source,
                    published=published,
                    summary=summary,
                )
            )
    return items


def collect_from_duckduckgo(queries: Iterable[str]) -> list[NewsItem]:
    items: list[NewsItem] = []
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    for query in queries:
        log(f"DDG <- {query}")
        try:
            resp = session.get(
                "https://duckduckgo.com/html/",
                params={"q": query, "kl": "es-es", "df": "w"},
                timeout=REQUEST_TIMEOUT,
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            log(f"  ! error DDG '{query}': {exc}")
            continue
        soup = BeautifulSoup(resp.text, "html.parser")
        for result in soup.select("div.result")[:15]:
            title_el = result.select_one("a.result__a")
            snippet_el = result.select_one(".result__snippet")
            if not title_el:
                continue
            title = title_el.get_text(" ", strip=True)
            link = title_el.get("href", "")
            if not link:
                continue
            snippet = snippet_el.get_text(" ", strip=True) if snippet_el else ""
            host = urlparse(link).netloc.replace("www.", "") or "web"
            haystack = f"{title} {snippet}"
            if not matches_andalusia(haystack):
                continue
            items.append(
                NewsItem(
                    title=title,
                    url=link,
                    source=host,
                    published=None,
                    summary=snippet[:400],
                )
            )
    return items


def collect_from_linkedin_feeds(feed_urls: Iterable[str]) -> list[NewsItem]:
    if not feed_urls:
        return []
    pairs = [(f"LinkedIn ({urlparse(u).netloc or 'feed'})", u) for u in feed_urls]
    return collect_from_rss(pairs, strict=False)


# ---------------------------------------------------------------------------
# Deduplicación y ranking
# ---------------------------------------------------------------------------


def dedupe(items: Iterable[NewsItem]) -> list[NewsItem]:
    seen: dict[str, NewsItem] = {}
    for item in items:
        key = item.key()
        if key and key not in seen:
            seen[key] = item
    return list(seen.values())


def sort_items(items: list[NewsItem]) -> list[NewsItem]:
    def score(item: NewsItem) -> tuple[int, datetime]:
        freshness = item.published or datetime.min.replace(tzinfo=timezone.utc)
        has_startup_kw = any(k in item.title.lower() for k in STARTUP_KEYWORDS)
        return (1 if has_startup_kw else 0, freshness)

    return sorted(items, key=score, reverse=True)


# ---------------------------------------------------------------------------
# Publicación en Slack
# ---------------------------------------------------------------------------


def build_slack_payload(items: list[NewsItem], day: str) -> dict:
    header = f":newspaper: Startups andaluzas — {day}"
    if not items:
        blocks = [
            {"type": "header", "text": {"type": "plain_text", "text": header}},
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "_Hoy no he encontrado noticias relevantes en las fuentes monitorizadas._",
                },
            },
        ]
        return {"text": f"{header} — sin novedades", "blocks": blocks}

    blocks: list[dict] = [
        {"type": "header", "text": {"type": "plain_text", "text": header}},
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"{len(items)} noticias · fuentes RSS + búsqueda web",
                }
            ],
        },
        {"type": "divider"},
    ]
    for item in items:
        date_str = item.published.strftime("%d/%m %H:%M") if item.published else ""
        meta = " · ".join(filter(None, [item.source, date_str]))
        body = item.summary or ""
        if len(body) > 280:
            body = body[:277] + "…"
        text = f"*<{item.url}|{item.title}>*\n_{meta}_"
        if body:
            text += f"\n{body}"
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": text}})
    fallback = f"{header}: " + " | ".join(i.title for i in items[:3])
    return {"text": fallback, "blocks": blocks}


def post_to_slack(payload: dict) -> None:
    if not SLACK_WEBHOOK_URL:
        log("SLACK_WEBHOOK_URL no configurado, imprimiendo payload:")
        print(payload)
        return
    resp = requests.post(SLACK_WEBHOOK_URL, json=payload, timeout=REQUEST_TIMEOUT)
    if resp.status_code >= 300:
        raise RuntimeError(f"Slack respondió {resp.status_code}: {resp.text}")
    log(f"Slack OK ({resp.status_code})")


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------


def main() -> int:
    log("Recolectando RSS (modo estricto: Andalucía + startup)…")
    strict = collect_from_rss(RSS_FEEDS, strict=True)
    log(f"  {len(strict)} items")

    log("Búsqueda web DuckDuckGo…")
    ddg = collect_from_duckduckgo(DDG_QUERIES)
    log(f"  {len(ddg)} items")

    log("LinkedIn RSS opcionales…")
    linkedin = collect_from_linkedin_feeds(LINKEDIN_RSS_FEEDS)
    log(f"  {len(linkedin)} items")

    items = sort_items(dedupe(strict + ddg + linkedin))[:MAX_ITEMS]
    log(f"Total tras dedupe/sort: {len(items)}")

    day = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
    payload = build_slack_payload(items, day)
    post_to_slack(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
