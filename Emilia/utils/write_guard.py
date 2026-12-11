import asyncio
import functools
import inspect
import logging
import time
from contextvars import ContextVar
from typing import Any

from pyrogram import Client
from pyrogram.errors import ChatRestricted, ChatSendPlainForbidden, RPCError, UserNotParticipant
from pyrogram.errors.exceptions.forbidden_403 import ChatWriteForbidden

MUTED_CHAT_ERRORS = (ChatRestricted, ChatSendPlainForbidden, ChatWriteForbidden)

LEFT_CHATS_ATTR = "_emilia_left_chats"
MAX_REMEMBERED = 64
MEMO_TTL = 300

_INSTALLED = False
_UPLOAD = ContextVar("upload", default=None)


def install_write_guard() -> None:
    global _INSTALLED

    if _INSTALLED:
        return

    for name in _write_methods():
        setattr(Client, name, _guard(getattr(Client, name)))

    Client.save_file = _retry_upload(Client.save_file)
    Client.get_session = _get_upload_session(Client.get_session)
    Client.leave_chat = _memoized_leave(Client.leave_chat)

    _INSTALLED = True


def _write_methods() -> list[str]:
    names = []
    for name in dir(Client):
        if not name.startswith(("send_", "edit_message_", "forward_", "copy_")):
            continue
        member = getattr(Client, name, None)
        if not inspect.iscoroutinefunction(member):
            continue
        try:
            parameters = inspect.signature(member).parameters
        except (TypeError, ValueError):
            continue
        if "chat_id" in parameters:
            names.append(name)
    return names


def _guard(original):
    @functools.wraps(original)
    async def wrapper(self, *args, **kwargs):
        chat_id = _chat_id_of(args, kwargs)
        if chat_id is None:
            return await original(self, *args, **kwargs)

        memo = _left_chats(self)
        refused = _memo_hit(memo, chat_id)
        if refused is not None:
            raise refused

        try:
            return await original(self, *args, **kwargs)
        except MUTED_CHAT_ERRORS as exc:
            await leave_muted_chat(self, chat_id, exc)
            raise

    return wrapper


def _memoized_leave(original):
    @functools.wraps(original)
    async def wrapper(self, chat_id, *args, **kwargs):
        if _memo_hit(getattr(self, LEFT_CHATS_ATTR, None), chat_id) is not None:
            return True
        return await original(self, chat_id, *args, **kwargs)

    return wrapper


def _chat_id_of(args, kwargs) -> Any:
    if "chat_id" in kwargs:
        return kwargs["chat_id"]
    return args[0] if args else None


def _left_chats(client) -> dict[Any, tuple[BaseException, float]] | None:
    memo = getattr(client, LEFT_CHATS_ATTR, None)
    if memo is not None:
        return memo

    try:
        memo = {}
        setattr(client, LEFT_CHATS_ATTR, memo)
    except (AttributeError, TypeError):
        return None
    return memo


def forget_left_chat(client, chat_id):
    memo = getattr(client, LEFT_CHATS_ATTR, None)
    if memo is not None:
        memo.pop(chat_id, None)


def _memo_hit(memo, chat_id) -> BaseException | None:
    if memo is None:
        return None

    entry = memo.get(chat_id)
    if entry is None:
        return None

    exc, expires_at = entry
    if expires_at <= time.monotonic():
        memo.pop(chat_id, None)
        return None
    return exc


def _remember(memo, chat_id, exc) -> None:
    if memo is None:
        return
    memo[chat_id] = (exc.with_traceback(None), time.monotonic() + MEMO_TTL)
    while len(memo) > MAX_REMEMBERED:
        memo.pop(next(iter(memo)))


async def leave_muted_chat(client, chat_id, exc) -> None:
    if not isinstance(chat_id, int) or chat_id >= 0:
        return

    from Emilia.application import LOGGER

    lock = getattr(client, "_emilia_leave_lock", None)
    if lock is None:
        lock = client._emilia_leave_lock = asyncio.Lock()
    async with lock:
        memo = _left_chats(client)
        if _memo_hit(memo, chat_id) is not None:
            return
        try:
            await client.leave_chat(chat_id)
        except UserNotParticipant:
            pass
        except (RPCError, OSError) as error:
            LOGGER.exception("Could not leave muted chat %s: %s", chat_id, error)
            return
        _remember(memo, chat_id, exc)
        LOGGER.info("Left muted chat %s", chat_id)

        from Emilia.services.chat_lifecycle import record_membership

        try:
            await record_membership(client, chat_id, present=False)
        except Exception:
            LOGGER.exception("Could not record departure for chat %s", chat_id)


def is_upload_part_timeout(error):
    return isinstance(error, TimeoutError) and str(error).startswith(
        ('Failed to invoke "upload.SaveFilePart"', 'Failed to invoke "upload.SaveBigFilePart"')
    )


class _UploadSession:
    """Limit retries per part so a broken media connection is replaced promptly."""

    def __init__(self, session):
        self.session = session
        self.failed = False

    async def invoke(self, query):
        if self.failed:
            # Kurigram drains the queue and raises its first recorded failure.
            return
        try:
            return await self.session.invoke(query, retries=2, timeout=15)
        except Exception as error:
            self.failed = True
            if is_upload_part_timeout(error):
                connection = getattr(self.session, "connection", None)
                protocol = getattr(connection, "protocol", None)
                writer = getattr(protocol, "writer", None)
                logging.getLogger(__name__).warning(
                    "Upload part timed out dc=%s socket=%s peer=%s",
                    getattr(self.session, "dc_id", None),
                    writer.get_extra_info("sockname") if writer else None,
                    writer.get_extra_info("peername") if writer else None,
                )
            raise


def _get_upload_session(original):
    @functools.wraps(original)
    async def wrapper(self, dc_id=None, is_media=False, *args, **kwargs):
        upload = _UPLOAD.get()
        if upload is None or upload[0] is not self or not is_media:
            return await original(self, dc_id, is_media, *args, **kwargs)
        _, sessions = upload
        if sessions is not None:
            kwargs["temporary"] = True
        session = await original(self, dc_id, is_media, *args, **kwargs)
        if sessions is not None:
            sessions.append(session)
        return _UploadSession(session)

    return wrapper


def _retry_upload(original):
    @functools.wraps(original)
    async def wrapper(self, path, *args, **kwargs):
        token = _UPLOAD.set((self, None))
        try:
            return await original(self, path, *args, **kwargs)
        except TimeoutError as error:
            if not is_upload_part_timeout(error):
                raise
        finally:
            _UPLOAD.reset(token)
        # Retry file parts before SendMedia on an isolated media connection.
        # Other uploads and downloads may still be using the shared session.
        sessions = []
        token = _UPLOAD.set((self, sessions))
        try:
            return await original(self, path, *args, **kwargs)
        finally:
            _UPLOAD.reset(token)
            for session in sessions:
                await session.stop()

    return wrapper
