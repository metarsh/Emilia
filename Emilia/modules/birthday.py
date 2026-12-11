import datetime

from pyrogram.enums import ChatType

from Emilia.custom_filter import command
from Emilia.database import birthday as db
from Emilia.locales import tr
from Emilia.services.birthday import _save_birthday
from Emilia.utils.chat_status import check_user
from Emilia.utils.command_help import reply_usage
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.get_user import resolve_target
from Emilia.utils.message_actor import actor_id, actor_user


def _parse_birthday(value: str) -> tuple[int, int]:
    date = datetime.datetime.strptime(f"{value}/2000", "%d/%m/%Y")
    return date.day, date.month


@command("setbirthday")
async def set_birthday_handler(client, message):
    args = (message.text or "").split(None, 1)
    if len(args) < 2:
        await reply_usage(message)
        return

    date_str = args[1]
    try:
        day, month = _parse_birthday(date_str)
    except ValueError:
        await message.reply_text(tr("birthday.invalid_format_please_use_dd_mm"))
        return

    chat_id = message.chat.id if message.chat.type != ChatType.PRIVATE else None
    sender_id = message.from_user.id if message.from_user else None
    await _save_birthday(sender_id, day, month, chat_id)

    msg = tr("birthday.birthday_set", day=day, month=month)
    if chat_id:
        msg += tr("birthday.will_wish_group")
    await message.reply_text(msg)


@command("addbirthday", chat_scope="group")
@anonadmin_checker
async def add_birthday_handler(client, message):

    sender_id = actor_id(message) if actor_user(message) else None
    if not await check_user(message, user_id=sender_id, privileges="can_change_info"):
        return

    user, date_str = await resolve_target(message)
    if not date_str:
        await reply_usage(message)
        return
    if user is None:
        await message.reply_text(tr("birthday.user_not_found"))
        return
    user_id = user.id

    try:
        day, month = _parse_birthday(date_str)
    except ValueError:
        await message.reply_text(tr("birthday.invalid_format_please_use_dd_mm"))
        return

    await _save_birthday(user_id, day, month, message.chat.id)
    await message.reply_text(
        tr(
            "birthday.birthday_set_will_wish_them_group",
            user_name=user.first_name,
            day=day,
            month=month,
        )
    )


@command("birthday")
async def get_birthday_handler(client, message):
    user, _ = await resolve_target(message, default_to_sender=True)
    if user is None:
        await message.reply_text(tr("birthday.user_not_found"))
        return
    user_id = user.id

    data = await db.get_birthday(user_id)
    if data:
        await message.reply_text(tr("birthday.birthday", day=data["day"], month=data["month"]))
    else:
        await message.reply_text(tr("birthday.birthday_not_set"))


@command("delbirthday")
async def del_birthday_handler(client, message):
    sender_id = message.from_user.id if message.from_user else None
    await db.delete_birthday(sender_id)
    await message.reply_text(tr("birthday.birthday_deleted"))
