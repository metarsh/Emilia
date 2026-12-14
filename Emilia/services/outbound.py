import asyncio
import logging
import math
import secrets
from contextlib import asynccontextmanager

from pyrogram.errors import FloodWait
from redis.exceptions import RedisError

from Emilia.application import redis_client
from Emilia.config import Config
from Emilia.utils import performance
from Emilia.utils.client_context import bot_id

LOGGER = logging.getLogger(__name__)

# Acquire both limits together so a wait for one never spends a slot in the other.
_ADMIT = """
local remaining = redis.call('PTTL', KEYS[2])
if remaining > 0 then return remaining end
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - 1000)
if redis.call('ZCARD', KEYS[1]) >= 24 then
    local first = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
    return math.max(1, tonumber(first[2]) + 1000 - now)
end
redis.call('ZADD', KEYS[1], now, ARGV[1])
redis.call('PEXPIRE', KEYS[1], 1000)
redis.call('SET', KEYS[2], '1', 'PX', ARGV[2])
return 0
"""


class OutboundBusy(Exception):
    def __init__(self, seconds):
        self.value = max(1, math.ceil(seconds))
        super().__init__(f"Automatic send deferred for {self.value}s")


@asynccontextmanager
async def delivery_slot(identity, chat_id, source, *, max_wait=4):
    bucket = f"{Config.CACHE_NAMESPACE}:auto:{{{identity}}}"
    chat = f"{bucket}:{chat_id}"
    deadline = asyncio.get_running_loop().time() + max_wait
    script = redis_client.register_script(_ADMIT)
    while True:
        try:
            delay = await script(
                keys=[bucket, chat], args=[secrets.token_hex(10), 3200 if chat_id < 0 else 1100]
            )
        except (RedisError, OSError) as error:
            performance.count(f"outbound:{source}:admission_unavailable")
            raise OutboundBusy(5) from error
        if not delay:
            break
        if asyncio.get_running_loop().time() + delay / 1000 > deadline:
            performance.count(f"outbound:{source}:deferred")
            raise OutboundBusy(delay / 1000)
        await asyncio.sleep(delay / 1000)
    try:
        yield
    except FloodWait as error:
        performance.count(f"outbound:{source}:flood")
        # Never shorten an existing reservation, even for a one-second flood wait.
        try:
            await redis_client.set(
                chat, "1", px=max(3200 if chat_id < 0 else 1100, int(error.value) * 1000)
            )
        except (RedisError, OSError):
            LOGGER.warning("Could not persist Telegram cooldown for %s", source)
        raise
    else:
        performance.count(f"outbound:{source}:sent")


async def automatic_send(client, chat_id, source, send, *args, **kwargs):
    """Skip stale notifications instead of building up unbounded work during a burst."""
    try:
        async with delivery_slot(bot_id(client), chat_id, source):
            return await send(*args, **kwargs)
    except (OutboundBusy, FloodWait) as error:
        performance.count(f"outbound:{source}:skipped")
        LOGGER.info("Skipped %s notification during %ss cooldown", source, error.value)
        return None
