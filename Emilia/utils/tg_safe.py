import asyncio
import logging

from pyrogram.errors import FloodWait

LOGGER = logging.getLogger(__name__)


async def flood_safe(coro_factory, *, retries: int = 3, deadline: float | None = None):
    if retries < 1:
        raise ValueError("At least one attempt is required")
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 15 if deadline is None else deadline
    for attempt in range(retries):
        try:
            return await coro_factory()
        except FloodWait as error:
            delay = max(0, float(error.value))
            LOGGER.warning("FloodWait %.1fs (attempt %s)", delay, attempt + 1)
            if attempt == retries - 1 or delay >= deadline - loop.time():
                raise
            await asyncio.sleep(delay)
