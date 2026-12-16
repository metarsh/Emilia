import struct
from datetime import UTC, datetime
from inspect import signature

from pyrogram import enums, types
from pyrogram.file_id import FileId

_NODES = {
    name: getattr(types, "Input" + name, cls) if name.startswith("RichBlock") else cls
    for name, cls in vars(types).items()
    if isinstance(cls, type)
    and name.startswith(("RichBlock", "RichText", "RichMessageButton"))
    and name not in {"RichBlock", "RichBlockUnsupported", "RichText"}
}
_FIELDS = {name: tuple(signature(cls).parameters) for name, cls in _NODES.items()}
_MEDIA = {
    "photo": types.InputMediaPhoto,
    "document": types.InputMediaDocument,
    "audio": types.InputMediaAudio,
    "animation": types.InputMediaAnimation,
    "video": types.InputMediaVideo,
    "voice_note": types.InputMediaVoiceNote,
}


def _encode(value):
    if isinstance(value, list):
        return [_encode(item) for item in value]
    if value is None or isinstance(value, (str, int, float)):
        return value
    name = type(value).__name__
    if name not in _NODES:
        raise ValueError("Unsupported article block")
    if isinstance(value, types.RichTextTextMention) and value.user is None:
        return _encode(value.text)
    if isinstance(value, types.RichMessageButton):
        result = {"node": name, "text": _encode(value.text), "style": value.style.name}
        if value.url:
            result["url"] = value.url
        elif value.copy_text:
            result["copy_text"] = value.copy_text.text
        elif value.disabled:
            result["disabled"] = True
        else:
            raise ValueError("Bot-specific buttons cannot be copied")
        return result
    result = {"node": name}
    for key in _FIELDS[name]:
        child = getattr(value, key)
        if child is None:
            if key == "text":
                result[key] = ""
            continue
        if key in _MEDIA:
            result[key] = child.file_id
            if getattr(value, "has_spoiler", False):
                raise ValueError("Cannot preserve media spoiler")
        elif key == "location":
            result[key] = [child.latitude, child.longitude]
        elif key == "date":
            result[key] = int(child.timestamp())
        elif key == "user":
            result[key] = child.id
        else:
            result[key] = _encode(child)
    return result


def snapshot(article):
    if not article.blocks or article.is_partial:
        raise ValueError("Incomplete article")
    return {"blocks": _encode(article.blocks), "is_rtl": bool(article.is_rtl)}


def _decode(value, depth=0):
    if depth > 64:
        raise ValueError("Article nested too deeply")
    if isinstance(value, list):
        return [_decode(item, depth + 1) for item in value]
    if not isinstance(value, dict):
        return value
    name = value["node"]
    cls = _NODES[name]
    fields = {k: v for k, v in value.items() if k != "node"}
    if name == "RichMessageButton":
        if set(fields) - {"style", "text", "url", "copy_text", "disabled"} or len(fields) != 3:
            raise ValueError("Invalid article button")
        fields["style"] = enums.ButtonStyle[fields["style"]]
        if fields.get("disabled"):
            fields["disabled"] = types.DisabledButton()
    for key in fields.copy():
        child = fields[key]
        if key in _MEDIA:
            if (
                not isinstance(child, str)
                or not child.isascii()
                or not child.replace("-", "").replace("_", "").isalnum()
            ):
                raise ValueError("Expected a Telegram file ID")
            FileId.decode(child)
            fields[key] = _MEDIA[key](media=child)
        elif key == "location":
            fields[key] = types.Location(latitude=child[0], longitude=child[1])
        elif key == "date":
            fields[key] = datetime.fromtimestamp(child, UTC)
        elif key == "user":
            fields[key] = types.User(id=child)
        else:
            fields[key] = _decode(child, depth + 1)
    return cls(**fields)


def restore(article):
    try:
        blocks = _decode(article["blocks"])
        if (
            not isinstance(blocks, list)
            or not blocks
            or not all(isinstance(b, types.InputRichBlock) for b in blocks)
        ):
            raise ValueError("Expected article blocks")
        return types.InputRichMessage(blocks=blocks, is_rtl=article.get("is_rtl"))
    except (
        struct.error,
        AttributeError,
        KeyError,
        TypeError,
        IndexError,
        ValueError,
        OverflowError,
        OSError,
    ) as exc:
        raise ValueError("Invalid saved article") from exc


def personalize(content, message, user=None, *, count=None):
    """Expand visible text leaves only. Never splice names into URLs or file IDs."""
    if not isinstance(content, dict):
        return content
    from Emilia.utils.chat_context import effective_chat
    from Emilia.utils.message_actor import actor_user
    from Emilia.utils.message_content import FormattedText
    from Emilia.utils.note_format import fill_native_context

    user = user or actor_user(message)

    def render(item, field=None):
        if isinstance(item, list):
            return [render(child, field) for child in item]
        if isinstance(item, dict):
            return {k: render(v, k) for k, v in item.items()}
        if (
            field not in {"text", "summary", "credit", "caption"}
            or not isinstance(item, str)
            or "{" not in item
        ):
            return item
        for tag in ("{admin}", "{private}", "{noprivate}", "{replytag}", "{rules}", "{preview}"):
            item = item.replace(tag, "")
        if not user:
            return item
        return fill_native_context(
            FormattedText(item), user, effective_chat(message).title, count=count
        ).text

    return render(content)
