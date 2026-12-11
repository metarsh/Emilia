from pyrogram import Client, filters
from pyrogram.enums import ButtonStyle
from pyrogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)

from Emilia.config import Config
from Emilia.custom_filter import callbackquery, command
from Emilia.database.nightmode import (
    nightdb,
    nightmode_off,
    nightmode_on,
)
from Emilia.locales import tr
from Emilia.services.chat_lifecycle import chat_lock, read_state
from Emilia.services.nightmode import _can_manage_permissions, _restore_night_permissions
from Emilia.utils.chat_status import check_user
from Emilia.utils.client_context import bot_id
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.menu_guard import CallbackAccess

buttons = InlineKeyboardMarkup(
    [
        [
            InlineKeyboardButton(
                tr("nightmode.enable_nightmode"),
                callback_data="add_night",
                style=ButtonStyle.SUCCESS,
            ),
            InlineKeyboardButton(tr("nightmode.disable_nightmode"), callback_data="rm_night"),
        ]
    ]
)


@command("nightmode", chat_scope="group")
@anonadmin_checker
async def _nightmode(client, message):
    if not await check_user(message, privileges="can_restrict_members"):
        return
    return await message.reply(
        text=tr("nightmode.choose_one_option_from_below_buttons"),
        reply_markup=buttons,
    )


@callbackquery(
    filters=filters.regex("^(add_night|rm_night)$"),
    access=CallbackAccess(
        chat_id=lambda client, query: query.message.chat.id,
        privilege="can_restrict_members",
        denial="chat_status.don_t_have_enough_permission_restrict_ban_unban",
    ),
)
async def nightcb(app: Client, query: CallbackQuery):
    data = query.data
    chat_id = query.message.chat.id
    async with chat_lock(app, chat_id):
        check_night = await nightdb.find_one({"chat_id": chat_id})
        state = await read_state(app, chat_id)
        departure = state["departure"] if state else 0
        if check_night and check_night.get("departure", 0) != departure:
            check_night["paused"] = True
        if (
            check_night
            and check_night.get("bot_id", Config.BOT_ID) != bot_id(app)
            and not (
                data == "add_night"
                and check_night.get("paused")
                and not check_night.get("original_permissions")
                and "bot_id" not in check_night
            )
        ):
            return await query.answer(tr("nightmode.other_bot"), show_alert=True)
        if data == "add_night":
            if not await _can_manage_permissions(app, chat_id):
                return await query.answer(
                    tr("nightmode.bot_needs_restrict_rights"), show_alert=True
                )
            if check_night and not check_night.get("paused"):
                return await query.answer(
                    text=tr("nightmode.nightmode_has_been_already_enabled_here"),
                    show_alert=True,
                )
            if check_night and check_night.get("original_permissions"):
                await _restore_night_permissions(app, check_night)
            await nightmode_on(chat_id, bot_id(app), departure=departure)
            await query.answer()
            await query.message.reply(tr("nightmode.enabled_nightmode_for_this_chat"))
            await query.message.delete()
        elif data == "rm_night":
            if not check_night:
                return await query.answer(
                    text=tr("nightmode.nightmode_has_been_already_disabled_here"),
                    show_alert=True,
                )
            if check_night.get("original_permissions"):
                if not await _can_manage_permissions(app, chat_id):
                    return await query.answer(
                        tr("nightmode.bot_needs_restrict_rights"), show_alert=True
                    )
                await _restore_night_permissions(app, check_night)
            await nightmode_off(chat_id)
            await query.answer()
            await query.message.reply(tr("nightmode.disabled_nightmode_for_this_chat"))
            await query.message.delete()
