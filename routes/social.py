"""Коллекции, оценки и отзывы: действия зарегистрированных пользователей."""

from flask import Blueprint, current_app, flash, redirect, request, url_for

from services.auth import current_user

bp = Blueprint("social", __name__)

MBID_RE = None  # валидацию MBID делает main через _require_mbid; здесь доверяем форме


def _social():
    return current_app.extensions["social"]


def _back(default):
    # Возвращаемся туда, откуда пришёл запрос (страница артиста/трека)
    target = request.form.get("next") or request.args.get("next") or ""
    if target.startswith("/") and not target.startswith("//"):
        return redirect(target)
    return redirect(default)


@bp.route("/like", methods=["POST"])
def like():
    user = current_user()
    if not user:
        flash("Войдите, чтобы добавлять в коллекцию.")
        return redirect(url_for("auth.login", next=request.form.get("next", "/")))
    kind = request.form.get("kind", "artist")
    mbid = request.form.get("mbid", "").strip()
    title = request.form.get("title", "").strip() or "?"
    subtitle = request.form.get("subtitle", "").strip()
    if kind not in ("artist", "track") or not mbid:
        flash("Не удалось определить объект.")
        return _back(url_for("main.index"))
    liked = _social().toggle_like(
        user["id"], kind, mbid, title, subtitle, name=user["display_name"]
    )
    flash("Добавлено в коллекцию." if liked else "Удалено из коллекции.")
    return _back(url_for("main.index"))


@bp.route("/comment", methods=["POST"])
def comment():
    user = current_user()
    if not user:
        flash("Войдите, чтобы оставить отзыв.")
        return redirect(url_for("auth.login", next=request.form.get("next", "/")))
    kind = request.form.get("kind", "artist")
    mbid = request.form.get("mbid", "").strip()
    text = request.form.get("text", "").strip()
    rating = request.form.get("rating", "").strip()
    title = request.form.get("title", "").strip()
    if kind not in ("artist", "track") or not mbid or not (text or rating):
        flash("Напишите отзыв или поставьте оценку.")
        return _back(url_for("main.index"))
    _social().add_comment(
        user["id"], user["display_name"], kind, mbid, text, rating or None, title=title
    )
    flash("Спасибо за отзыв!")
    return _back(url_for("main.index"))


@bp.route("/comment/delete", methods=["POST"])
def comment_delete():
    user = current_user()
    if not user:
        return redirect(url_for("auth.login"))
    kind = request.form.get("kind", "artist")
    mbid = request.form.get("mbid", "").strip()
    if kind in ("artist", "track") and mbid:
        _social().delete_comment(user["id"], kind, mbid)
        flash("Отзыв удалён.")
    return _back(url_for("main.index"))
