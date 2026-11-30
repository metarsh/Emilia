from contextvars import ContextVar

TRACE_ID: ContextVar[str | None] = ContextVar("emilia_trace_id", default=None)

COMMAND_ERRORS: ContextVar[list | None] = ContextVar("emilia_command_errors", default=None)
