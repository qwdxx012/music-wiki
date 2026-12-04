"""Key-value кэш в Supabase с временем жизни (TTL).

Зачем: MusicBrainz разрешает 1 запрос в секунду, у AudD всего 300 бесплатных
распознаваний. Всё, что уже скачали, храним в таблице cache, и повторное
открытие той же страницы не ходит в сеть.

Ошибки базы не роняют страницу: кэш просто считается пустым, а причина
пишется в лог.
"""

import logging
import random
import threading
import time

log = logging.getLogger(__name__)


class DiskCache:
    def __init__(self, client=None):
        self.client = client
        # Первый уровень - память процесса. Каждое чтение из Supabase идёт по
        # сети (~0.3 с), а при переходах по сайту кэш читается постоянно.
        # Горячие ключи (готовые страницы, сырые ответы API) держим в словаре
        # с тем же TTL и не ходим в базу на каждый запрос
        self._mem = {}
        self._lock = threading.Lock()
        # Ограничение размера: при переполнении чистим просроченное и старое
        self._mem_limit = 2000

    # ---------- память ----------

    def _mem_get(self, key):
        with self._lock:
            hit = self._mem.get(key)
            if not hit:
                return None
            expires_at, value = hit
            if expires_at < time.time():
                self._mem.pop(key, None)
                return None
            return value

    def _mem_set(self, key, value, expires_at):
        with self._lock:
            if len(self._mem) >= self._mem_limit:
                now = time.time()
                # Сначала выбрасываем просроченное, затем самое раннее по TTL
                for k in [k for k, (exp, _) in self._mem.items() if exp < now]:
                    self._mem.pop(k, None)
                if len(self._mem) >= self._mem_limit:
                    oldest = sorted(self._mem.items(), key=lambda kv: kv[1][0])
                    for k, _ in oldest[: self._mem_limit // 4]:
                        self._mem.pop(k, None)
            self._mem[key] = (expires_at, value)

    def _mem_delete(self, key):
        with self._lock:
            self._mem.pop(key, None)

    # ---------- публичное API ----------

    def get(self, key):
        """Значение по ключу или None, если его нет или срок жизни истёк."""
        hit = self._mem_get(key)
        if hit is not None:
            return hit
        if not self.client:
            return None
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
            log.error("Кэш: не удалось прочитать %s", key, exc_info=True)
            return None
        if not rows:
            return None
        value, expires_at = rows[0]["value"], rows[0]["expires_at"]
        # expires_at хранится как абсолютное время (секунды с 1970 года).
        # Просроченную запись удаляем сразу, чтобы таблица не пухла
        if expires_at < time.time():
            self.delete(key)
            return None
        # Живую запись из базы поднимаем в память, чтобы следующий запрос
        # той же страницы не ждал сеть
        self._mem_set(key, value, expires_at)
        return value

    def set(self, key, value, ttl):
        """Сохраняет value (любой JSON-совместимый объект) на ttl секунд."""
        expires_at = time.time() + ttl
        # В память кладём всегда: она полезна даже без Supabase
        self._mem_set(key, value, expires_at)
        if not self.client:
            return
        try:
            self.client.table("cache").upsert(
                {"key": key, "value": value, "expires_at": expires_at},
                on_conflict="key",
            ).execute()
        except Exception:  # noqa: BLE001
            log.error("Кэш: не удалось записать %s", key, exc_info=True)

    def delete(self, key):
        self._mem_delete(key)
        if not self.client:
            return
        try:
            self.client.table("cache").delete().eq("key", key).execute()
        except Exception:  # noqa: BLE001
            log.error("Кэш: не удалось удалить %s", key, exc_info=True)

    def random_key(self, *prefixes):
        """Случайный живой ключ, начинающийся с одного из префиксов (или None).

        На этом держится кнопка "Мне повезёт": артист выбирается из того,
        что уже лежит в кэше, без единого запроса в интернет.
        """
        if not self.client or not prefixes:
            return None
        now = time.time()
        keys = []
        # PostgREST в LIKE использует "*" как "любые символы"
        for prefix in prefixes:
            try:
                rows = (
                    self.client.table("cache")
                    .select("key")
                    .like("key", prefix + "*")
                    .gt("expires_at", now)
                    .execute()
                    .data
                )
            except Exception:  # noqa: BLE001
                log.error("Кэш: не удалось выбрать случайный ключ", exc_info=True)
                continue
            keys.extend(row["key"] for row in rows)
        return random.choice(keys) if keys else None
