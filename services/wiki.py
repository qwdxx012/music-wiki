"""Полная биография исполнителя из Википедии (русская, иначе английская).

Ключ не нужен. Last.fm закрыл бесплатную выдачу ключей, поэтому текст
биографии берём из Википедии. На сайте показываем статью целиком (разбитую
на абзацы и подзаголовки), а не короткую выжимку со ссылкой: приложение
должно быть самостоятельным.
"""

import logging
import re
from urllib.parse import quote

import requests
from flask import current_app

log = logging.getLogger(__name__)

WIKI_TTL = 7 * 24 * 3600
# Верхняя граница текста, чтобы страница не раздувалась бесконечно
MAX_CHARS = 24000
# Служебные разделы статьи, которые не нужны в карточке артиста
SKIP_SECTIONS = (
    "примечания",
    "литература",
    "ссылки",
    "источники",
    "смотри также",
    "см. также",
    "references",
    "external links",
    "further reading",
    "see also",
    "notes",
    "bibliography",
    "discography",
    "дискография",
)


def _cache():
    return current_app.extensions["disk_cache"]


def _headers():
    return {"User-Agent": current_app.config["MB_USER_AGENT"]}


def _timeout():
    return current_app.config["HTTP_TIMEOUT"]


def _search(lang, query):
    """Заголовок первой статьи по поисковому запросу или None."""
    try:
        resp = requests.get(
            f"https://{lang}.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "format": "json",
                "srlimit": 1,
            },
            headers=_headers(),
            timeout=_timeout(),
        )
        resp.raise_for_status()
        hits = (resp.json().get("query") or {}).get("search") or []
    except (requests.RequestException, ValueError):
        return None
    return hits[0]["title"] if hits else None


def _full_text(lang, title):
    """Полный текст статьи в виде списка блоков {type, text}.

    Берём plaintext-извлечение (без вики-разметки), выкидываем служебные
    разделы (примечания, ссылки и т.п.) и превращаем в абзацы/подзаголовки,
    чтобы шаблон показал статью целиком.
    """
    try:
        resp = requests.get(
            f"https://{lang}.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "prop": "extracts",
                "explaintext": 1,
                "titles": title,
                "format": "json",
                "redirects": 1,
            },
            headers=_headers(),
            timeout=_timeout(),
        )
        if resp.status_code != 200:
            return None
        pages = (resp.json().get("query") or {}).get("pages") or {}
    except (requests.RequestException, ValueError):
        return None

    page = next(iter(pages.values()), {})
    raw = (page.get("extract") or "").strip()
    if not raw or "may refer to" in raw[:200]:
        return None
    return _blocks(raw[:MAX_CHARS])


def _blocks(raw):
    """Plaintext статьи -> список абзацев и подзаголовков.

    Википедия отдаёт заголовки разделов с маркерами "== Название ==". Снимаем
    маркеры, служебные разделы (примечания, ссылки и т.п.) и их текст
    отбрасываем, остальное - абзацы. Длинные абзацы (в статье бывает один
    абзац на несколько тысяч символов) делим по предложениям, чтобы текст
    не превращался в сплошную стену.
    """
    out = []
    skip = False
    for line in raw.splitlines():
        text = line.strip()
        if not text:
            continue
        heading = _heading_text(text)
        if heading is not None:
            if heading.lower().rstrip(":") in SKIP_SECTIONS:
                skip = True
                continue
            skip = False
            if heading:
                out.append({"type": "h", "text": heading})
            continue
        if skip:
            continue
        for chunk in _split_long(text):
            out.append({"type": "p", "text": chunk})
    return out


# Абзацы длиннее этого делим на части по границам предложений
MAX_PARA = 650


def _split_long(text):
    """Делит длинный абзац на части по предложениям, не разрывая их."""
    if len(text) <= MAX_PARA:
        return [text]
    # Режем после ". ", "! ", "? " (учитывая закрывающую кавычку/скобку)
    sentences = re.split(r"(?<=[.!?…])\s+(?=[«\"А-ЯA-ZЁ])", text)
    parts, buf = [], ""
    for sentence in sentences:
        if buf and len(buf) + len(sentence) + 1 > MAX_PARA:
            parts.append(buf.strip())
            buf = sentence
        else:
            buf = f"{buf} {sentence}".strip() if buf else sentence
    if buf:
        parts.append(buf.strip())
    return parts


_HEADING_RE = re.compile(r"^=+\s*(.+?)\s*=+$")


def _heading_text(text):
    """Заголовок раздела без маркеров '==' или None, если это не заголовок."""
    match = _HEADING_RE.match(text)
    if match:
        return match.group(1).strip()
    return None


def summary(name, kind=""):
    """Полная биография исполнителя/песни.

    kind - подсказка для поиска ("группа", "музыкант", "песня"), чтобы
    запрос "Кино" не попал на статью про киноискусство. Результат кэшируется,
    в том числе пустой ({}), чтобы не искать повторно.
    """
    name = (name or "").strip()
    if not name:
        return None
    key = f"wiki:full3:{kind}:{name.lower()}"
    cached = _cache().get(key)
    if cached is not None:
        return cached or None

    result = None
    query = f"{name} {kind}".strip()
    for lang in ("ru", "en"):
        for title in (_search(lang, query), name):
            if not title:
                continue
            blocks = _full_text(lang, title)
            if blocks:
                result = {"blocks": blocks, "lang": lang, "title": title}
                break
        if result:
            break

    _cache().set(key, result or {}, WIKI_TTL)
    return result
