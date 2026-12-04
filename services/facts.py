"""Блок "Этот день в истории музыки" и бегущая строка на главной.

Два источника фактов для "Этого дня":
1. data/on_this_day.json - ручная таблица по ключу ММ-ДД (правится без
   перезапуска сервера).
2. Таблица release_dates в Supabase - альбомы, которые уже встречались на
   открытых страницах артистов. Так база фактов сама растёт, пока по вики ходят.
"""

import json
import logging
import random
import threading
import time
from datetime import date, timedelta
from pathlib import Path

from flask import current_app

log = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
ON_THIS_DAY = DATA_DIR / "on_this_day.json"
TICKER = DATA_DIR / "music_facts.json"

MONTHS_GEN = [
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]
RG_WORD = {"Album": "альбом", "EP": "EP", "Single": "сингл"}

# Кэш прочитанных JSON-файлов в памяти: {путь: (время изменения, данные)}
_json_cache = {}
_json_lock = threading.Lock()


def _load_json(path, default):
    """Читает JSON, но перечитывает файл, только если он изменился.

    Сравниваем время изменения файла (mtime) с запомненным: если файл
    правили, берём новую версию. Поэтому факты можно дописывать в JSON
    прямо во время работы сайта, без перезапуска.
    """
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return default
    with _json_lock:
        hit = _json_cache.get(path)
        if hit and hit[0] == mtime:
            return hit[1]
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.error("Не удалось прочитать %s", path, exc_info=True)
            data = default
        _json_cache[path] = (mtime, data)
        return data


def human_date(d, year=None):
    text = f"{d.day} {MONTHS_GEN[d.month - 1]}"
    return f"{text} {year} года" if year else text


# ---------- индекс релизов в Supabase ----------


def _store():
    return current_app.extensions.get("wiki_store")


def index_releases(artist, disco):
    """Запоминает альбомы с полной датой (ГГГГ-ММ-ДД) для блока "Этот день"."""
    # Даты вида "1991" или "1991-09" пропускаем: по ним нельзя понять день
    rows = [
        (
            rg["id"],
            rg["title"],
            artist["id"],
            artist["name"],
            rg.get("primary_type", ""),
            rg["date"],
            rg["date"][5:10],
        )
        for rg in disco.get("albums", [])
        if len(rg.get("date") or "") == 10
    ]
    if not rows:
        return
    try:
        _store().upsert_release_dates(rows)
    except Exception:  # noqa: BLE001
        # Индекс фактов - приятный бонус, из-за него страница артиста падать не должна
        log.error("Не удалось обновить индекс релизов", exc_info=True)


def _release_facts(rows):
    """Строки release_dates -> факты "вышел ..." (без привязки к дате дня)."""
    out = []
    for r in rows:
        date = r.get("date") or ""
        if len(date) < 4:
            continue
        out.append(
            {
                "year": int(date[:4]),
                "text": f"вышел {RG_WORD.get(r.get('rg_type'), 'релиз')}"
                f" {r.get('artist_name')} «{r.get('title')}»",
                "artist_id": r.get("artist_id"),
                "source": "MusicBrainz",
            }
        )
    return out


def _releases_by_day(days):
    """Релизы для набора дней одним запросом к базе -> {ММ-ДД: [факты]}."""
    try:
        grouped = _store().releases_for_days(days)
    except Exception:  # noqa: BLE001
        log.error("Не удалось прочитать индекс релизов", exc_info=True)
        return {}
    return {day: _release_facts(rows) for day, rows in grouped.items()}


# Готовый ответ "Этот день" кэшируем в памяти на несколько минут: главную
# часто открывают подряд, а база release_dates меняется медленно
_on_this_day_cache = {}
_on_this_day_lock = threading.Lock()
ON_THIS_DAY_TTL = 300


# ---------- публичное API ----------


def _merge(manual, cached, limit):
    """Смешивает ручные факты и релизы из базы, убирая повторы."""
    manual = list(manual)

    def is_new(rel):
        # Релиз из кэша, который уже описан в ручной таблице, не дублируем
        title = rel["text"].rsplit("«", 1)[-1].rstrip("»")
        return not any(
            m.get("year") == rel["year"] and title in m["text"] for m in manual
        )

    cached = [r for r in cached if is_new(r)]
    picked = manual[:limit]
    if len(picked) < limit:
        picked += cached[: limit - len(picked)]
    elif cached and limit > 1:
        # Один факт из таблицы уступает место релизу из кэша, чтобы было видно,
        # что база пополняется сама
        picked[-1] = cached[0]
    return picked


def on_this_day(today=None, limit=2, lookahead=60):
    """Факты на сегодня. Если на сегодня пусто, берём ближайший день впереди.

    Все дни окна читаются из базы одним запросом, а готовый ответ кэшируется
    на ON_THIS_DAY_TTL секунд: главная открывается мгновенно и не зависит от
    задержки Supabase на каждом переходе.
    """
    today = today or date.today()
    cache_key = (today.toordinal(), limit, lookahead)
    now = time.monotonic()
    with _on_this_day_lock:
        hit = _on_this_day_cache.get(cache_key)
        if hit and hit[0] > now:
            return hit[1]

    manual_all = _load_json(ON_THIS_DAY, {})
    days = [
        (today + timedelta(days=shift)) for shift in range(lookahead + 1)
    ]
    month_days = [f"{d.month:02d}-{d.day:02d}" for d in days]
    releases = _releases_by_day(month_days)

    result = None
    for shift, d in enumerate(days):
        month_day = month_days[shift]
        manual = [
            dict(f, source="таблица фактов")
            for f in (manual_all.get(month_day) or [])
            if f.get("text")
        ]
        random.shuffle(manual)
        picked = _merge(manual, releases.get(month_day, []), limit)
        if picked:
            for f in picked:
                f["date_text"] = human_date(d, f.get("year"))
            result = {
                "is_today": shift == 0,
                "day": human_date(d),
                "facts": sorted(picked, key=lambda f: f.get("year") or 0),
            }
            break

    if result is None:
        result = {"is_today": True, "day": human_date(today), "facts": []}

    with _on_this_day_lock:
        _on_this_day_cache[cache_key] = (now + ON_THIS_DAY_TTL, result)
    return result


def ticker_facts():
    facts = [f for f in _load_json(TICKER, []) if isinstance(f, str) and f.strip()]
    random.shuffle(facts)
    return facts
