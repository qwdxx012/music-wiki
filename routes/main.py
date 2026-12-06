import logging
import re

from flask import (
    Blueprint,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from routes.safe import background, parallel, safe
from services import deezer, facts, genres, shops, wiki
from services import musicbrainz as mb
from services.auth import current_user

bp = Blueprint("main", __name__)
log = logging.getLogger("musicwiki.external")

# MBID - идентификатор MusicBrainz вида 8-4-4-4-12 шестнадцатеричных символов.
# MBID_RE проверяет строку целиком, MBID_ANY ищет MBID внутри ключа кэша
MBID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MBID_ANY = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
TRACK_TABS = {"general": "Общие", "studio": "Запись и студия", "lineup": "Состав"}
SEARCH_KINDS = {"track": "Треки", "artist": "Исполнители"}


def _require_mbid(mbid):
    # Мусор в адресе отсекаем сразу, не тратя запрос к MusicBrainz
    if not MBID_RE.match(mbid):
        return _error(404, "Ошибка", "Неверный идентификатор MusicBrainz.")
    return None


def _cache():
    return current_app.extensions["disk_cache"]


def _store():
    return current_app.extensions["wiki_store"]


def _social():
    return current_app.extensions["social"]


@bp.route("/")
def index():
    luck, _ = safe("Deezer: подборка «Мне повезёт»", deezer.random_picks, 4)
    return render_template(
        "index.html",
        today=facts.on_this_day(),
        ticker=facts.ticker_facts(),
        genres=genres.GENRES,
        feed=_social().feed(12),
        shop_map=shops.map_svg(),
        luck=luck or {"artists": [], "tracks": []},
    )


@bp.route("/shops")
def shops_page():
    """Окно «Где купить»: весь мир -> страна (приближение) -> город."""
    country = request.args.get("country", "").strip()
    city = request.args.get("city", "").strip()
    return render_template(
        "shops.html",
        m=shops.map_svg(country or None, city or None),
        countries=shops.countries(),
        cities=shops.cities(country) if country else [],
        stores=shops.search(country or None, city or None),
        country=country,
        city=city,
    )


@bp.route("/about")
def about():
    return render_template("about.html")


@bp.route("/api/health")
def health():
    """Служебная проверка для nginx и Docker Compose."""
    return jsonify(status="ok", service="music-wiki")


# ---------- поиск ----------


def _fmt_duration(sec):
    return f"{sec // 60}:{sec % 60:02d}" if sec else ""


def _genre_top_results(kind, genre_key):
    """Топ Deezer по жанру -> строки таблицы. Возвращает (results, failed).

    У Deezer часто нет MBID, поэтому ссылки ведут на */lookup: там мы
    сами найдём нужную страницу в MusicBrainz по имени.
    """
    if kind == "artist":
        items, failed = safe(
            "Deezer: топ артистов по жанру", deezer.genre_top_artists, genre_key
        )
        rows = [
            {
                "rank": a["rank"],
                "name": a["name"],
                "href": url_for(".artist_lookup", name=a["name"], mbid=""),
            }
            for a in items or []
        ]
        return rows, failed

    items, failed = safe(
        "Deezer: топ треков по жанру", deezer.genre_top_tracks, genre_key
    )
    rows = []
    for t in items or []:
        artist_href = url_for(".artist_lookup", name=t["artist"], mbid="")
        rows.append(
            {
                "rank": t["rank"],
                "title": t["title"],
                "length": _fmt_duration(t["duration"]),
                "href": url_for(
                    ".track_lookup", artist=t["artist"], title=t["title"], mbid=""
                ),
                "artists": [{"name": t["artist"], "join": "", "href": artist_href}],
            }
        )
    return rows, failed


@bp.route("/search")
def search():
    q = request.args.get("q", "").strip()
    genre_key = request.args.get("genre", "").strip().lower()
    genre = genres.get(genre_key)
    if not genre:
        genre_key = ""
    # По ярлыку жанра (без текста) по умолчанию показываем исполнителей
    kind = request.args.get("type") or ("artist" if genre and not q else "track")
    if kind not in SEARCH_KINDS:
        kind = "track"
    if not q and not genre:
        return redirect(url_for(".index"))

    results, error, notice, source, lfm_mode = [], None, None, "MusicBrainz", False

    # Чистый жанр без текста: сначала пробуем топ Deezer (там известные имена).
    # Не вышло - молча переходим на поиск MusicBrainz с фильтром по тегу
    if genre and not q:
        results, failed = _genre_top_results(kind, genre_key)
        if results:
            lfm_mode, source = True, f"Deezer, жанр «{genre['label']}»"
        elif failed:
            notice = "Deezer временно недоступен, показываю данные MusicBrainz."

    if not lfm_mode:
        extra = None
        if genre:
            extra = genre["mb_artist"] if kind == "artist" else genre["mb_recording"]
        try:
            if kind == "artist":
                results = mb.search_artists(q, extra=extra)
            else:
                results = mb.search_recordings(q, extra=extra)
        except mb.MBBadQuery:
            # Остальные ошибки MusicBrainz ловит общий обработчик mb_error ниже
            log.error(
                "MusicBrainz не понял запрос q=%r genre=%r", q, genre_key, exc_info=True
            )
            error = "MusicBrainz не понял запрос. Попробуйте убрать спецсимволы."

    # Аналитика: каждый выполненный поиск (текст и/или жанр) пишем в
    # search_queries, чтобы потом можно было посчитать самые частые запросы.
    # В фоне: запись не влияет на ответ и не должна задерживать страницу
    store = _store()
    background(
        "Аналитика поиска", store.log_search, q, kind, genre_key or None, len(results)
    )

    heading = " / ".join(part for part in (q, genre["label"] if genre else "") if part)
    return render_template(
        "search.html",
        q=q,
        heading=heading,
        kind=kind,
        kinds=SEARCH_KINDS,
        results=results,
        error=error,
        notice=notice,
        source=source,
        lfm_mode=lfm_mode,
        genre=genre,
        genre_key=genre_key,
        genres=genres.GENRES,
    )


# ---------- трек ----------


@bp.route("/track/<mbid>")
def track(mbid):
    bad = _require_mbid(mbid)
    if bad:
        return bad
    tab = request.args.get("tab", "general")
    if tab not in TRACK_TABS:
        tab = "general"

    rec = mb.get_recording(mbid, with_release_credits=(tab != "general"))
    # Сохранение карточки в БД - в фоне: страница не ждёт сеть до Supabase
    background(
        "Сохранение трека",
        _store().upsert_track,
        rec,
        album_mbid=(rec.get("release") or {}).get("id"),
    )
    main_artist = rec["artists"][0]["name"] if rec["artists"] else None
    lfm, lfm_failed = None, False
    similar_tracks = []
    info = None
    if main_artist:
        article = rec.get("wiki_title")
        wiki_query = article or f'{rec["title"]} {main_artist}'
        res = parallel(
            {
                "info": ("Deezer: трек", deezer.track_info, (main_artist, rec["title"])),
                "similar": ("Deezer: похожие треки", deezer.similar_tracks, (main_artist, rec["title"])),
                "wiki": ("Википедия: песня", wiki.summary, (wiki_query, "песня", bool(article))),
            }
        )
        lfm = res["info"][0]
        lfm_failed = res["info"][1]
        similar_tracks = res["similar"][0] or []
        info = res["wiki"][0]
    user = current_user()
    return render_template(
        "track.html",
        rec=rec,
        lfm=lfm,
        lfm_failed=lfm_failed,
        similar_tracks=similar_tracks,
        info=info,
        tab=tab,
        tabs=TRACK_TABS,
        liked=bool(user) and _social().is_liked(user["id"], "track", mbid),
        comments=_social().comments("track", mbid),
        rating=_social().rating_summary("track", mbid),
        next_url=request.full_path,
    )


@bp.route("/album/<rg_id>")
def album(rg_id):
    """Страница альбома: обложка, данные, жанры, описание и треклист."""
    bad = _require_mbid(rg_id)
    if bad:
        return bad
    data = mb.get_album(rg_id)
    main_artist = data["artists"][0]["name"] if data["artists"] else ""
    # Статью берём именно об альбоме: заголовок из Wikidata (точный) или
    # поиск "<альбом> <исполнитель> альбом" с проверкой совпадения названия
    article = data.get("article")
    wiki_query = article or f'{data["title"]} {main_artist}'
    res = parallel(
        {
            "dz": ("Deezer: альбом", deezer.album_info, (main_artist, data["title"])),
            "wiki": ("Википедия: альбом", wiki.summary, (wiki_query, "альбом", bool(article))),
        }
    )
    dz = res["dz"][0]
    data["cover"] = (dz or {}).get("cover") or data.get("cover_url")
    data["label"] = (dz or {}).get("label")
    data["dz_genres"] = (dz or {}).get("genres") or []
    data["dz_duration"] = (dz or {}).get("duration")
    data["info"] = res["wiki"][0]
    return render_template("album.html", album=data)


@bp.route("/track/lookup")
def track_lookup():
    """Переход с Last.fm на MusicBrainz: сначала по mbid, иначе по исполнителю+названию."""
    artist = request.args.get("artist", "").strip()
    title = request.args.get("title", "").strip()
    mbid = request.args.get("mbid", "").strip()
    if mbid and MBID_RE.match(mbid):
        # MBID от Last.fm бывает устаревшим, поэтому сначала проверяем, что он живой
        rec, _ = safe("MusicBrainz: проверка записи", mb.get_recording, mbid)
        if rec:
            return redirect(url_for(".track", mbid=mbid))
    found, _ = safe("MusicBrainz: поиск записи", mb.find_recording, artist, title)
    if found:
        return redirect(url_for(".track", mbid=found))
    fallback_q = f"{artist} {title}".strip() or "?"
    return redirect(url_for(".search", q=fallback_q, type="track"))


# ---------- артист ----------


def _artist_page(mbid):
    """Все данные страницы артиста. Возвращает (page, from_cache).

    Кэш двухуровневый: сырые ответы внешних API кэшируются внутри сервисов,
    а здесь на 24 часа кэшируется уже собранная страница целиком, чтобы
    повторный заход вообще не трогал сеть.
    """
    key = f"page:artist:{mbid}:v7"
    page = _cache().get(key)
    if page is not None:
        return page, True

    # Карточка артиста - обязательная часть. MBNotFound пробрасываем дальше:
    # его превратит в страницу "Объект не найден" обработчик mb_not_found
    core, core_failed = safe(
        "MusicBrainz: артист", mb.get_artist_core, mbid, reraise=(mb.MBNotFound,)
    )
    if core_failed:
        return None, False

    # Остальные блоки необязательные: каждый может упасть сам по себе
    res = parallel(
        {
            "disco": ("MusicBrainz: дискография", mb.get_discography, (mbid,)),
            "info": ("Википедия: биография", wiki.summary, (core["name"], "группа музыкант")),
            "similar": ("Deezer: похожие артисты", deezer.similar_artists, (core["name"],)),
            "photo": ("Deezer: фото артиста", deezer.artist_info, (core["name"],)),
            "covers": ("Deezer: обложки альбомов", deezer.artist_albums, (core["name"],)),
            "top": ("Deezer: популярные треки", deezer.artist_top_tracks, (core["name"],)),
        }
    )
    page = {
        "artist": core,
        "disco": res["disco"][0],
        "info": res["info"][0],
        "similar": res["similar"][0] or [],
        "photo": res["photo"][0],
        "covers": res["covers"][0] or [],
        "top_tracks": res["top"][0] or [],
        "failed": {name: failed for name, (_, failed) in res.items()},
    }
    if page["disco"]:
        background("Индекс релизов", facts.index_releases, core, page["disco"])
    background("Сохранение артиста", _persist_artist_page, core, page["disco"])
    # Обложки Deezer не знают MBID: сопоставляем их с дискографией по названию,
    # чтобы клик по обложке вёл на внутреннюю страницу альбома, а не на Deezer
    page["covers"] = _attach_album_ids(page["covers"], page["disco"])
    # Полностью успешную страницу держим сутки. Если что-то необязательное
    # упало, кэшируем ненадолго: повторный заход не будет каждый раз
    # ждать внешние сервисы, но плашка "недоступен" не провисит сутки
    ttl = current_app.config["ARTIST_PAGE_TTL"]
    if any(page["failed"].values()):
        ttl = current_app.config["ARTIST_PARTIAL_TTL"]
    _cache().set(key, page, ttl)
    return page, False


def _attach_album_ids(covers, disco):
    """Сопоставляет обложки Deezer с альбомами MusicBrainz по названию.

    Возвращает обложки с добавленным rg_id (или None), чтобы шаблон вёл
    клик на внутреннюю страницу /album/<rg_id>, а не на внешний Deezer.
    """
    if not covers or not disco:
        return covers or []
    by_title = {}
    for a in (disco.get("albums") or []) + (disco.get("other_releases") or []):
        by_title[(a.get("title") or "").strip().lower()] = a.get("id")
    for c in covers:
        c["rg_id"] = by_title.get((c.get("title") or "").strip().lower())
    return covers


def _persist_artist_page(core, disco):
    """Сохраняет карточку артиста и его альбомы в структурированную БД
    (services/store.py), помимо технического кэша сырых ответов MusicBrainz.
    Любой сбой здесь не должен ронять страницу - только пишем в лог.
    """
    try:
        store = _store()
        store.upsert_artist(core)
        if disco:
            for album in disco.get("albums", []) + disco.get("other_releases", []):
                store.upsert_album(album, core["id"])
    except Exception:  # noqa: BLE001
        log.error("Не удалось сохранить артиста %s в БД", core.get("id"), exc_info=True)


@bp.route("/artist/<mbid>")
def artist(mbid):
    bad = _require_mbid(mbid)
    if bad:
        return bad
    page, from_cache = _artist_page(mbid)
    if page is None:
        return _error(
            503,
            "MusicBrainz",
            "Информация об исполнителе временно недоступна.",
            "MusicBrainz не ответил. Подробности в логе сервера.",
            retry=True,
        )
    user = current_user()
    return render_template(
        "artist.html",
        **page,
        from_cache=from_cache,
        liked=bool(user) and _social().is_liked(user["id"], "artist", mbid),
        comments=_social().comments("artist", mbid),
        rating=_social().rating_summary("artist", mbid),
        next_url=request.full_path,
    )


@bp.route("/artist/lookup")
def artist_lookup():
    """Переход с Last.fm на MusicBrainz: сначала по mbid, если он живой, иначе по имени."""
    name = request.args.get("name", "").strip()
    mbid = request.args.get("mbid", "").strip()
    if mbid and MBID_RE.match(mbid):
        exists, _ = safe("MusicBrainz: проверка артиста", mb.artist_exists, mbid)
        if exists:
            return redirect(url_for(".artist", mbid=mbid))
    if not name:
        return redirect(url_for(".index"))
    hit, _ = safe("MusicBrainz: поиск артиста", mb.find_artist_by_name, name)
    if hit:
        return redirect(url_for(".artist", mbid=hit["id"]))
    return redirect(url_for(".search", q=name, type="artist"))


@bp.route("/random")
def random_artist():
    """«Мне повезёт»: небольшое окно со случайными артистами и треками.

    Берём случайный жанр Deezer и случайных исполнителей/треки из него —
    то, чего пользователь ещё не открывал. Ссылки ведут на внутренние
    страницы (через lookup по имени), а не на внешние сервисы.
    """
    picks, failed = safe("Deezer: случайная подборка", deezer.random_picks, 8)
    if not picks or not (picks.get("artists") or picks.get("tracks")):
        return _error(
            200,
            "Мне повезёт",
            "Не удалось собрать подборку. Попробуйте ещё раз.",
            "Возможно, временно недоступен каталог. Обновите страницу.",
            kind="info",
        )
    return render_template("random.html", picks=picks)


# ---------- ошибки в виде системных окон ----------


def _error(code, title, message, details=None, retry=False, kind="error"):
    # Кнопка "Повтор" ведёт на тот же адрес, с которого пришла ошибка
    retry_url = request.full_path if retry else None
    return (
        render_template(
            "error.html",
            title=title,
            message=message,
            kind=kind,
            details=details,
            retry_url=retry_url,
        ),
        code,
    )


# app_errorhandler срабатывает для исключений из ЛЮБОГО роута приложения,
# поэтому в самих роутах не нужно оборачивать каждый вызов MusicBrainz в try.
# MBNotFound - подкласс MusicBrainzError, Flask выбирает самый точный обработчик


@bp.app_errorhandler(mb.MBNotFound)
def mb_not_found(exc):
    log.error("MusicBrainz 404 на %s: %s", request.path, exc, exc_info=exc)
    return _error(
        404,
        "Объект не найден",
        "MusicBrainz не знает такой записи.",
        "Возможно, её удалили или объединили с другой.",
    )


@bp.app_errorhandler(mb.MusicBrainzError)
def mb_error(exc):
    log.error("MusicBrainz упал на %s: %s", request.path, exc, exc_info=exc)
    return _error(
        502,
        "MusicBrainz",
        "Сервер MusicBrainz не отвечает. Повторите попытку позже.",
        str(exc),
        retry=True,
    )


@bp.app_errorhandler(404)
def not_found(_exc):
    return _error(
        404,
        "Ошибка",
        "Не удаётся найти страницу. Проверьте правильность адреса и повторите попытку.",
    )


@bp.app_errorhandler(500)
def server_error(exc):
    original = getattr(exc, "original_exception", exc)
    log.error("Необработанная ошибка на %s", request.path, exc_info=original)
    return _error(
        500,
        "Критическая ошибка",
        "Программа выполнила недопустимую операцию и будет закрыта.",
        "Если ошибка повторяется, обратитесь к разработчику.",
    )
