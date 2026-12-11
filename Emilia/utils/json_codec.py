"""UTF-8 JSON for storage, logs, and service boundaries."""

from datetime import date, time
from functools import partial
from json import JSONDecodeError, JSONDecoder, dumps
from math import isfinite
from uuid import UUID


def _to_json(value, fallback):
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if fallback is not None:
        return fallback(value)
    raise TypeError(f"Unsupported JSON value: {type(value).__name__}")


_default = partial(_to_json, fallback=None)


def encode_json(value, *, sort_keys=False, indent=None, default=None) -> str:
    return dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":") if indent is None else None,
        sort_keys=sort_keys,
        indent=indent,
        default=_default if default is None else partial(_to_json, fallback=default),
    )


def _reject_constant(value):
    raise ValueError(f"Invalid JSON number: {value}")


def _parse_finite_float(value):
    number = float(value)
    if not isfinite(number):
        _reject_constant(value)
    return number


_decoder = JSONDecoder(parse_constant=_reject_constant, parse_float=_parse_finite_float)


def decode_json(value: str | bytes | bytearray):
    if isinstance(value, (bytes, bytearray)):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise JSONDecodeError("Invalid UTF-8", "", 0) from exc
    try:
        return _decoder.decode(value)
    except JSONDecodeError:
        raise
    except (ValueError, RecursionError) as exc:
        raise JSONDecodeError(str(exc), value, 0) from exc
