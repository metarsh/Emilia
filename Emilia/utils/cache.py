import asyncio
import hashlib
import inspect
import logging
import random
import time
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from functools import wraps
from json import JSONDecodeError

from redis.exceptions import RedisError

from Emilia.config import Config
from Emilia.utils import performance
from Emilia.utils.json_codec import decode_json, encode_json

LOGGER = logging.getLogger(__name__)


class _Invalidations:
    """One reserved Pub/Sub socket per Redis client, regardless of cache count."""

    listeners = {}

    def __init__(self, client):
        self.client = client
        self.channels = {}
        self.connected = False
        self.unavailable = False
        self.task = asyncio.create_task(self.listen(), name="cache:invalidations")

    @classmethod
    def attach(cls, cache):
        client = cache._redis
        if client not in cls.listeners:
            cls.listeners[client] = cls(client)
        listener = cls.listeners[client]
        listener.channels.setdefault(cache._channel_name, set()).add(cache)
        cache._coherent = listener.connected

    @classmethod
    async def detach(cls, cache):
        listener = cls.listeners[cache._redis]
        caches = listener.channels[cache._channel_name]
        caches.remove(cache)
        cache._coherent = False
        if not caches:
            del listener.channels[cache._channel_name]
        if not listener.channels:
            del cls.listeners[cache._redis]
            listener.task.cancel()
            await asyncio.gather(listener.task, return_exceptions=True)

    def reset(self, connected):
        self.connected = connected
        for caches in self.channels.values():
            for cache in caches:
                cache._invalidate_all()
                cache._coherent = connected

    def dispatch(self, message):
        if message["type"] == "psubscribe":
            # Redis also acknowledges automatic resubscriptions after reconnect.
            self.reset(True)
        elif message["type"] == "pmessage":
            channel = message["channel"]
            if isinstance(channel, bytes):
                channel = channel.decode(errors="replace")
            for cache in self.channels.get(channel, ()):
                cache._receive_invalidation(message["data"])

    async def listen(self):
        delay = 1
        prefix = Config.CACHE_NAMESPACE.strip(":")
        pattern = f"cache_inv:{prefix}:*" if prefix else "cache_inv:*"
        while True:
            try:
                async with self.client.pubsub() as pubsub:
                    await pubsub.psubscribe(pattern)
                    async with asyncio.timeout(5):
                        while not self.connected:
                            if message := await pubsub.get_message(timeout=1):
                                self.dispatch(message)
                    if self.unavailable:
                        LOGGER.info("Redis cache invalidation recovered")
                    self.unavailable = False
                    delay = 1
                    while True:
                        if message := await pubsub.get_message(timeout=1):
                            self.dispatch(message)
            except (RedisError, TimeoutError, OSError) as error:
                if not self.unavailable:
                    LOGGER.warning(
                        "Redis cache invalidation disconnected (%s)", type(error).__name__
                    )
                self.unavailable = True
            finally:
                self.reset(False)
            await asyncio.sleep(delay * random.uniform(0.8, 1.2))
            delay = min(delay * 2, 30)


class SimpleCache:
    _instances = []

    def __init__(
        self,
        default_ttl=300,
        namespace="cache",
        max_l1_entries=None,
        *,
        redis_client=None,
    ):
        self._l1_cache = OrderedDict()
        self._max_l1 = Config.CACHE_MAX_L1_ENTRIES if max_l1_entries is None else max_l1_entries
        if not isinstance(self._max_l1, int) or isinstance(self._max_l1, bool) or self._max_l1 < 1:
            raise ValueError("The L1 cache bound must be a positive integer")
        self._default_ttl = default_ttl
        self._redis = redis_client
        self._coherent = False
        prefix = Config.CACHE_NAMESPACE.strip(":")
        self._namespace = f"{prefix}:{namespace}" if prefix else namespace
        self._instance_id = uuid.uuid4().hex
        self._channel_name = f"cache_inv:{self._namespace}"
        self._running = False
        self._inflight = {}
        self._invalidated = set()
        self._key_locks = {}
        self._epoch = 0
        self._start_lock = asyncio.Lock()
        SimpleCache._instances.append(self)

    def _rkey(self, key):
        return f"{self._namespace}:{key}"

    @asynccontextmanager
    async def _mutation_lock(self, key):
        entry = self._key_locks.setdefault(key, [asyncio.Lock(), 0])
        entry[1] += 1
        try:
            async with entry[0]:
                yield
        finally:
            entry[1] -= 1
            if not entry[1]:
                self._key_locks.pop(key, None)

    def _invalidate_all(self):
        self._epoch += 1
        self._l1_cache.clear()
        self._invalidated.update(self._inflight)

    async def start(self):
        async with self._start_lock:
            if self._running:
                return
            if self._redis is None:
                from Emilia.application import redis_client

                self._redis = redis_client
            self._running = True
            _Invalidations.attach(self)

    async def _ensure_running(self):
        if not self._running:
            await self.start()

    async def stop(self):
        if self._running:
            self._running = False
            await _Invalidations.detach(self)
        pending = list(self._inflight.values())
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._invalidate_all()
        # The application's lifecycle owns and closes the shared Redis pool.

    def _is_expired(self, entry):
        return time.monotonic() >= entry["expires"]

    def _store_l1(self, key, value, expires):
        self._l1_cache[key] = {"value": value, "expires": expires}
        self._l1_cache.move_to_end(key)
        while len(self._l1_cache) > self._max_l1:
            self._l1_cache.popitem(last=False)

    def _invalidate(self, key):
        self._epoch += 1
        self._l1_cache.pop(key, None)
        if key in self._inflight:
            self._invalidated.add(key)

    async def lookup(self, key):
        """Return (found, value), including cached None and empty results."""
        await self._ensure_running()
        key = str(key)
        entry = self._l1_cache.get(key) if self._coherent else None
        if entry is not None:
            if not self._is_expired(entry):
                self._l1_cache.move_to_end(key)
                performance.count(f"cache:{self._namespace}:local")
                return True, entry["value"]
            del self._l1_cache[key]
        for _ in range(2):
            started = time.monotonic()
            epoch = self._epoch
            pipe = self._redis.pipeline(transaction=True)
            pipe.get(self._rkey(key))
            pipe.pttl(self._rkey(key))
            raw, remaining = await pipe.execute()
            if epoch != self._epoch:
                continue
            if raw is not None and remaining != -2:
                try:
                    value = decode_json(raw)
                except JSONDecodeError:
                    LOGGER.warning("Invalid cached JSON: %s", self._namespace)
                    break
                ttl = self._default_ttl if remaining == -1 else remaining / 1000
                if ttl > 0:
                    if self._coherent:
                        self._store_l1(key, value, started + min(ttl, self._default_ttl))
                    performance.count(f"cache:{self._namespace}:redis")
                    return True, value
            return False, None
        return False, None

    async def get(self, key):
        _, value = await self.lookup(key)
        return value

    async def set(self, key, value, ttl=None):
        await self._ensure_running()
        key = str(key)
        self._invalidate(key)
        async with self._mutation_lock(key):
            self._invalidate(key)
            await self._set(key, value, ttl)

    async def _set(self, key, value, ttl=None):
        ttl = self._default_ttl if ttl is None else ttl
        if ttl <= 0:
            await self._delete_redis(key)
            return
        encoded = encode_json(value)
        milliseconds = max(1, int(ttl * 1000))
        started = time.monotonic()
        epoch = self._epoch
        pipe = self._redis.pipeline(transaction=True)
        pipe.set(self._rkey(key), encoded, px=milliseconds)
        pipe.publish(self._channel_name, encode_json({"i": self._instance_id, "k": key}))
        await pipe.execute()
        if self._coherent and epoch == self._epoch:
            self._store_l1(key, value, started + milliseconds / 1000)

    async def delete(self, key):
        await self._ensure_running()
        key = str(key)
        self._invalidate(key)
        async with self._mutation_lock(key):
            self._invalidate(key)
            await self._delete_redis(key)

    async def invalidate_after_write(self, key):
        """An authoritative database mutation has already committed."""
        try:
            await self.delete(key)
        except (RedisError, TimeoutError, OSError) as error:
            self._invalidate(str(key))
            LOGGER.warning(
                "Cache invalidation unavailable for %s (%s)", self._namespace, type(error).__name__
            )

    async def _delete_redis(self, key):
        pipe = self._redis.pipeline(transaction=True)
        pipe.delete(self._rkey(key))
        pipe.publish(self._channel_name, encode_json({"i": self._instance_id, "k": key}))
        await pipe.execute()
        self._invalidate(key)

    async def clear(self):
        await self._ensure_running()
        self._invalidate_all()
        batch = []
        async for key in self._redis.scan_iter(match=f"{self._namespace}:*", count=500):
            batch.append(key)
            if len(batch) >= 500:
                await self._redis.unlink(*batch)
                batch.clear()
        if batch:
            await self._redis.unlink(*batch)
        await self._redis.publish(
            self._channel_name, encode_json({"i": self._instance_id, "k": "__ALL__"})
        )
        self._invalidate_all()

    def _receive_invalidation(self, data):
        try:
            payload = decode_json(data)
        except (JSONDecodeError, KeyError, TypeError):
            return
        if not isinstance(payload, dict) or payload.get("i") == self._instance_id:
            return
        key = payload.get("k")
        if key == "__ALL__":
            self._invalidate_all()
        elif isinstance(key, str):
            self._invalidate(key)

    def cleanup_expired(self):
        for key in list(self._l1_cache):
            if self._is_expired(self._l1_cache[key]):
                self._l1_cache.pop(key, None)

    async def get_or_load(self, key, loader, ttl=None):
        key = str(key)
        try:
            await self._ensure_running()
            if _Invalidations.listeners[self._redis].unavailable:
                found = False
            else:
                found, value = await self.lookup(key)
        except (RedisError, TimeoutError, OSError) as error:
            self._invalidate_all()
            LOGGER.debug(
                "Cache read unavailable for %s (%s)", self._namespace, type(error).__name__
            )
            found = False
        if found:
            return value
        task = self._inflight.get(key)
        if task is None:
            if len(self._inflight) >= self._max_l1:
                return await loader()

            async def load():
                performance.count(f"cache:{self._namespace}:loader")
                result = await loader()
                async with self._mutation_lock(key):
                    if self._coherent and key not in self._invalidated:
                        try:
                            await self._set(key, result, ttl)
                        except (RedisError, TimeoutError, OSError) as error:
                            # The authoritative read succeeded. A failed cache fill must not lose it.
                            self._invalidate(key)
                            LOGGER.debug(
                                "Cache fill unavailable for %s (%s)",
                                self._namespace,
                                type(error).__name__,
                            )
                            return result
                        if key in self._invalidated:
                            # An event received during the Redis write means
                            # the loader raced a database mutation elsewhere.
                            self._l1_cache.pop(key, None)
                            await self._delete_redis(key)
                return result

            task = asyncio.create_task(load(), name=f"cache_load:{self._namespace}")
            self._inflight[key] = task

            def done(completed):
                if self._inflight.get(key) is completed:
                    self._inflight.pop(key, None)
                    self._invalidated.discard(key)
                if not completed.cancelled():
                    completed.exception()

            task.add_done_callback(done)
        return await asyncio.shield(task)


locks_cache = SimpleCache(120, "locks")
admin_cache = SimpleCache(300, "admin")
blocklist_cache = SimpleCache(180, "blocklist")
linked_chat_cache = SimpleCache(900, "linked_chat")
anonymous_admin_cache = SimpleCache(300, "anon_admin")
approvals_cache = SimpleCache(180, "approvals")
playmenu_cache = SimpleCache(300, "playmenu")
autoplay_cache = SimpleCache(300, "autoplay")


def cached_db_call(cache_instance, ttl=None):
    def decorator(func):
        signature = inspect.signature(func)

        def cache_key(*args, **kwargs):
            arguments = signature.bind(*args, **kwargs)
            arguments.apply_defaults()
            identity = [func.__module__, func.__qualname__, arguments.arguments]
            return hashlib.sha256(
                encode_json(identity, sort_keys=True, default=repr).encode()
            ).hexdigest()

        @wraps(func)
        async def wrapper(*args, **kwargs):
            return await cache_instance.get_or_load(
                cache_key(*args, **kwargs), lambda: func(*args, **kwargs), ttl
            )

        async def invalidate(*args, **kwargs):
            await cache_instance.delete(cache_key(*args, **kwargs))

        wrapper.cache_key = cache_key
        wrapper.invalidate = invalidate
        return wrapper

    return decorator


async def start_cache_cleanup():
    while True:
        for cache in list(SimpleCache._instances):
            if not cache._running:
                await cache.start()
            cache.cleanup_expired()
        await asyncio.sleep(60)
