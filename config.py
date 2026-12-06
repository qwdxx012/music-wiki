import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-change-me")

    # Публичный адрес сайта для canonical, robots.txt и sitemap.xml.
    # Пока своего домена нет, используем заглушку из задания.
    SITE_URL = os.getenv("SITE_URL", "https://example.com").rstrip("/")

    # MusicBrainz просит указывать в User-Agent имя приложения и контакт,
    # иначе может начать отвечать 403/503 на наши запросы
    MB_CONTACT = os.getenv("MB_CONTACT", "you@example.com")
    MB_USER_AGENT = f"MusicWiki/1.0 ( {MB_CONTACT} )"

    # Основной адрес API MusicBrainz. На части сетей (в т.ч. у провайдеров,
    # которые фильтруют TLS по имени musicbrainz.org) прямой хост недоступен,
    # хотя тот же сервер отвечает под другим именем. Поэтому адрес можно
    # переопределить через .env, не трогая код.
    MB_BASE_URL = os.getenv("MB_BASE_URL", "https://musicbrainz.org/ws/2").rstrip("/")
    # Запасные адреса (через запятую): если основной не отвечает по сети,
    # пробуем их по очереди. Пустое значение - только основной адрес.
    MB_FALLBACK_URLS = [
        url.strip().rstrip("/")
        for url in os.getenv("MB_FALLBACK_URLS", "").split(",")
        if url.strip()
    ]
    # Сколько раз повторять запрос при 429/503 ("сервер занят"), секунды
    MB_MAX_ATTEMPTS = int(os.getenv("MB_MAX_ATTEMPTS", 4))

    # Supabase: PostgreSQL-база проекта и REST API (PostgREST).
    # URL проекта и ключ service_role хранятся только в .env
    SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
    SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")
    # Сырые ответы MusicBrainz меняются редко, поэтому храним их неделю
    MB_CACHE_TTL = int(os.getenv("MB_CACHE_TTL", 7 * 24 * 3600))

    # Статика (CSS, JS, PNG) между запросами не меняется, поэтому браузер
    # может держать её в кэше час и не перекачивать при каждом переходе.
    # ASSET_VERSION сбрасывает этот кэш у клиентов после обновления сайта
    SEND_FILE_MAX_AGE_DEFAULT = int(os.getenv("STATIC_CACHE_SECONDS", 3600))
    ASSET_VERSION = os.getenv("ASSET_VERSION", "2026-12-06-7")

    # Таймаут на КАЖДЫЙ запрос к внешним API, секунды:
    # если сервис завис, страница не будет висеть вместе с ним
    HTTP_TIMEOUT = int(os.getenv("HTTP_TIMEOUT", 5))
    # Готовая страница артиста (MusicBrainz + Deezer + Википедия): 24 часа
    ARTIST_PAGE_TTL = int(os.getenv("ARTIST_PAGE_TTL", 24 * 3600))
    # Если необязательный блок не ответил, страницу кэшируем ненадолго:
    # повторные заходы быстрые, но сбойный сервис перепроверяется через минуты
    ARTIST_PARTIAL_TTL = int(os.getenv("ARTIST_PARTIAL_TTL", 10 * 60))

    # Регистрация и вход. Пользователи хранятся в Supabase Auth, профиль
    # (отображаемое имя, любимый жанр, аватар) - в таблице profiles.
    # Сессию держим в подписанной cookie Flask, токены Supabase не кладём
    # в браузер: сервер сам ходит в Supabase под service_role
    AUTH_ENABLED = os.getenv("AUTH_ENABLED", "1") not in ("0", "false", "False")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    # AudD (https://dashboard.audd.io), бесплатно 300 запросов
    AUDD_API_TOKEN = os.getenv("AUDD_API_TOKEN", "")
    # Распознавание идёт дольше обычного запроса, поэтому таймаут больше
    AUDD_TIMEOUT = int(os.getenv("AUDD_TIMEOUT", 30))
    AUDD_CACHE_TTL = int(os.getenv("AUDD_CACHE_TTL", 30 * 24 * 3600))
    # AudD не принимает файлы больше 10 МБ. Flask сам отклонит такой запрос
    # (ошибка 413) ещё до того, как мы потратим на него лимит AudD
    MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", 10))
    MAX_CONTENT_LENGTH = MAX_UPLOAD_MB * 1024 * 1024
