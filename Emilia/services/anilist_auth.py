from pyrogram.enums import ChatType
from pyrogram.types import (
    Message,
)

from Emilia.config import Config
from Emilia.database.common import atomic_upsert
from Emilia.locales import tr
from Emilia.utils.anime import (
    AUTH_USERS,
)
from Emilia.utils.http import post


async def code_cmd(code: str, message: Message):
    if not message.from_user or message.chat.type != ChatType.PRIVATE:
        return await message.reply_text(tr("anime.send_this_cmd_in_pm"))
    if not Config.ANILIST_CLIENT or not Config.ANILIST_SECRET:
        return await message.reply_text(tr("anime.authorization_not_configured"))
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    json = {
        "grant_type": "authorization_code",
        "client_id": Config.ANILIST_CLIENT,
        "client_secret": Config.ANILIST_SECRET,
        "redirect_uri": Config.ANILIST_REDIRECT_URL,
        "code": code,
    }
    us_ = message.from_user.id
    if await AUTH_USERS.find_one({"id": us_}):
        return await message.reply_text(tr("anime.you_have_already_authorized_yourself_if_you"))
    response_obj = await post("https://anilist.co/api/v2/oauth/token", headers=headers, json=json)
    if response_obj.status != 200:
        await message.reply_text(
            tr("anime.please_retry_authorization_process_something_unexpected_happened")
        )
        return
    response = response_obj.json()
    token = response.get("access_token") if isinstance(response, dict) else None
    if isinstance(token, str) and token:
        await atomic_upsert(AUTH_USERS, {"id": us_}, {"$set": {"id": us_, "token": token}})
        await message.reply_text(tr("anime.authorization_successfull"))
    else:
        await message.reply_text(
            tr("anime.please_retry_authorization_process_something_unexpected_happened")
        )
