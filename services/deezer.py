"""Данные об артистах и треках из Deezer (бесплатно, без ключа).

Заменяет то, что раньше брали у Last.fm: фото и число поклонников,
похожие артисты, альбом и обложка трека, топы по жанрам. Last.fm закрыл
выдачу бесплатных ключей, а Deezer отдаёт эти данные открыто.
"""

import logging
import time
from urllib.parse import quote

import requests
from flask import current_app

log = logging.getLogger(__name__)

DEEZER_ROOT = "https://api.deezer.com"
DEEZER_TTL = 7 * 24 * 3600
NOT_FOUND_TTL = 6 * 3600

# Жанры Deezer по ключам ярлыков на главной (services/genres.py).
# Эпохи (70-е, 80-е) в Deezer нет - для них остаётся фильтр MusicBrainz.
GENRE_IDS = {
    "rock": 152,
    "electronic": 106,
    "pop": 132,
    "hip-hop": 116,
    "jazz": 129,
}


class DeezerError(Exception):
    """Deezer недоступен или вернул ошибку."""


def _cache():
    return current_app.extensions["disk_cache"]


def _get(path, **params):
    """GET к Deezer с кэшем. Любая проблема -> DeezerError."""
    if params:
        path = path + "?" + "&".join(f"{k}={quote(str(v), safe='')}" for k, v in params.items())
    key = "dz:" + path
    cached = _cache().get(key)
    if cached is not None:
        return None if "__none__" in cached else cached

    cfg = current_app.config
    try:
        resp = requests.get(
            DEEZER_ROOT + path,
            headers={"User-Agent": cfg["MB_USER_AGENT"]},
            timeout=cfg["HTTP_TIMEOUT"],
        )
    except requests.Timeout as exc:
        raise DeezerError(f"Deezer: таймаут ({path})") from exc
    except requests.RequestException as exc:
        raise DeezerError(f"Deezer: сетевая ошибка ({path}): {exc}") from exc

    if resp.status_code != 200:
        raise DeezerError(f"Deezer: HTTP {resp.status_code} ({path})")
    try:
        data = resp.json()
    except ValueError as exc:
        raise DeezerError(f"Deezer: некорректный JSON ({path})") from exc

    # Deezer и прочие ошибки отдаёт в теле с HTTP 200
    if isinstance(data, dict) and data.get("error"):
        message = (data["error"] or {}).get("message") if isinstance(data["error"], dict) else data["error"]
        # "no data" - нормальное "не найдено", запоминаем ненадолго
        if "no data" in str(message).lower() or (isinstance(data["error"], dict) and data["error"].get("code") == 800):
            _cache().set(key, {"__none__": 1}, NOT_FOUND_TTL)
            return None
        raise DeezerError(f"Deezer: {message} ({path})")

    _cache().set(key, data, DEEZER_TTL)
    return data


def _find_artist(name):
    data = _get("/search/artist", q=name, limit=1)
    items = (data or {}).get("data") or []
    return items[0] if items else None


def artist_info(name):
    """Фото, число поклонников и ссылка на Deezer для артиста по имени."""
    hit = _find_artist(name)
    if not hit:
        return None
    return {
        "id": hit.get("id"),
        "name": hit.get("name"),
        "image": hit.get("picture_xl") or hit.get("picture_big"),
        "url": hit.get("link"),
        "fans": hit.get("nb_fan"),
        "source": "Deezer",
    }


def similar_artists(name, limit=12):
    """Похожие артисты Deezer в формате, который ждёт шаблон артиста."""
    hit = _find_artist(name)
    if not hit:
        return []
    data = _get(f"/artist/{hit['id']}/related", limit=limit)
    out = []
    for a in (data or {}).get("data") or []:
        out.append(
            {
                "name": a.get("name", "?"),
                "mbid": None,
                "image": a.get("picture_medium"),
                "url": a.get("link"),
            }
        )
    return out


def track_info(artist, title):
    """Альбом, обложка и ссылка Deezer для трека по исполнителю и названию."""
    if not (artist and title):
        return None
    query = f'artist:"{artist}" track:"{title}"'
    data = _get("/search/track", q=query, limit=1)
    items = (data or {}).get("data") or []
    if not items:
        # Точный запрос мог не найтись - пробуем свободный текст
        data = _get("/search/track", q=f"{artist} {title}", limit=1)
        items = (data or {}).get("data") or []
    if not items:
        return None
    t = items[0]
    album = t.get("album") or {}
    return {
        "id": t.get("id"),
        "album": album.get("title"),
        "image": album.get("cover_xl") or album.get("cover_big"),
        "url": t.get("link"),
        "preview": t.get("preview"),  # 30-секундный отрывок MP3
        "duration": t.get("duration"),
        "source": "Deezer",
    }


def genre_top_artists(genre_key, limit=30):
    """Топ артистов жанра Deezer -> строки таблицы (name, fans, href-данные)."""
    genre_id = GENRE_IDS.get(genre_key)
    if not genre_id:
        return []
    data = _get(f"/genre/{genre_id}/artists", limit=limit)
    out = []
    for rank, a in enumerate((data or {}).get("data") or [], start=1):
        out.append(
            {
                "rank": rank,
                "name": a.get("name", "?"),
                "mbid": None,
                "fans": a.get("nb_fan"),
            }
        )
    return out


def genre_top_tracks(genre_key, limit=30):
    """Топ треков жанра Deezer -> строки таблицы в формате поиска треков."""
    genre_id = GENRE_IDS.get(genre_key)
    if not genre_id:
        return []
    data = _get(f"/chart/{genre_id}/tracks", limit=limit)
    out = []
    for rank, t in enumerate((data or {}).get("data") or [], start=1):
        artist = t.get("artist") or {}
        out.append(
            {
                "rank": rank,
                "title": t.get("title", "?"),
                "mbid": None,
                "artist": artist.get("name", "?"),
                "artist_mbid": None,
                "duration": t.get("duration"),
            }
        )
    return out


def artist_albums(name, limit=12):
    """Альбомы артиста с обложками (для сетки на странице артиста)."""
    hit = _find_artist(name)
    if not hit:
        return []
    data = _get(f"/artist/{hit['id']}/albums", limit=limit)
    out = []
    for a in (data or {}).get("data") or []:
        out.append(
            {
                "title": a.get("title", "?"),
                "cover": a.get("cover_medium") or a.get("cover_big"),
                "year": (a.get("release_date") or "")[:4],
                "url": a.get("link"),
            }
        )
    return out


def artist_top_tracks(name, limit=8):
    """Популярные треки артиста (Deezer top) для страницы артиста.

    У Deezer эндпоинт /top в некоторых регионах отдаёт всего 1 трек.
    Тогда добираем треки из первых альбомов артиста.
    """
    hit = _find_artist(name)
    if not hit:
        return []
    data = _get(f"/artist/{hit['id']}/top", limit=limit)
    out = _tracks_from(data)
    if len(out) < min(limit, 3):
        out = _album_tracks(hit["id"], limit) or out
    return out[:limit]


def _tracks_from(data, artist_name=""):
    out = []
    for t in (data or {}).get("data") or []:
        artist = t.get("artist") or {}
        out.append(
            {
                "title": t.get("title", "?"),
                "artist": artist.get("name") or artist_name or "?",
                "duration": t.get("duration"),
                "cover": (t.get("album") or {}).get("cover_small"),
                "url": t.get("link"),
            }
        )
    return out


def _album_tracks(artist_id, limit):
    """Треки из первых альбомов артиста (запасной источник, если top пуст)."""
    albums = _get(f"/artist/{artist_id}/albums", limit=4)
    out = []
    for a in (albums or {}).get("data") or []:
        data = _get(f"/album/{a['id']}/tracks", limit=limit)
        out.extend(_tracks_from(data, a.get("artist", {}).get("name") if isinstance(a.get("artist"), dict) else ""))
        if len(out) >= limit:
            break
    return out[:limit]


def similar_tracks(artist, title, limit=8):
    """Другие популярные треки этого исполнителя (Deezer artist top).

    Отдельного эндпоинта "похожие треки" у Deezer нет (only artist/related),
    поэтому показываем ещё треки того же артиста - это всегда осмысленно.
    """
    if not artist:
        return []
    top = artist_top_tracks(artist, limit=limit + 4)
    out = []
    for t in top:
        if (t.get("title") or "").strip().lower() == (title or "").strip().lower():
            continue
        out.append(t)
        if len(out) >= limit:
            break
    return out


# Жанры Deezer, среди которых выбираем случайные подборки для «Мне повезёт»
RANDOM_GENRES = [152, 106, 132, 116, 129, 85, 464, 169, 165, 153, 113, 98, 144, 2, 16, 197, 81, 75]


def random_picks(count=8):
    """Случайные артисты и треки из НЕСКОЛЬКИХ случайных жанров Deezer.

    Чтобы подборка не повторялась между нажатиями, берём несколько случайных
    жанров, из каждого — весь список артистов/треков, объединяем, убираем
    дубликаты по имени и выбираем случайное окно нужного размера. Пул
    получается в сотни позиций, поэтому повторы редки.
    """
    import random

    genres = random.sample(RANDOM_GENRES, 3)
    artists, tracks = {}, {}
    for gid in genres:
        for a in genre_top_artists_by_id(gid, limit=100) or []:
            name = (a.get("name") or "").strip()
            if name:
                artists[name.lower()] = {
                    "name": name,
                    "fans": a.get("nb_fan"),
                    "url": a.get("link"),
                }
        for t in chart_tracks_by_id(gid, limit=100) or []:
            title = (t.get("title") or "").strip()
            artist = (t.get("artist") or {}).get("name", "?")
            if title:
                tracks[(title.lower(), artist.lower())] = {
                    "title": title,
                    "artist": artist,
                    "url": t.get("link"),
                }

    artist_list = list(artists.values())
    track_list = list(tracks.values())
    random.shuffle(artist_list)
    random.shuffle(track_list)
    return {
        "artists": artist_list[:count],
        "tracks": track_list[:count],
    }


def genre_top_artists_by_id(genre_id, limit=30):
    data = _get(f"/genre/{genre_id}/artists", limit=limit)
    return (data or {}).get("data") or []


def chart_tracks_by_id(genre_id, limit=30):
    data = _get(f"/chart/{genre_id}/tracks", limit=limit)
    return (data or {}).get("data") or []


def album_info(artist, title):
    """Обложка, лейбл, число треков, фанаты и жанры альбома по Deezer."""
    if not (artist and title):
        return None
    data = _get("/search/album", q=f'artist:"{artist}" album:"{title}"', limit=1)
    items = (data or {}).get("data") or []
    if not items:
        data = _get("/search/album", q=f"{artist} {title}", limit=1)
        items = (data or {}).get("data") or []
    if not items:
        return None
    aid = items[0].get("id")
    if not aid:
        return None
    full = _get(f"/album/{aid}") or {}
    return {
        "cover": full.get("cover_xl") or full.get("cover_big") or items[0].get("cover_xl"),
        "label": full.get("label"),
        "nb_tracks": full.get("nb_tracks"),
        "fans": full.get("fans"),
        "release_date": full.get("release_date"),
        "duration": full.get("duration"),
        "genres": [g.get("name") for g in (full.get("genres") or {}).get("data", [])],
        "url": full.get("link"),
    }
