import itertools
import logging
import random
from math import ceil

from aiohttp import ClientError
from pyrogram.enums import ParseMode
from pyrogram.types import LinkPreviewOptions

from Emilia.application import redis_client
from Emilia.config import Config
from Emilia.custom_filter import command
from Emilia.services.rate_limit import check_limit
from Emilia.utils.http import get, retry_after

LOGGER = logging.getLogger(__name__)
_PACK_URL = "https://cdn.jsdelivr.net/npm/party-game-sentences@1.2.10/dist/json/truth-or-dare.json"
_LOCAL = {
    "truth": (
        "What song do you secretly know every word to?",
        "What's the funniest thing you've misunderstood?",
        "Which fictional character would you trust with a secret?",
        "What's the last thing that made you laugh out loud?",
    ),
    "dare": (
        "Describe your day using only three emoji.",
        "Pitch your favorite movie without naming it.",
        "Write a two-line poem about the last sticker in this chat.",
        "Give yourself a superhero name and a spectacularly useless power.",
    ),
}
_CHAT_DARES = (
    "Recite ",
    "Act ",
    "Do your best impression ",
    "Perform an improvised rap ",
    "Sing a popular song using only ",
    "Sing a popular song in ",
    "Speak in rhyme ",
)
_pack = {}


def _valid(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= 500


def _read_question(source, kind, data):
    if not isinstance(data, dict):
        return None
    if source == "api":
        question = data.get("question")
        return question.strip() if _valid(question) else None
    for name in _LOCAL:
        items = data.get(name)
        if not isinstance(items, list):
            continue
        values = [
            item.strip()
            for item in items
            if _valid(item) and (name != "dare" or item.startswith(_CHAT_DARES))
        ]
        if values:
            _pack[name] = values
    return random.choice(_pack[kind]) if kind in _pack else None


async def _fetch(source, url, kind):
    # The API shares one quota across truth and dare, including all clones.
    key = f"{Config.CACHE_NAMESPACE}:truthdare:{source}"
    if await redis_client.get(key):
        return None
    capacity, window = (4, 5) if source == "api" else (1, 30)
    if not (await check_limit(f"truthdare:{source}", capacity, window, sliding=True)).allowed:
        return None
    delay = 10
    try:
        response = await get(url, timeout=2, retries=1, max_bytes=65536)
        if response.status == 200:
            question = _read_question(source, kind, response.json())
            if question:
                return question
        else:
            delay = max(delay, ceil(retry_after(response.headers, delay)))
    except (TimeoutError, ClientError, ValueError) as exc:
        LOGGER.info("Question source %s unavailable (%s)", source, type(exc).__name__)
    LOGGER.info("Cooling down question source %s for %ss", source, delay)
    await redis_client.set(key, "1", ex=delay, nx=True)
    return None


async def _api_question(kind):
    return await _fetch("api", f"https://api.truthordarebot.xyz/v1/{kind}?rating=pg", kind)


async def _pack_question(kind):
    if kind in _pack:
        return random.choice(_pack[kind])
    return await _fetch("pack", _PACK_URL, kind)


_sources = itertools.cycle((_api_question, _pack_question))


async def _question(kind):
    first = next(_sources)
    second = _pack_question if first is _api_question else _api_question
    return await first(kind) or await second(kind) or random.choice(_LOCAL[kind])


async def _reply(event, kind):
    await event.reply(
        await _question(kind),
        parse_mode=ParseMode.DISABLED,
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )


@command("dare", disable=True)
async def dare(client, event):
    await _reply(event, "dare")


@command("truth", disable=True)
async def truth(client, event):
    await _reply(event, "truth")
