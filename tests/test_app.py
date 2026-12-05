import re


def test_index_page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.content_type


def test_about_page(client):
    response = client.get("/about")
    assert response.status_code == 200


def test_unknown_page_returns_404(client):
    response = client.get("/no-such-page")
    assert response.status_code == 404


def test_invalid_mbid_returns_404(client):
    # Неверный идентификатор отсекается без запроса к MusicBrainz
    response = client.get("/artist/not-a-mbid")
    assert response.status_code == 404


def test_empty_search_redirects_to_index(client):
    response = client.get("/search?q=")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/")


def test_num_filter(app):
    assert app.jinja_env.filters["num"](1000) == "1 000"
    num = app.jinja_env.filters["num"]
    assert num(1234567) == "1 234 567"
    assert num("abc") == "abc"


def test_recognize_page_opens(client):
    response = client.get("/recognize")
    assert response.status_code in (200, 302)


def test_about_page_is_html(client):
    response = client.get("/about")
    assert "text/html" in response.content_type


def test_health_api(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok", "service": "music-wiki"}
    assert response.headers["X-Robots-Tag"] == "noindex, nofollow"


def test_index_has_base_seo_tags(client):
    html = client.get("/").get_data(as_text=True)
    assert '<html lang="ru">' in html
    assert '<meta charset="utf-8">' in html
    assert '<meta name="viewport"' in html
    assert "<title>" in html
    assert '<meta name="description"' in html
    assert '<link rel="canonical"' in html
    assert '<meta property="og:title"' in html


def test_index_has_one_h1(client):
    html = client.get("/").get_data(as_text=True)
    assert len(re.findall(r"<h1\b", html)) == 1


def test_about_has_one_h1(client):
    html = client.get("/about").get_data(as_text=True)
    assert len(re.findall(r"<h1\b", html)) == 1
    assert "О проекте Music Wiki" in html


def test_robots_txt(client):
    response = client.get("/robots.txt")
    assert response.status_code == 200
    assert "text/plain" in response.content_type
    text = response.get_data(as_text=True)
    assert "User-agent: *" in text
    assert "Disallow: /search" in text
    assert "Sitemap: https://example.com/sitemap.xml" in text


def test_sitemap_xml(client):
    response = client.get("/sitemap.xml")
    assert response.status_code == 200
    assert "application/xml" in response.content_type
    text = response.get_data(as_text=True)
    assert "<urlset" in text
    assert "<loc>https://example.com/</loc>" in text
    assert "<loc>https://example.com/about</loc>" in text


def test_sitemap_adds_artist_and_track_from_db(app, client):
    store = app.extensions["wiki_store"]
    artist_id = "11111111-1111-1111-1111-111111111111"
    track_id = "22222222-2222-2222-2222-222222222222"
    store.upsert_artist({"id": artist_id, "name": "Test Artist"})
    store.upsert_track({"id": track_id, "title": "Test Track"})

    text = client.get("/sitemap.xml").get_data(as_text=True)
    assert f"https://example.com/artist/{artist_id}" in text
    assert f"https://example.com/track/{track_id}" in text


def test_search_results_have_noindex(client, monkeypatch):
    from routes import main as main_routes

    monkeypatch.setattr(main_routes.mb, "search_recordings", lambda *args, **kwargs: [])
    response = client.get("/search?q=test")
    assert response.status_code == 200
    assert '<meta name="robots" content="noindex, nofollow">' in response.get_data(as_text=True)


def test_error_page_has_noindex(client):
    html = client.get("/no-such-page").get_data(as_text=True)
    assert '<meta name="robots" content="noindex, nofollow">' in html
    assert len(re.findall(r"<h1\b", html)) == 1


def test_recognize_json_has_x_robots_tag(client):
    response = client.post("/recognize", headers={"X-Requested-With": "fetch"})
    assert response.status_code == 400
    assert response.headers["X-Robots-Tag"] == "noindex, nofollow"


def test_recognize_dialog_has_noindex(client):
    response = client.post("/recognize")
    assert response.status_code == 400
    assert '<meta name="robots" content="noindex, nofollow">' in response.get_data(as_text=True)


def test_footer_status_bar_removed(client):
    # По просьбе заказчика нижняя строка "Данные/Иконки" убрана
    html = client.get("/").get_data(as_text=True)
    assert "Данные: MusicBrainz" not in html
    assert "Иконки:" not in html


def test_about_has_no_external_api_block(client):
    # Блок "Внешние API" из страницы "О проекте" убран
    html = client.get("/about").get_data(as_text=True)
    assert "Внешние API" not in html


def test_auth_routes_present(app):
    # Регистрация/вход/профиль зарегистрированы в приложении
    rules = {r.rule for r in app.url_map.iter_rules()}
    assert "/register" in rules
    assert "/login" in rules
    assert "/logout" in rules
    assert "/profile" in rules


def test_register_page_disabled_when_auth_off(client):
    # В тестах AUTH_ENABLED=False: регистрация мягко отключается
    response = client.get("/register", follow_redirects=True)
    assert response.status_code == 200
    assert "Регистрация временно отключена" in response.get_data(as_text=True)


def test_profile_requires_login(client):
    response = client.get("/profile")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_index_status_bar_has_no_tops_line(client):
    html = client.get("/").get_data(as_text=True)
    assert "Топы: Last.fm" not in html
    assert "фильтры: MusicBrainz" not in html


def test_wiki_blocks_skip_service_sections():
    from services.wiki import _blocks
    raw = (
        "Первый абзац про группу.\n\n"
        "== История ==\n\n"
        "Группа основана в 1985 году.\n\n"
        "== Примечания ==\n\n"
        "1. Источник"
    )
    blocks = _blocks(raw)
    texts = " ".join(b["text"] for b in blocks)
    assert blocks[0] == {"type": "p", "text": "Первый абзац про группу."}
    # Маркеры "==" сняты, заголовок раздела - отдельный блок
    assert {"type": "h", "text": "История"} in blocks
    # Служебный раздел "Примечания" и его текст отброшены
    assert "Источник" not in texts
    assert all(b["text"] != "Примечания" for b in blocks)
    # В тексте не осталось вики-маркеров
    assert "==" not in texts


def test_achievements_levels():
    from services.achievements import achievements
    a = achievements({"likes": 0, "comments": 0})
    assert a["level"] == "Новичок"
    assert a["badges"] == []
    assert a["next"]["title"] == "Слушатель"
    b = achievements({"likes": 10, "comments": 5})
    assert b["level"] == "Знаток"
    titles = {x["title"] for x in b["badges"]}
    assert "Коллекционер" in titles and "Критик" in titles


def test_social_routes_present(app):
    rules = {r.rule for r in app.url_map.iter_rules()}
    assert "/like" in rules
    assert "/comment" in rules
    assert "/comment/delete" in rules


def test_like_requires_login(client):
    response = client.post("/like", data={"kind": "artist", "mbid": "x"})
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_comment_requires_login(client):
    response = client.post("/comment", data={"kind": "track", "mbid": "x", "text": "ok"})
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_wiki_split_long_paragraphs():
    from services.wiki import _split_long, MAX_PARA
    # Много предложений подряд -> несколько частей, каждая не длиннее MAX_PARA
    text = " ".join(f"Это довольно длинное предложение номер {i} про музыку и группы." for i in range(30))
    assert len(text) > MAX_PARA * 2
    parts = _split_long(text)
    assert len(parts) > 1
    assert all(len(p) <= MAX_PARA for p in parts)
    # Короткий абзац не трогаем
    assert _split_long("Короткий абзац.") == ["Короткий абзац."]


def test_public_profile_route_present(app):
    rules = {r.rule for r in app.url_map.iter_rules()}
    assert "/u/<uid>" in rules


def test_public_profile_unknown_user_404(client):
    # Без Supabase Auth профиль не находится -> 404
    response = client.get("/u/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404


def test_index_shows_feed_section(client):
    html = client.get("/").get_data(as_text=True)
    assert "Что нового на сайте" in html


def test_social_feed_and_activity_methods():
    from services.social import SocialStore
    # Без клиента методы возвращают пустые значения, но не падают
    s = SocialStore(None)
    assert s.feed() == []
    assert s.activity("x") == []
