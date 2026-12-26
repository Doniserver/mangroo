"""Wikipedia REST summary and Wikidata aliases. Offline never opens a socket."""

from __future__ import annotations

import json
import urllib.parse
from typing import Any, Callable

from mangroo.collectors.http_gate import fetch_url
from mangroo.collectors.rss import gate_not_modified, gate_text
from mangroo.config import FETCH_TIMEOUT_SEC

# Wikimedia blocks clients with no identifying agent.
WIKI_USER_AGENT = "MANGROO/0.1 (local research; +https://marunn00.github.io/mangroo/)"


def wiki_headers() -> dict[str, str]:
    """Live Wikimedia calls must identify this client or they are rejected."""
    return {
        "User-Agent": WIKI_USER_AGENT,
        "Api-User-Agent": WIKI_USER_AGENT,
    }


def _offline_extract(title: str, lang: str) -> str:
    if lang == "ko":
        return f"{title}에 대한 오프라인 로컬 색인이다. 네트워크를 열지 않는다."
    return f"Offline local index for {title}. This fallback does not open a socket."


def _as_json(fixture: Any) -> Any:
    if isinstance(fixture, (dict, list)):
        return fixture
    if isinstance(fixture, bytes):
        return json.loads(fixture.decode("utf-8"))
    return json.loads(fixture)


def wiki_summary(
    title: str,
    *,
    lang: str = "ko",
    offline: bool = True,
    fixture: dict[str, Any] | bytes | str | None = None,
    fetcher: Callable[..., Any] | None = None,
    timeout: float = FETCH_TIMEOUT_SEC,
) -> dict[str, Any]:
    """REST page summary. Live URL is /api/rest_v1/page/summary/{title}."""
    if offline and fixture is None:
        return {
            "title": title,
            "lang": lang,
            "extract": _offline_extract(title, lang),
            "description": "",
            "url": f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}",
            "offline": True,
        }

    if fixture is not None:
        data = _as_json(fixture)
    else:
        url = (
            f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/"
            f"{urllib.parse.quote(title, safe='')}"
        )
        resp = fetch_url(url, timeout=timeout, headers=wiki_headers(), fetcher=fetcher, source_id="wiki")
        if gate_not_modified(resp):
            return {
                "title": title,
                "lang": lang,
                "extract": "",
                "description": "",
                "url": url,
                "offline": False,
            }
        err = getattr(resp, "error", None)
        text = gate_text(resp)
        if err and not text:
            raise RuntimeError(str(err))
        data = json.loads(text or "{}")

    desktop: dict[str, Any] = {}
    content_urls = data.get("content_urls") if isinstance(data, dict) else None
    if isinstance(content_urls, dict) and isinstance(content_urls.get("desktop"), dict):
        desktop = content_urls["desktop"]
    return {
        "title": str(data.get("title") or title) if isinstance(data, dict) else title,
        "lang": lang,
        "extract": str(data.get("extract") or "") if isinstance(data, dict) else "",
        "description": str(data.get("description") or "") if isinstance(data, dict) else "",
        "url": str(desktop.get("page") or ""),
        "offline": False,
    }


def _aliases_from_payload(data: Any, entity_id: str) -> list[str]:
    if isinstance(data, list):
        return [str(item) for item in data]
    if not isinstance(data, dict):
        return []
    entities = data.get("entities")
    if isinstance(entities, dict):
        entity = entities.get(entity_id) or {}
    else:
        entity = data.get(entity_id) or data
    if not isinstance(entity, dict):
        return []
    found: list[str] = []
    aliases = entity.get("aliases")
    if isinstance(aliases, dict):
        for values in aliases.values():
            if not isinstance(values, list):
                continue
            for item in values:
                if isinstance(item, str):
                    found.append(item)
                elif isinstance(item, dict) and item.get("value"):
                    found.append(str(item["value"]))
    elif isinstance(aliases, list):
        found.extend(str(item) for item in aliases)
    labels = entity.get("labels")
    if isinstance(labels, dict):
        for item in labels.values():
            if isinstance(item, dict) and item.get("value"):
                found.append(str(item["value"]))
            elif isinstance(item, str):
                found.append(item)
    seen: set[str] = set()
    unique: list[str] = []
    for name in found:
        if name in seen:
            continue
        seen.add(name)
        unique.append(name)
    return unique


def wikidata_aliases(
    entity_id: str,
    *,
    offline: bool = True,
    fixture: dict[str, Any] | bytes | str | list[str] | None = None,
    fetcher: Callable[..., Any] | None = None,
    timeout: float = FETCH_TIMEOUT_SEC,
) -> list[str]:
    """Alias list. Live uses wikidata wbgetentities. Offline returns the fixture list."""
    if fixture is not None:
        return _aliases_from_payload(_as_json(fixture), entity_id)
    if offline:
        return []

    params = urllib.parse.urlencode(
        {
            "action": "wbgetentities",
            "ids": entity_id,
            "props": "aliases|labels",
            "format": "json",
        }
    )
    url = f"https://www.wikidata.org/w/api.php?{params}"
    resp = fetch_url(url, timeout=timeout, headers=wiki_headers(), fetcher=fetcher, source_id="wikidata")
    if gate_not_modified(resp):
        return []
    err = getattr(resp, "error", None)
    text = gate_text(resp)
    if err and not text:
        raise RuntimeError(str(err))
    return _aliases_from_payload(json.loads(text or "{}"), entity_id)
