import re
import unicodedata
from functools import lru_cache

from pyrogram import Client, filters

from Emilia.database.approval import is_approved
from Emilia.database.blocklists import get_blocklist
from Emilia.modules.blocklists.checker import blocklist_action
from Emilia.utils.allowlist import extract_message_urls
from Emilia.utils.chat_status import can_restrict_member, get_chat_member_cached, member_is_admin
from Emilia.utils.client_context import bot_id
from Emilia.utils.content_scan import scan_content
from Emilia.utils.custom_emoji import extract_emojipack_tokens, is_emojipack_token
from Emilia.utils.message_actor import actor_id, actor_user, is_anonymous_admin, sender_entity


def _normalize(text: str) -> str:
    """Normalize compatibility characters and remove Unicode format characters."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf")


@lru_cache(maxsize=512)
def _get_compiled_patterns(items: tuple[str, ...]):
    return tuple(
        (
            word,
            re.compile(r"(?<!\w)" + re.escape(_normalize(word)) + r"(?!\w)", re.IGNORECASE),
        )
        for word in items
        if "*" not in word and not is_emojipack_token(word)
    )


@Client.on_edited_message(filters.group, group=3)
@Client.on_message(filters.all & filters.group, group=3)
async def blocklist_checker(client, message):
    if sender_entity(message) is None:
        return
    chat_id = message.chat.id
    blocklist = await get_blocklist(chat_id)
    if not blocklist:
        return
    match = await _match_blocklist(
        client, message, [entry["blocklist_text"] for entry in blocklist]
    )
    if match is None:
        return

    if is_anonymous_admin(message) or await is_approved(chat_id, actor_id(message)):
        return
    user = actor_user(message)
    if user is not None and not await can_restrict_member(message, user.id):
        return
    bot_member = await get_chat_member_cached(
        client, chat_id, bot_id(client), fresh=True, strict=True
    )
    if not member_is_admin(bot_member):
        return
    await blocklist_action(client, message, match, bot_member)


async def _match_blocklist(client, message, blocklist_items):
    emojipack_blocklists = {item.lower() for item in blocklist_items if is_emojipack_token(item)}
    if emojipack_blocklists:
        message_packs = await extract_emojipack_tokens(client, message)
        for pack in message_packs:
            if pack in emojipack_blocklists:
                return pack

    urls = None
    for item in blocklist_items:
        if is_emojipack_token(item) or "*" not in item:
            continue
        star_position = item.index("*")
        if star_position > 0 and item[star_position - 1] == "/":
            block_char = item[:star_position]
            if urls is None:
                urls = extract_message_urls(message)
            for url in urls:
                if block_char in url:
                    return f"{block_char}*"

        elif star_position + 1 < len(item) and item[star_position + 1] == ".":
            suffix = item[star_position + 1 :]
            if any(name.endswith(suffix) for name in scan_content(message).filenames):
                return f"*{suffix}"
            if message.document or message.animation:
                extensions = item[star_position + 1 :]
                file_name = None
                if message.document:
                    file_name = message.document.file_name
                elif message.animation:
                    file_name = message.animation.file_name
                if file_name and file_name.endswith(extensions):
                    return f"*{extensions}"

    if message_text := extract_text(message):
        normalized_text = _normalize(message_text)
        for word, pattern in _get_compiled_patterns(tuple(blocklist_items)):
            if pattern.search(normalized_text):
                return word
    return None


def extract_text(message) -> str:
    data = scan_content(message)
    return "\n".join((*data.texts, *data.links)) or (
        message.sticker.emoji if message.sticker else ""
    )
