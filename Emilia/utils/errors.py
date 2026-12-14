import asyncio
import logging
import traceback
from contextvars import ContextVar

from pyrogram import errors
from pyrogram.enums import ParseMode

from Emilia.config import Config
from Emilia.locales import tr
from Emilia.utils.logging import is_transport_attempt, redact

LOGGER = logging.getLogger("Emilia")
_DELIVERING_ALERT = ContextVar("delivering_error_alert", default=False)

_TELEGRAM_ERRORS = {
    errors.ChatSendPlainForbidden: "permissions.bot_send_text_required",
    errors.ChatAdminRequired: "permissions.bot_admin_required",
    errors.AdminsTooMuch: "errors.admin_limit_reached",
    errors.AdminRankInvalid: "errors.invalid_admin_title",
    errors.BotChannelsNa: "errors.admin_promoted_by_another",
    errors.AdminRankEmojiNotAllowed: "errors.admin_title_emoji",
    errors.PhotoCropSizeSmall: "errors.image_too_small",
    errors.ImageProcessFailed: "errors.image_processing_failed",
    errors.ChatAboutNotModified: "errors.about_unchanged",
    errors.ChatAboutTooLong: "errors.about_too_long",
    errors.ChatSendMediaForbidden: "permissions.bot_send_media_required",
    errors.ChatSendGifsForbidden: "permissions.bot_send_gifs_required",
    errors.ChatSendStickersForbidden: "permissions.bot_send_stickers_required",
    errors.ChatNotModified: "errors.chat_title_unchanged",
    errors.TopicDeleted: "errors.topic_deleted",
    errors.ChannelInvalid: "errors.chat_unavailable",
    errors.ChannelPrivate: "errors.chat_unavailable",
    errors.PeerIdInvalid: "errors.peer_unavailable",
    errors.MessageDeleteForbidden: "admin.message_delete_forbidden",
    errors.UserAdminInvalid: "permissions.cannot_target_admin",
    errors.UserIdInvalid: "errors.user_unavailable",
}


def telegram_error_text(error: BaseException) -> str | None:
    if isinstance(error, errors.FloodWait):
        return tr("errors.telegram_rate_limited", seconds=error.value)
    key = next((key for cls, key in _TELEGRAM_ERRORS.items() if isinstance(error, cls)), None)
    return tr(key) if key else None


async def report_error(scope: str, exc: BaseException, **context) -> None:
    from Emilia.utils.trace import TRACE_ID

    context.setdefault("trace", TRACE_ID.get())
    detail = " ".join(f"{key}={value}" for key, value in context.items())[:500]
    LOGGER.error(
        "[%s] %s: %s %s",
        scope,
        type(exc).__name__,
        exc,
        detail,
        exc_info=exc,
        extra={"error_forwarded": True},
    )
    await forward_traceback(
        scope, "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)), detail
    )


async def forward_traceback(scope: str, tb: str, detail: str = "") -> None:
    if not Config.EVENT_LOGS:
        LOGGER.warning("Error channel is not configured; error retained in local logs")
        return
    for handler in logging.getLogger().handlers:
        if isinstance(handler, ErrorChannelHandler) and handler.accepting:
            handler.enqueue(scope, redact(tb), redact(detail))
            return
    await _deliver_traceback(scope, tb, detail)


async def _deliver_traceback(scope: str, tb: str, detail: str) -> bool:
    if not Config.EVENT_LOGS:
        return False
    header = f"#ERROR #{redact(scope).upper().replace('.', '_')[:100]}"
    if detail:
        header += f"\n{redact(detail)[:500]}"
    # Plain text avoids broken HTML entities when truncating long exceptions.
    header = header.encode("utf-16-le", errors="replace")[:1200].decode(
        "utf-16-le", errors="ignore"
    )
    body = (
        redact(tb)
        .encode("utf-16-le", errors="replace")[-6400:]
        .decode("utf-16-le", errors="ignore")
    )
    token = _DELIVERING_ALERT.set(True)
    try:
        from Emilia.application import pgram

        async with asyncio.timeout(15):
            await pgram.send_message(
                Config.EVENT_LOGS,
                f"{header}\n\n{body}",
                parse_mode=ParseMode.DISABLED,
            )
    except Exception as error:
        LOGGER.warning("[%s] could not reach the log channel: %s", scope, error)
        return False
    finally:
        _DELIVERING_ALERT.reset(token)
    return True


class UserFacingError(RuntimeError):
    """An operational failure with a safe, localized reply, separate from invalid input."""

    def __init__(self, message_key: str):
        self.message_key = message_key
        super().__init__(tr(message_key))


class ErrorChannelHandler(logging.Handler):
    """Forward otherwise unreported ERROR records without blocking logging threads."""

    def __init__(self):
        super().__init__(logging.ERROR)
        self.loop = asyncio.get_running_loop()
        self.queue = asyncio.Queue(maxsize=1000)
        self.worker = self.loop.create_task(self._forward(), name="error_channel")
        self.accepting = True
        self.delivered = self.failed = self.dropped = 0
        self._last_overflow = float("-inf")

    def status(self):
        return {
            "queued": self.queue.qsize(),
            "sent": self.delivered,
            "failed": self.failed,
            "dropped": self.dropped,
        }

    def emit(self, record):
        if (
            not self.accepting
            or _DELIVERING_ALERT.get()
            or getattr(record, "error_forwarded", False)
        ):
            return
        if is_transport_attempt(record):
            return
        from Emilia.utils.trace import TRACE_ID

        text = logging.Formatter().format(record)
        detail = f"logger={record.name} trace={TRACE_ID.get()}"
        self.enqueue("logged_error", redact(text), detail)

    def enqueue(self, scope, text, detail):
        self.loop.call_soon_threadsafe(self._enqueue, scope, text, detail)

    def _enqueue(self, scope, text, detail):
        try:
            self.queue.put_nowait((scope, text, detail))
        except asyncio.QueueFull:
            self.dropped += 1
            now = self.loop.time()
            if now - self._last_overflow >= 60:
                self._last_overflow = now
                LOGGER.warning(
                    "Error channel queue full (dropped=%s); see local logs", self.dropped
                )

    async def _forward(self):
        while True:
            scope, text, detail = await self.queue.get()
            try:
                if await _deliver_traceback(scope, text, detail):
                    self.delivered += 1
                else:
                    self.failed += 1
            finally:
                self.queue.task_done()

    async def aclose(self):
        self.accepting = False
        logging.getLogger().removeHandler(self)
        # Flush callbacks already scheduled by logging threads.
        await asyncio.sleep(0)
        try:
            await asyncio.wait_for(self.queue.join(), timeout=10)
        except TimeoutError:
            LOGGER.warning("Error channel did not drain before shutdown; see local logs")
        self.worker.cancel()
        await asyncio.gather(self.worker, return_exceptions=True)
        self.close()
