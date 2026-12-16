from urllib.parse import urlsplit

from urlextract import URLExtract

from Emilia.utils.content_scan import scan_content

_URL_EXTRACTOR = URLExtract()


def extract_message_urls(message) -> list[str]:
    data = scan_content(message)
    urls = _URL_EXTRACTOR.find_urls("\n".join(data.texts))
    urls.extend(data.links)
    return list(dict.fromkeys(urls))


def is_telegram_invite_url(value: str) -> bool:
    try:
        parsed = urlsplit(value if "://" in value else f"//{value}")
    except ValueError:
        return False
    return parsed.hostname in {"t.me", "telegram.me", "telegram.dog"} and (
        parsed.path.startswith("/joinchat/") or parsed.path.startswith("/+")
    )


def sender_is_allowlisted(sender, entries) -> bool:
    if sender is None:
        return False
    return sender.id in entries or bool(
        sender.username
        and any(
            isinstance(item, str) and item.lower() == f"@{sender.username.lower()}"
            for item in entries
        )
    )


def normalize_allowlist_url(value: str) -> str:
    try:
        parsed = urlsplit(value if "://" in value else f"//{value}")
    except ValueError:
        return value
    host = parsed.netloc.lower().removeprefix("www.")
    result = host + parsed.path
    if parsed.query:
        result += "?" + parsed.query
    if parsed.fragment:
        result += "#" + parsed.fragment
    return result
