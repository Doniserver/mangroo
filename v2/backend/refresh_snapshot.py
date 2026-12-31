import argparse
import json
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlsplit

from .media import extract, link_icons, photos_from, safe_https, safe_icon
from .hydrate import validate
from .alternatives import ROLES, on_topic
from .synthesize import attach_story, db, decision_pack, story_adaptive, upgrade_snapshot
from .viz import VIZ_VERSION, visualize

SNAP = Path(__file__).resolve().parents[1] / "web/public/snapshot_v2.json"
SECRET = {"api_key", "authorization", "password", "secret", "token"}


def live_pack(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mangroo/2.0 news reader"})
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            return extract(response.read(2_000_000), response.geturl())
    except (OSError, urllib.error.URLError, ValueError, TimeoutError):
        return None


def wiki_thumbnail(title):
    request = urllib.request.Request(
        "https://ko.wikipedia.org/api/rest_v1/page/summary/" + quote(title.replace(" ", "_")),
        headers={"User-Agent": "Mangroo/2.0 (local news reader)"})
    try:
        with urllib.request.urlopen(request, timeout=6) as response:
            payload = json.loads(response.read().decode())
    except (OSError, urllib.error.URLError, ValueError, TimeoutError, json.JSONDecodeError):
        return ""
    return safe_https((payload.get("thumbnail") or {}).get("source") or "")


def public(value):
    return isinstance(value, str) and value.startswith("https://")


def clean(value):
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items() if key.lower() not in SECRET}
    if isinstance(value, list):
        return [clean(item) for item in value]
    return value


def with_photos(data, pack):
    photos = (pack or {}).get("photos") or []
    tables = (pack or {}).get("tables") or []
    if not photos and not tables:
        return data
    updates = {k: pack[k] for k in ("author","sitename","tables") if pack.get(k)}
    if photos:
        updates.update(photos=photos, image=photos[0]["url"], credit=photos[0]["credit"])
    article = dict(data.get("article") or data["sources"][0], **updates)
    sources = [dict(row) for row in data.get("sources") or []]
    if sources:
        sources[0].update(updates)
    return dict(data, article=article, sources=sources)


def upgrade_public(data):
    article = data["article"]
    sources = [s for s in data["sources"] if s.get("role") not in ROLES]
    by_title = {s["title"]: s for s in sources}
    alternatives = {}
    for row in data.get("alternatives") or []:
        if (row.get("role") not in ROLES or not public(row.get("url"))
                or not on_topic(article, row.get("text", ""))):
            continue
        existing = by_title.get(row["title"])
        if existing:
            row = dict(row, url=existing["url"], domain=existing["domain"])
        alternatives[row["url"]] = row
    urls = {s["url"] for s in sources}
    sources.extend(dict(row, highlights_only=True) for url,row in alternatives.items() if url not in urls)
    result = upgrade_snapshot(dict(data, sources=sources, viz_version=None))
    result["alternatives"] = [alternatives[s["url"]] for s in result["sources"] if s["url"] in alternatives]
    for key in ("story", "story_blueprint", "story_version"):
        if key in data:
            result[key] = data[key]
    if not ((data.get("decision") or {}).get("what_if") or {}).get("baseline"):
        cited = [c for c in result["claims"] if c["citations"]]
        result["decision"] = decision_pack({}, article, result["sources"], data.get("financial_context") or [], cited)
    return attach_story(result)


def refresh_public():
    data = json.loads(SNAP.read_text())
    data["analyses"] = [upgrade_public(row) for row in data["analyses"]]
    SNAP.write_text(json.dumps(data, ensure_ascii=False))


def cache_for(url):
    if not public(url):
        return None, None
    with db() as conn:
        rows = conn.execute("SELECT id, result FROM v2_1").fetchall()
    found = []
    for key, raw in rows:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if data.get("input") == url:
            found.append((key, data))
    found.sort(key=lambda item: bool((item[1].get("decision") or {}).get("what_if")), reverse=True)
    return found[0] if found else (None, None)


def grounded(cached):
    financials = []
    for row in cached.get("financial_context") or []:
        if not isinstance(row, dict) or not row.get("issuer"):
            continue
        years = [year for year in row.get("years") or []
                 if isinstance(year, dict) and public(year.get("url")) and all(metric in year for metric in ("매출액","영업이익","당기순이익"))]
        if len(years) >= 3:
            financials.append(dict(issuer=row["issuer"], years=years[:3]))
    alternatives = [clean(row) for row in cached.get("alternatives") or []
                    if isinstance(row, dict) and public(row.get("url")) and row.get("title")]
    sectors = [clean(row) for row in cached.get("sector_comparators") or []
               if isinstance(row, dict) and row.get("issuer") and "https://dart.fss.or.kr/" in json.dumps(row, ensure_ascii=False)]
    timeline = [{key: row[key] for key in ("date","title","url","kind") if key in row}
                for row in cached.get("timeline") or []
                if isinstance(row, dict) and row.get("date") and (public(row.get("url")) or row.get("title"))]
    decision = clean(cached.get("decision")) if isinstance(cached.get("decision"), dict) and (cached["decision"].get("what_if") or {}).get("base") else None
    return dict(decision=decision, alternatives=alternatives, financial_context=financials,
                sector_comparators=sectors, timeline=timeline)


def apply_grounded(data, fields):
    merged = dict(data)
    if fields["decision"]:
        merged["decision"] = fields["decision"]
    for key in ("alternatives", "financial_context", "sector_comparators", "timeline"):
        if fields[key]:
            merged[key] = fields[key]
    return merged


def redraw(data):
    data = dict(data, claims=data.get("claims") or [], wiki_cards=data.get("wiki_cards") or [])
    removed = (data.get("viz") or {}).get("source_audit", {}).get("deduped_outlets") or []
    told = attach_story(data)
    return dict(told, viz=visualize(told, removed), viz_version=VIZ_VERSION)


def save_cache(key, cached, pack):
    if not key or not public(cached.get("input")):
        return
    updated = redraw(with_photos(cached, pack))
    with db() as conn:
        conn.execute("UPDATE v2_1 SET result=? WHERE id=?", (json.dumps(updated, ensure_ascii=False), key))


def confirmed(url):
    target = safe_https(url) or safe_icon(url)
    if not target:
        return ""
    request = urllib.request.Request(target, headers={"User-Agent": "Mangroo/2.0 news reader", "Range": "bytes=0-63"})
    try:
        with urllib.request.urlopen(request, timeout=6) as response:
            final = response.geturl()
            if not (safe_https(final) or safe_icon(final)):
                return ""
            blob = response.read(64)
            kind = (response.headers.get("Content-Type") or "").lower()
    except (OSError, urllib.error.URLError, ValueError, TimeoutError):
        return ""
    if blob.startswith((b"GIF8", b"<", b"{")) or "image/gif" in kind or "image/svg" in kind:
        return ""
    loaded = kind.startswith("image/") or blob.startswith((b"\x89PNG", b"\xff\xd8", b"RIFF")) or blob[:4] == b"\x00\x00\x01\x00"
    return target if loaded else ""


def fetch_html(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mangroo/2.0 news reader"})
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            final = response.geturl()
            if not str(final).lower().startswith("https://"):
                return "", ""
            validate(final)
            return final, response.read(800_000).decode("utf-8", "replace")
    except (OSError, urllib.error.URLError, ValueError, TimeoutError):
        return "", ""


def media_for(url):
    final, html = fetch_html(url)
    if not html:
        return "", ""
    photos, _tables, _page = photos_from(html, final)
    for photo in photos:
        if confirmed(photo.get("url") or ""):
            return photo["url"], ""
    for icon in link_icons(html, final):
        if confirmed(icon):
            return "", icon
    host = urlsplit(final).hostname
    if host:
        icon = confirmed(safe_icon(f"https://{host}/favicon.ico"))
        if icon:
            return "", icon
    return "", ""


def with_rows(data):
    story = data.get("story") if isinstance(data.get("story"), dict) else None
    article = data.get("article") if isinstance(data.get("article"), dict) else {}
    fresh = story_adaptive(article.get("text") or "", data.get("sources") or [])
    if not story or not fresh["rows"]:
        return data
    adaptive = dict(story.get("adaptive_data") or {}, rows=fresh["rows"])
    story = dict(story, adaptive_data=adaptive)
    blueprint = data.get("story_blueprint") if isinstance(data.get("story_blueprint"), dict) else None
    if blueprint is not None:
        blueprint = dict(blueprint, adaptive_data=dict(blueprint.get("adaptive_data") or {}, rows=fresh["rows"]))
    return dict(data, story=story, story_blueprint=blueprint or story)


def paint(rows, found):
    painted = []
    for row in rows or []:
        if not isinstance(row, dict) or not public(row.get("url")):
            painted.append(row)
            continue
        if row["url"] not in found:
            found[row["url"]] = media_for(row["url"])
        image, icon = found[row["url"]]
        if image:
            painted.append(dict(row, image=image))
        elif icon and not row.get("image"):
            painted.append(dict(row, favicon=icon))
        else:
            painted.append(row)
    return painted


def patch_public():
    data = json.loads(SNAP.read_text())
    found = {}
    urls = []
    for index, analysis in enumerate(data["analyses"]):
        merged = upgrade_public(with_rows(dict(analysis, alternatives=paint(analysis.get("alternatives") or [], found))))
        data["analyses"][index] = merged
        url = (merged.get("article") or {}).get("url") or merged.get("input") or ""
        if public(url):
            urls.append(url)
    SNAP.write_text(json.dumps(data, ensure_ascii=False))
    with db() as conn:
        for key, raw in conn.execute("SELECT id, result FROM v2_1").fetchall():
            try:
                cached = json.loads(raw)
            except json.JSONDecodeError:
                continue
            url = cached.get("input") or (cached.get("article") or {}).get("url") or ""
            if url not in urls:
                continue
            decision, viz = cached.get("decision"), cached.get("viz")
            updated = with_rows(dict(cached, alternatives=paint(cached.get("alternatives") or [], found)))
            updated["decision"] = decision
            updated["viz"] = viz
            conn.execute("UPDATE v2_1 SET result=? WHERE id=?", (json.dumps(updated, ensure_ascii=False), key))
    return found


def main():
    data = json.loads(SNAP.read_text())
    for index, analysis in enumerate(data["analyses"]):
        url = (analysis.get("article") or {}).get("url") or ""
        pack = live_pack(url) if public(url) else None
        key, cached = cache_for(url)
        merged = with_photos(analysis, pack)
        if cached:
            merged = apply_grounded(merged, grounded(cached))
        merged = upgrade_public(merged)
        cards = []
        for card in merged.get("wiki_cards") or []:
            cards.append(dict(card, thumbnail=card.get("thumbnail") or wiki_thumbnail(card.get("term", ""))))
        data["analyses"][index] = dict(merged, wiki_cards=cards)
        save_cache(key, cached, pack)
    SNAP.write_text(json.dumps(data, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--public-only", action="store_true")
    if parser.parse_args().public_only:
        refresh_public()
    else:
        main()
