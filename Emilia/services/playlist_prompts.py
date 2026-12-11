from Emilia.application import redis_client
from Emilia.config import Config
from Emilia.utils import cb_token
from Emilia.utils.json_codec import decode_json, encode_json

_PENDING_TTL = 300  # a prompt the user ignored shouldn't capture their next
# unrelated message ten minutes later


def _pending_key(user_id: int) -> str:
    return f"{Config.CACHE_NAMESPACE}:music:{Config.BOT_ID}:pl_pending:{user_id}"


async def _set_pending(user_id: int, action: str, pid: str = "") -> None:
    await redis_client.setex(
        _pending_key(user_id),
        _PENDING_TTL,
        encode_json({"action": action, "pid": pid}),
    )


async def _get_pending(user_id: int):
    raw = await redis_client.get(_pending_key(user_id))
    return decode_json(raw) if raw else None


async def _clear_pending(user_id: int) -> None:
    await redis_client.delete(_pending_key(user_id))


async def _stash_track(track: dict, client, user_id, chat_id) -> str:
    return await cb_token.stash(
        track, ttl=_PENDING_TTL, client=client, user_id=user_id, chat_id=chat_id
    )


async def _stashed_track(token: str, client, query):
    return await cb_token.unstash(
        token, client=client, user_id=query.from_user.id, chat_id=query.message.chat.id
    )
