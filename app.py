import logging
import random
from datetime import datetime

from flask import Flask, request
from supabase import create_client
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config
from routes.auth import bp as auth_bp
from routes.main import bp as main_bp
from routes.recognize import bp as recognize_bp
from routes.seo import bp as seo_bp
from routes.social import bp as social_bp
from services.auth import AuthService, current_user
from services.cache import DiskCache
from services.social import SocialStore
from services.store import WikiStore
from services.quotes import MUSIC_QUOTES

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    # nginx передает исходный домен и протокол в X-Forwarded-*.
    # Без ProxyFix Flask считает, что запрос пришел по HTTP на внутренний адрес
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    # Один клиент Supabase на всё приложение: и кэш, и предметная база
    # работают через него. Без ключей сайт всё равно открывается, но
    # данные не сохраняются - в лог попадает предупреждение
    supabase_url = app.config["SUPABASE_URL"]
    supabase_key = app.config["SUPABASE_KEY"]
    supabase = None
    if supabase_url and supabase_key:
        supabase = create_client(supabase_url, supabase_key)
    else:
        logging.getLogger(__name__).warning(
            "SUPABASE_URL и SUPABASE_KEY не заданы: база Supabase отключена"
        )
    app.extensions["supabase"] = supabase
    # Key-value кэш ответов внешних API
    app.extensions["disk_cache"] = DiskCache(supabase)
    # Структурированная база проекта (db/supabase_schema.sql)
    app.extensions["wiki_store"] = WikiStore(supabase)
    # Регистрация/вход: пользователи и профиль в Supabase Auth (user_metadata)
    app.extensions["auth"] = AuthService(supabase_url, supabase_key)
    # Коллекции, отзывы, рейтинги и достижения пользователей
    app.extensions["social"] = SocialStore(supabase)

    app.register_blueprint(main_bp)
    app.register_blueprint(recognize_bp)
    app.register_blueprint(seo_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(social_bp)

    @app.after_request
    def add_api_noindex(response):
        # JSON-ответы и адреса /api/ не должны попадать в поиск
        if request.path.startswith("/api/") or response.mimetype == "application/json":
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response

    @app.template_filter("num")
    def num_filter(value):
        """1234567 -> '1 234 567'"""
        try:
            return f"{int(value):,}".replace(",", " ")
        except (TypeError, ValueError):
            return value

    @app.context_processor
    def inject_globals():
        # Текущий пользователь из сессии (id + имя). Полный профиль читает
        # только страница профиля, чтобы не ходить в базу на каждый переход
        return {
            "now": datetime.now(),
            "site_url": app.config["SITE_URL"].rstrip("/"),
            "asset_v": app.config["ASSET_VERSION"],
            "auth_enabled": app.config["AUTH_ENABLED"],
            "current_user": current_user(),
            "audd_enabled": bool(app.config["AUDD_API_TOKEN"]),
            "max_upload_mb": app.config["MAX_UPLOAD_MB"],
            # Цитата для подсказки маскота: сервер кладёт одну случайную
            # (её видно даже без JS), а весь список отдаёт в JS, чтобы при
            # каждом наведении показывалась новая без перезагрузки страницы
            "mascot_quote": random.choice(MUSIC_QUOTES),
            "music_quotes": MUSIC_QUOTES,
        }

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
