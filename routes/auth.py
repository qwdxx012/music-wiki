"""Регистрация, вход, выход и страница профиля."""

import logging

from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from services import achievements, genres
from services.auth import AuthError, current_user, login_session, logout_session

bp = Blueprint("auth", __name__)
log = logging.getLogger(__name__)


def _service():
    return current_app.extensions["auth"]


def _next_url(default):
    # Куда вернуть пользователя после входа. Берём только локальные адреса,
    # чтобы нельзя было увести на чужой сайт через ?next=
    target = request.form.get("next") or request.args.get("next") or ""
    if target.startswith("/") and not target.startswith("//"):
        return target
    return default


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user():
        return redirect(url_for("auth.profile"))
    if not current_app.config["AUTH_ENABLED"]:
        flash("Регистрация временно отключена.")
        return redirect(url_for("main.index"))

    form = {"email": "", "display_name": ""}
    error = None
    if request.method == "POST":
        form["email"] = request.form.get("email", "").strip()
        form["display_name"] = request.form.get("display_name", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("password2", "")
        if password != confirm:
            error = "Пароли не совпадают."
        else:
            try:
                user = _service().sign_up(form["email"], password, form["display_name"])
            except AuthError as exc:
                error = str(exc)
            else:
                login_session(user)
                flash(f"Добро пожаловать, {user['display_name']}!")
                return redirect(_next_url(url_for("auth.profile")))

    return render_template(
        "auth_form.html",
        mode="register",
        form=form,
        error=error,
        genres=genres.GENRES,
        next=_next_url(""),
    )


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(url_for("auth.profile"))

    form = {"email": ""}
    error = None
    if request.method == "POST":
        form["email"] = request.form.get("email", "").strip()
        try:
            user = _service().sign_in(form["email"], request.form.get("password", ""))
        except AuthError as exc:
            error = str(exc)
        else:
            login_session(user)
            flash(f"С возвращением, {user['display_name']}!")
            return redirect(_next_url(url_for("auth.profile")))

    return render_template(
        "auth_form.html",
        mode="login",
        form=form,
        error=error,
        genres=genres.GENRES,
        next=_next_url(""),
    )


@bp.route("/logout", methods=["POST", "GET"])
def logout():
    logout_session()
    flash("Вы вышли из аккаунта.")
    return redirect(url_for("main.index"))


@bp.route("/profile", methods=["GET", "POST"])
def profile():
    user = current_user()
    if not user:
        return redirect(url_for("auth.login", next=url_for("auth.profile")))

    service = _service()
    error = None
    if request.method == "POST":
        action = request.form.get("action", "save")
        if action == "delete":
            service.delete_user(user["id"])
            logout_session()
            flash("Профиль удалён. До свидания!")
            return redirect(url_for("main.index"))
        try:
            service.update_profile(
                user["id"],
                display_name=request.form.get("display_name", ""),
                favorite_genre=request.form.get("favorite_genre", ""),
                bio=request.form.get("bio", ""),
            )
        except AuthError as exc:
            error = str(exc)
        else:
            # Обновляем и имя в сессии, чтобы оно сразу сменилось в шапке
            session["user"]["display_name"] = (
                request.form.get("display_name", "").strip() or user["display_name"]
            )
            flash("Профиль сохранён.")
            return redirect(url_for("auth.profile"))

    profile = service.get_profile(user["id"]) or {
        "id": user["id"],
        "email": user.get("email", ""),
        "display_name": user.get("display_name", "Меломан"),
        "favorite_genre": "",
        "bio": "",
        "created_at": None,
    }
    social = current_app.extensions["social"]
    likes = social.likes(user["id"])
    stats = social.stats(user["id"])
    return render_template(
        "profile.html",
        profile=profile,
        error=error,
        genres=genres.GENRES,
        likes=likes,
        achievements=achievements.achievements(stats),
    )


@bp.route("/u/<uid>")
def public_profile(uid):
    """Публичный профиль: имя, уровень, коллекция и лента активности."""
    service = _service()
    profile = service.get_profile(uid)
    if not profile:
        return (
            render_template(
                "error.html",
                title="Профиль не найден",
                message="Такого пользователя нет или профиль удалён.",
                kind="error",
            ),
            404,
        )
    social = current_app.extensions["social"]
    likes = social.likes(uid)
    stats = social.stats(uid)
    return render_template(
        "public_profile.html",
        profile=profile,
        likes=likes,
        achievements=achievements.achievements(stats),
        activity=social.activity(uid),
        genres=genres.GENRES,
        is_me=bool(current_user()) and current_user()["id"] == uid,
    )
