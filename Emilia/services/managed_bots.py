import hashlib

import aiohttp

from Emilia.utils import http


def credential_ref(token: str) -> str:
    return "managed:" + hashlib.sha256(token.encode()).hexdigest()


def bot_endpoint(token, method):
    return f"https://api.telegram.org/bot{token}/{method}"


async def _request(token, method, **settings):
    try:
        response = await http.post(
            bot_endpoint(token, method),
            json=settings,
            timeout=8,
            public_only=False,
        )
        data = response.json()
        if isinstance(data, dict) and data.get("ok"):
            return data.get("result")
    except (aiohttp.ClientError, OSError, ValueError):
        # HTTP exceptions can include credentials in the request URL.
        return None


async def bot_info(token: str) -> dict:
    info = await _request(token, "getMe")
    return info if isinstance(info, dict) else {}


async def configure_bot(token: str, **settings) -> bool:
    return await _request(token, "setMySettings", **settings) is True


async def create_private_topic(token: str, user_id: int, title: str) -> int | None:
    # Kurigram assumes a fixed Updates position for CreateForumTopic. The Bot API
    # returns the thread id directly, including when creating a private bot topic.
    data = await _request(token, "createForumTopic", chat_id=user_id, name=title)
    return data.get("message_thread_id") if isinstance(data, dict) else None
