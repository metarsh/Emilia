import csv
from io import StringIO

from Emilia.utils.json_codec import decode_json

MAX_IMPORT_ROWS = 10_000


def _read_import(content, mode):
    if mode == "csv":
        rows = csv.DictReader(StringIO(content.decode("utf-8-sig")), strict=True)
        fields = ("User ID", "Name", "Reason")
        headers = rows.fieldnames or []
        if not set(fields).issubset(headers) or len(headers) != len(set(headers)):
            raise ValueError("Federation import has invalid CSV headers")
    elif mode == "json":
        rows = (decode_json(line) for line in content.splitlines() if line.strip())
        fields = ("user_id", "name", "reason")
    else:
        raise ValueError("Unsupported federation import format")
    result = []
    for row in rows:
        if len(result) >= MAX_IMPORT_ROWS:
            raise ValueError("Federation import contains too many rows")
        if not isinstance(row, dict):
            raise ValueError("Federation import rows must be objects")
        if None in row:
            raise ValueError("Federation import row has extra CSV values")
        try:
            user_id, name, reason = (row[field] for field in fields)
        except KeyError as exc:
            raise ValueError("Federation import is missing a field") from exc
        if isinstance(user_id, str):
            if not user_id.isascii() or not user_id.isdecimal() or len(user_id) > 19:
                raise ValueError("Invalid federation user ID")
            user_id = int(user_id)
        if isinstance(user_id, bool) or not isinstance(user_id, int) or not 0 < user_id < 2**63:
            raise ValueError("Invalid federation user ID")
        if not isinstance(name, str) or not isinstance(reason, str):
            raise ValueError("Federation names and reasons must be strings")
        result.append({"user_id": user_id, "name": name, "reason": reason})
    return result
