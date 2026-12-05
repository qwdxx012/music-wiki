"""Пользовательские данные: коллекции, оценки, комментарии, активность.

PostgREST не умеет выполнять DDL (создавать таблицы) через REST, а сервер
приложения ходит в Supabase именно так. Поэтому пользовательские данные
храним как JSON-документы в уже существующей таблице cache (jsonb value +
key + expires_at), но с очень большим сроком жизни - это фактически
долговременное хранилище, а не кэш ответов API.

Ключи:
- u:<uid>:likes    -> {"artists": [...], "tracks": [...]}
- u:<uid>:stats    -> {"likes": n, "comments": n}
- c:<kind>:<mbid>  -> {"comments": [ {uid, name, rating, text, at}, ... ]}
- feed:global      -> {"events": [ {uid, name, kind, action, id, title, at}, ... ]}
"""

import logging
import time

log = logging.getLogger(__name__)

# ~10 лет: документы пользователей не должны истекать как кэш API
FOREVER = 10 * 365 * 24 * 3600
FEED_LIMIT = 60


class SocialStore:
    def __init__(self, client=None):
        self.client = client

    @property
    def enabled(self):
        return bool(self.client)

    # ---------- низкоуровневые документы ----------

    def _get(self, key, default):
        if not self.client:
            return default
        try:
            rows = (
                self.client.table("cache")
                .select("value, expires_at")
                .eq("key", key)
                .limit(1)
                .execute()
                .data
            )
        except Exception:  # noqa: BLE001
            log.error("Соцданные: не удалось прочитать %s", key, exc_info=True)
            return default
        if not rows:
            return default
        value, expires_at = rows[0]["value"], rows[0]["expires_at"]
        if expires_at < time.time():
            return default
        return value if value is not None else default

    def _set(self, key, value):
        if not self.client:
            return
        try:
            self.client.table("cache").upsert(
                {"key": key, "value": value, "expires_at": time.time() + FOREVER},
                on_conflict="key",
            ).execute()
        except Exception:  # noqa: BLE001
            log.error("Соцданные: не удалось записать %s", key, exc_info=True)

    # ---------- коллекции (лайки) ----------

    def _likes_key(self, uid):
        return f"u:{uid}:likes"

    def likes(self, uid):
        doc = self._get(self._likes_key(uid), {}) or {}
        doc.setdefault("artists", [])
        doc.setdefault("tracks", [])
        return doc

    def is_liked(self, uid, kind, mbid):
        items = self.likes(uid).get("artists" if kind == "artist" else "tracks", [])
        return any(x.get("id") == mbid for x in items)

    def toggle_like(self, uid, kind, mbid, title, subtitle="", name=""):
        """Ставит/снимает лайк. Возвращает True, если теперь в коллекции."""
        doc = self.likes(uid)
        bucket = "artists" if kind == "artist" else "tracks"
        items = doc[bucket]
        existing = next((x for x in items if x.get("id") == mbid), None)
        if existing:
            items.remove(existing)
            liked = False
        else:
            items.insert(0, {"id": mbid, "title": title, "subtitle": subtitle, "at": _now()})
            liked = True
        doc[bucket] = items[:500]
        self._set(self._likes_key(uid), doc)
        if liked:
            self._bump(uid, "likes", 1)
            self._add_event(uid, name, kind, "like", mbid, title)
        else:
            self._bump(uid, "likes", -1)
        return liked

    # ---------- статистика активности ----------

    def _stats_key(self, uid):
        return f"u:{uid}:stats"

    def _bump(self, uid, field, delta):
        stats = self._get(self._stats_key(uid), {}) or {}
        stats[field] = max(0, int(stats.get(field, 0)) + delta)
        self._set(self._stats_key(uid), stats)

    def stats(self, uid):
        stats = self._get(self._stats_key(uid), {}) or {}
        return {
            "likes": int(stats.get("likes", 0)),
            "comments": int(stats.get("comments", 0)),
        }

    # ---------- оценки и комментарии к сущности ----------

    def _comments_key(self, kind, mbid):
        return f"c:{kind}:{mbid}"

    def comments(self, kind, mbid):
        doc = self._get(self._comments_key(kind, mbid), {}) or {}
        return doc.get("comments", []) or []

    def rating_summary(self, kind, mbid):
        items = [c for c in self.comments(kind, mbid) if c.get("rating")]
        if not items:
            return {"avg": 0, "count": 0}
        avg = round(sum(c["rating"] for c in items) / len(items), 1)
        return {"avg": avg, "count": len(items)}

    def add_comment(self, uid, name, kind, mbid, text, rating=None, title=""):
        """Добавляет или обновляет отзыв пользователя (один на сущность)."""
        key = self._comments_key(kind, mbid)
        doc = self._get(key, {}) or {}
        items = doc.get("comments", []) or []
        entry = {
            "uid": uid,
            "name": name,
            "rating": int(rating) if rating else None,
            "text": (text or "").strip()[:1000],
            "at": _now(),
        }
        # Один отзыв на пользователя: повторный - обновляет прежний
        existing = next((c for c in items if c.get("uid") == uid), None)
        if existing:
            existing.update(entry)
        else:
            items.insert(0, entry)
            self._bump(uid, "comments", 1)
            self._add_event(uid, name, kind, "review", mbid, title or "?", entry["rating"])
        doc["comments"] = items[:200]
        self._set(key, doc)

    def delete_comment(self, uid, kind, mbid):
        key = self._comments_key(kind, mbid)
        doc = self._get(key, {}) or {}
        items = doc.get("comments", []) or []
        kept = [c for c in items if c.get("uid") != uid]
        if len(kept) != len(items):
            doc["comments"] = kept
            self._set(key, doc)

    # ---------- лента активности ----------

    def _add_event(self, uid, name, kind, action, mbid, title, rating=None):
        """Пишет событие в общую ленту (последние FEED_LIMIT штук)."""
        if not self.client:
            return
        doc = self._get("feed:global", {}) or {}
        events = doc.get("events", []) or []
        events.insert(
            0,
            {
                "uid": uid,
                "name": name or "Меломан",
                "kind": kind,
                "action": action,
                "id": mbid,
                "title": title or "?",
                "rating": rating,
                "at": _now(),
            },
        )
        doc["events"] = events[:FEED_LIMIT]
        self._set("feed:global", doc)

    def feed(self, limit=15):
        """Последние события всех пользователей для ленты на главной."""
        doc = self._get("feed:global", {}) or {}
        return (doc.get("events") or [])[:limit]

    def activity(self, uid, limit=20):
        """Последние события одного пользователя (для публичного профиля)."""
        doc = self._get("feed:global", {}) or {}
        items = [e for e in (doc.get("events") or []) if e.get("uid") == uid]
        return items[:limit]


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
