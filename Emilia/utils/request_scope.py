import asyncio
from contextvars import ContextVar
from dataclasses import dataclass, field
from time import perf_counter

_VISIBLE_METHODS = {
    "SendMessage",
    "SendMedia",
    "SendMultiMedia",
    "SendInlineBotResult",
    "EditMessage",
    "ForwardMessages",
}


@dataclass
class RequestScope:
    task: asyncio.Task
    started: float = field(default_factory=perf_counter)
    memberships: dict = field(default_factory=dict)
    rpc_count: int = 0
    rpc_seconds: float = 0
    listener_command: str | None = None
    first_reply_ms: int | None = None
    callback_ack_ms: int | None = None

    def record_response(self, method):
        elapsed = round((perf_counter() - self.started) * 1000)
        if method == "SetBotCallbackAnswer":
            if self.callback_ack_ms is None:
                self.callback_ack_ms = elapsed
        elif method in _VISIBLE_METHODS:
            if self.first_reply_ms is None:
                self.first_reply_ms = elapsed

    def timing(self):
        return {
            "telegram_rpc_count": self.rpc_count,
            "telegram_rpc_ms": round(self.rpc_seconds * 1000),
            "first_reply_ms": self.first_reply_ms,
            "callback_ack_ms": self.callback_ack_ms,
        }


REQUEST_SCOPE: ContextVar[RequestScope | None] = ContextVar("request_scope", default=None)


def mark_listener_command(name):
    scope = current_request()
    if scope:
        scope.listener_command = name


def current_request():
    scope = REQUEST_SCOPE.get()
    return scope if scope and scope.task is asyncio.current_task() else None
