"""Регистрация и вход пользователей через Supabase Auth.

Пользователи (email + пароль) и их профиль живут в Supabase Auth (таблица
auth.users в PostgreSQL). Дополнительные поля профиля - отображаемое имя,
любимый жанр, "о себе" - храним в user_metadata пользователя: это не требует
отдельной таблицы и всегда доступно вместе с аккаунтом.

Приложение ходит в Supabase под service_role, поэтому:
- регистрация создаёт пользователя сразу подтверждённым (без писем);
- вход проверяется методом "password grant", сервер сам сверяет пароль;
- в браузер попадает только id и имя в подписанной cookie Flask,
  сами токены Supabase наружу не отдаём.
"""

import logging
import time

import requests
from flask import session

log = logging.getLogger(__name__)

SESSION_KEY = "user"


class AuthError(Exception):
    """Ошибка регистрации/входа с человеческим текстом для пользователя."""


class AuthService:
    def __init__(self, url, key):
        self.url = (url or "").rstrip("/")
        self.key = key

    @property
    def enabled(self):
        return bool(self.url and self.key)

    def _headers(self):
        return {
            "apikey": self.key,
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
        }

    # ---------- регистрация / вход ----------

    def sign_up(self, email, password, display_name):
        if not self.enabled:
            raise AuthError("Регистрация недоступна: не настроена база Supabase.")
        email = (email or "").strip().lower()
        password = password or ""
        display_name = (display_name or "").strip() or email.split("@")[0]
        self._validate(email, password)

        try:
            resp = requests.post(
                f"{self.url}/auth/v1/admin/users",
                headers=self._headers(),
                json={
                    "email": email,
                    "password": password,
                    "email_confirm": True,
                    "user_metadata": {"display_name": display_name},
                },
                timeout=15,
            )
        except requests.RequestException as exc:
            raise AuthError("Сервис регистрации недоступен. Попробуйте позже.") from exc

        if resp.status_code in (200, 201):
            user = resp.json()
            return {"id": user["id"], "email": email, "display_name": display_name}

        message = self._error_message(resp)
        if "already" in message.lower() or "registered" in message.lower() or resp.status_code == 422:
            raise AuthError("Пользователь с таким email уже зарегистрирован.")
        raise AuthError(message or "Не удалось зарегистрироваться.")

    def sign_in(self, email, password):
        if not self.enabled:
            raise AuthError("Вход недоступен: не настроена база Supabase.")
        email = (email or "").strip().lower()
        if not email or not password:
            raise AuthError("Введите email и пароль.")
        try:
            resp = requests.post(
                f"{self.url}/auth/v1/token",
                params={"grant_type": "password"},
                headers={"apikey": self.key, "Content-Type": "application/json"},
                json={"email": email, "password": password},
                timeout=15,
            )
        except requests.RequestException as exc:
            raise AuthError("Сервис входа недоступен. Попробуйте позже.") from exc

        if resp.status_code == 200:
            user = (resp.json() or {}).get("user") or {}
            meta = user.get("user_metadata") or {}
            return {
                "id": user.get("id"),
                "email": user.get("email", email),
                "display_name": meta.get("display_name") or email.split("@")[0],
            }
        raise AuthError("Неверный email или пароль.")

    def delete_user(self, user_id):
        """Удаление аккаунта (кнопка "Удалить профиль")."""
        if not self.enabled or not user_id:
            return
        try:
            requests.delete(
                f"{self.url}/auth/v1/admin/users/{user_id}",
                headers=self._headers(),
                timeout=15,
            )
        except requests.RequestException:
            log.error("Не удалось удалить пользователя %s", user_id, exc_info=True)

    # ---------- профиль (в user_metadata) ----------

    def get_profile(self, user_id):
        """Профиль пользователя (dict) или None."""
        if not self.enabled or not user_id:
            return None
        try:
            resp = requests.get(
                f"{self.url}/auth/v1/admin/users/{user_id}",
                headers=self._headers(),
                timeout=15,
            )
        except requests.RequestException:
            log.error("Профиль: не удалось прочитать %s", user_id, exc_info=True)
            return None
        if resp.status_code != 200:
            return None
        return _profile_from_user(resp.json())

    def update_profile(self, user_id, display_name=None, favorite_genre=None, bio=None):
        if not self.enabled or not user_id:
            raise AuthError("Профиль недоступен.")

        current = self.get_profile(user_id) or {}
        meta = {
            "display_name": (display_name if display_name is not None else current.get("display_name", "")).strip()
            or "Меломан",
            "favorite_genre": (favorite_genre if favorite_genre is not None else current.get("favorite_genre", "")).strip() or None,
            "bio": (bio if bio is not None else current.get("bio", "")).strip()[:500] or None,
        }
        try:
            resp = requests.put(
                f"{self.url}/auth/v1/admin/users/{user_id}",
                headers=self._headers(),
                json={"user_metadata": meta},
                timeout=15,
            )
        except requests.RequestException as exc:
            raise AuthError("Не удалось сохранить профиль. Попробуйте позже.") from exc
        if resp.status_code != 200:
            raise AuthError("Не удалось сохранить профиль.")
        return _profile_from_user(resp.json())

    # ---------- служебное ----------

    def _validate(self, email, password):
        if "@" not in email or "." not in email.split("@")[-1]:
            raise AuthError("Введите корректный email.")
        if len(password) < 6:
            raise AuthError("Пароль должен быть не короче 6 символов.")

    def _error_message(self, resp):
        try:
            data = resp.json()
        except ValueError:
            return ""
        return data.get("msg") or data.get("message") or data.get("error_description") or ""


def _profile_from_user(user):
    meta = user.get("user_metadata") or {}
    return {
        "id": user.get("id"),
        "email": user.get("email", ""),
        "display_name": meta.get("display_name") or (user.get("email", "").split("@")[0] or "Меломан"),
        "favorite_genre": meta.get("favorite_genre") or "",
        "bio": meta.get("bio") or "",
        "created_at": user.get("created_at"),
    }


# ---------- сессия ----------


def login_session(user):
    """Кладёт минимальные данные пользователя в подписанную cookie Flask."""
    session[SESSION_KEY] = {
        "id": user["id"],
        "email": user.get("email", ""),
        "display_name": user.get("display_name", ""),
    }


def logout_session():
    session.pop(SESSION_KEY, None)


def current_user():
    """Пользователь из сессии (dict) или None. Без обращения к базе."""
    return session.get(SESSION_KEY)
