import asyncio

from pymongo.errors import PyMongoError
from pyrogram import Client, filters
from pyrogram.enums import ButtonStyle, ChatType
from pyrogram.errors import MessageNotModified, RPCError
from pyrogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    WebAppInfo,
)
from redis.exceptions import RedisError

from Emilia.application import LOGGER, db
from Emilia.config import Config
from Emilia.custom_filter import callbackquery, command
from Emilia.database.blocklists import blocklist_snapshot, clear_reviewed_blocklist
from Emilia.database.connection import get_settings_groups, remember_settings_group
from Emilia.database.rules import get_rules
from Emilia.locales import tr
from Emilia.services.group_setup import apply_antiflood, apply_setup, get_setup
from Emilia.ui.message import Screen
from Emilia.ui.moderation import (
    GROUPS_PER_PAGE,
    blocklist_review,
    blocklist_view,
    group_picker,
    group_settings,
)
from Emilia.ui.onboarding import (
    SetupOption,
    SetupValues,
    group_home,
    quick_setup,
    setup_data,
    setup_permissions,
    setup_saved,
)
from Emilia.ui.personal import delete_panel, is_panel, panel_id, personal_actor, personal_reply
from Emilia.utils.cb_token import stash, unstash
from Emilia.utils.chat_context import GROUP_CHAT_TYPES
from Emilia.utils.chat_status import (
    get_chat_member_cached,
    member_has_permission,
    member_is_admin,
    member_is_present,
)
from Emilia.utils.client_context import bot_id, bot_name, bot_username
from Emilia.utils.menu_guard import CallbackAccess


async def _safe_edit(callback_query: CallbackQuery, text: str, reply_markup: InlineKeyboardMarkup):
    try:
        await callback_query.message.edit_text(
            text,
            reply_markup=reply_markup,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
    except MessageNotModified:
        pass


async def _chat_title(client: Client, chat_id: int) -> str:
    try:
        chat = await client.get_chat(chat_id)
        return chat.title or str(chat_id)
    except (RPCError, OSError):
        return str(chat_id)


async def _render_starter_home(client: Client, chat_id: int):
    title = await _chat_title(client, chat_id)
    rules_text = await get_rules(chat_id)
    text = tr("group_onboarding.emilia_starter_guide_don_t_need_full_help", title=title)
    rows = [
        [
            InlineKeyboardButton(tr("help.fun"), callback_data=f"starterpm:fun:{chat_id}"),
            InlineKeyboardButton(tr("help.anime"), callback_data=f"starterpm:anime:{chat_id}"),
        ],
        [
            InlineKeyboardButton(
                tr("group_onboarding.utilities"),
                callback_data=f"starterpm:utilities:{chat_id}",
            ),
            InlineKeyboardButton(
                tr("group_onboarding.chat_with_bot_name"),
                callback_data=f"starterpm:chat:{chat_id}",
            ),
        ],
    ]
    if rules_text:
        rows.append(
            [
                InlineKeyboardButton(
                    tr("filters.rules"),
                    url=f"https://t.me/{bot_username(client)}?start=rules_{chat_id}",
                    style=ButtonStyle.PRIMARY,
                )
            ]
        )
    return text, InlineKeyboardMarkup(rows)


def _starter_back(chat_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    tr("buttons.back"),
                    callback_data=f"starterpm:home:{chat_id}",
                    style=ButtonStyle.PRIMARY,
                )
            ]
        ]
    )


async def _render_starter_fun(chat_id: int):
    text = tr("group_onboarding.fun_try_these_joke_gif_cat_truth_dare")
    return text, _starter_back(chat_id)


async def _render_starter_anime(chat_id: int):
    text = tr("group_onboarding.anime_try_these_anime_frieren_quote_browse_watch")
    return text, _starter_back(chat_id)


async def _render_starter_utilities(chat_id: int):
    text = tr("group_onboarding.utilities_try_these_id_wiki_emilia_github_torvalds")
    return text, _starter_back(chat_id)


async def _render_starter_chat(chat_id: int):
    enabled = bool(await db.chatbotto.find_one({"chat_id": chat_id}))
    if enabled:
        text = tr("group_onboarding.chat_emilia_reply_one_messages_will_reply_back")
    else:
        text = tr("group_onboarding.chat_emilia_reply_one_messages_after_admins_enable")
    return text, _starter_back(chat_id)


async def _render_starter_screen(client: Client, chat_id: int, screen: str):
    if screen == "fun":
        return await _render_starter_fun(chat_id)
    if screen == "anime":
        return await _render_starter_anime(chat_id)
    if screen == "utilities":
        return await _render_starter_utilities(chat_id)
    if screen == "chat":
        return await _render_starter_chat(chat_id)
    return await _render_starter_home(client, chat_id)


async def starter_redirect(client: Client, message, chat_id: int):
    text, keyboard = await _render_starter_home(client, chat_id)
    await message.reply_text(
        text,
        reply_markup=keyboard,
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )


@callbackquery(filters=filters.regex("^starterpm:"), access=CallbackAccess(public=True))
async def starter_pm_callback(client: Client, callback_query: CallbackQuery):
    if callback_query.message.chat.type != ChatType.PRIVATE:
        return

    data = (callback_query.data or "").split(":")
    if len(data) < 3:
        return

    action = data[1]
    chat_id = int(data[2])

    await callback_query.answer()
    text, keyboard = await _render_starter_screen(client, chat_id, action)
    await _safe_edit(callback_query, text, keyboard)


_RIGHTS = {
    "can_change_info": "ui.settings.change_info",
    "can_delete_messages": "ui.settings.delete_messages",
    "can_restrict_members": "ui.settings.ban_users",
}
_LOOKUP_ERRORS = (RPCError, OSError, TimeoutError)
_READ_ERRORS = (*_LOOKUP_ERRORS, PyMongoError, RedisError)
_WRITE_ERRORS = (PyMongoError, RedisError, TimeoutError, OSError)


async def _admin(client, chat_id: int, user_id: int):
    return await get_chat_member_cached(client, chat_id, user_id, fresh=True, strict=True)


async def _group_title(client, chat_id: int) -> str | None:
    group = await client.get_chat(chat_id)
    if group.type in GROUP_CHAT_TYPES:
        return group.title or str(chat_id)
    return None


async def send_group_onboarding(client, chat_id: int):
    screen = group_home(bot_name(client), bot_username(client), chat_id)
    return await client.send_message(chat_id, screen.text, **screen.options())


async def onboarding_redirect(client, message, chat_id: int | None):
    if chat_id is None or not message.from_user:
        return await message.reply_text(tr("ui.settings.invalid_group"))
    try:
        admin = await _admin(client, chat_id, message.from_user.id)
        if not member_is_admin(admin):
            return await message.reply_text(tr("ui.settings.admin_required"))
        title = await _group_title(client, chat_id)
        if title is None:
            return await message.reply_text(tr("ui.settings.invalid_group"))
        current, configured = await get_setup(chat_id)
        await remember_settings_group(bot_id(client), message.from_user.id, chat_id)
    except _READ_ERRORS:
        return await message.reply_text(tr("ui.settings.try_again"))
    draft = current if configured else SetupValues.for_new_group()
    await quick_setup(title, chat_id, current, draft).reply(message)


def _private_actor(query) -> bool:
    return (
        query.from_user is not None
        and query.message.chat.type == ChatType.PRIVATE
        and query.message.chat.id == query.from_user.id
    )


def _needed_bot_rights(changes) -> tuple[str, ...]:
    if SetupOption.ANTIFLOOD in changes:
        return "can_delete_messages", "can_restrict_members"
    if SetupOption.CAPTCHA in changes:
        return ("can_restrict_members",)
    return ()


async def _missing_rights(client, chat_id: int, required: tuple[str, ...]) -> tuple[str, ...]:
    if not required:
        return ()
    member = await _admin(client, chat_id, bot_id(client))
    return tuple(tr(_RIGHTS[key]) for key in required if not member_has_permission(member, key))


def _missing_admin_rights(admin, changes) -> tuple[str, ...]:
    required = []
    if SetupOption.WELCOME in changes:
        required.append("can_change_info")
    if SetupOption.ANTIFLOOD in changes or SetupOption.CAPTCHA in changes:
        required.append("can_restrict_members")
    return tuple(tr(_RIGHTS[key]) for key in required if not member_has_permission(admin, key))


@callbackquery(
    r"qs:-[0-9]{1,16}:[0-7]:[0-7]:(?:show|check|apply)$", access=CallbackAccess(public=True)
)
async def onboarding_pm_callback(client, query):
    if not _private_actor(query):
        return await query.answer()
    _, target, initial, selected, action = query.data.split(":")
    chat_id = int(target)
    baseline, draft = SetupValues.from_mask(int(initial)), SetupValues.from_mask(int(selected))
    try:
        admin = await _admin(client, chat_id, query.from_user.id)
        if not member_is_admin(admin):
            return await query.answer(tr("ui.settings.admin_required"), show_alert=True)
        title = await _group_title(client, chat_id)
        if title is None:
            return await query.answer(tr("ui.settings.invalid_group"), show_alert=True)
        if action == "show":
            await query.answer()
            return await quick_setup(title, chat_id, baseline, draft).edit(query.message)

        changes = draft.changes_since(baseline)
        if denied := _missing_admin_rights(admin, changes):
            return await query.answer(
                tr("ui.settings.user_rights", rights=", ".join(denied)), show_alert=True
            )
        if missing := await _missing_rights(client, chat_id, _needed_bot_rights(changes)):
            screen = setup_permissions(
                title,
                missing,
                retry=setup_data(chat_id, baseline, draft, "check"),
                back=setup_data(chat_id, baseline, draft, "show"),
            )
        elif action == "check":
            screen = quick_setup(title, chat_id, baseline, draft)
        else:
            if not member_is_present(await _admin(client, chat_id, bot_id(client))):
                return await query.answer(tr("ui.settings.add_bot"), show_alert=True)
            saved, current = await apply_setup(chat_id, baseline, draft)
            if not saved:
                await query.answer(tr("ui.settings.stale"), show_alert=True)
                return await quick_setup(title, chat_id, current, current).edit(query.message)
            screen = setup_saved(title, current, settings=f"gs:{chat_id}:open")
    except _WRITE_ERRORS:
        LOGGER.exception("Quick Setup write failed for %s", chat_id)
        return await query.answer(tr("ui.settings.unconfirmed"), show_alert=True)
    except _LOOKUP_ERRORS:
        return await query.answer(tr("ui.settings.try_again"), show_alert=True)
    await query.answer()
    await screen.edit(query.message)


async def _settings_hub(chat_id: int, title: str, *, dm_client=None) -> Screen:
    (values, _), entries = await asyncio.gather(get_setup(chat_id), blocklist_snapshot(chat_id))
    screen = group_settings(title, chat_id, values, len(entries))
    if dm_client:
        row = [InlineKeyboardButton("Preview", callback_data=f"gs:{chat_id}:preview")]
        if Config.MINI_APP_URL:
            row.append(
                InlineKeyboardButton(
                    "Dashboard",
                    web_app=WebAppInfo(
                        url=f"{Config.MINI_APP_URL}/settings/{bot_id(dm_client)}/{chat_id}"
                    ),
                )
            )
        screen.reply_markup.inline_keyboard.insert(-1, row)
    return screen


async def _settings_groups(client, user_id: int, page: int | None = None) -> Screen:
    groups = await get_settings_groups(bot_id(client), user_id)
    total = max(1, (len(groups) + GROUPS_PER_PAGE - 1) // GROUPS_PER_PAGE)
    number = min(page or 0, total - 1)

    async def visible(chat_id: int):
        try:
            if member_is_admin(await _admin(client, chat_id, user_id)):
                return await _group_title(client, chat_id)
        except _LOOKUP_ERRORS:
            pass
        return None

    items = groups[number * GROUPS_PER_PAGE : (number + 1) * GROUPS_PER_PAGE]
    names = await asyncio.gather(*(visible(chat_id) for chat_id in items))
    available = [(chat_id, name) for chat_id, name in zip(items, names, strict=True) if name]
    if page is None and len(groups) == 1 and available:
        return await _settings_hub(*available[0], dm_client=client)
    return group_picker(available, number, total)


async def settings_redirect(client, message, chat_id: int | None):
    if not message.from_user:
        return
    actor = message.from_user.id
    try:
        if chat_id is None:
            screen = await _settings_groups(client, actor)
        else:
            if not member_is_admin(await _admin(client, chat_id, actor)):
                return await message.reply_text(tr("ui.settings.admin_required"))
            title = await _group_title(client, chat_id)
            if title is None:
                return await message.reply_text(tr("ui.settings.invalid_group"))
            await remember_settings_group(bot_id(client), actor, chat_id)
            screen = await _settings_hub(chat_id, title, dm_client=client)
    except _READ_ERRORS:
        return await message.reply_text(tr("ui.settings.try_again"))
    await screen.reply(message)


@callbackquery(r"gs:groups(?::[0-9]{1,4})?$", access=CallbackAccess(public=True))
async def group_selector_callback(client, query):
    if is_panel(query.message) and personal_actor(query):
        await query.answer()
        return await delete_panel(query.message)
    if not _private_actor(query):
        return await query.answer()
    _, _, *parts = query.data.split(":")
    try:
        screen = await _settings_groups(
            client,
            query.from_user.id,
            int(parts[0]) if parts else None,
        )
    except _READ_ERRORS:
        return await query.answer(tr("ui.settings.try_again"), show_alert=True)
    await query.answer()
    await screen.edit(query.message)


@command("settings", description="Open this group’s settings in private.")
async def settings_command(client, message):
    if message.chat.type == ChatType.PRIVATE:
        return await settings_redirect(client, message, None)
    if message.chat.type not in GROUP_CHAT_TYPES:
        return
    if not message.from_user or message.sender_chat:
        return await personal_reply(message, "", start=f"settings_{message.chat.id}")
    chat_id = message.chat.id
    if not member_is_admin(await _admin(client, chat_id, message.from_user.id)):
        return await personal_reply(message, tr("ui.settings.admin_required"), start=None)
    await remember_settings_group(bot_id(client), message.from_user.id, chat_id)
    screen = await _settings_hub(chat_id, message.chat.title)
    await personal_reply(message, screen.text, start=f"settings_{chat_id}", **screen.options())


@callbackquery(
    r"gs:-[0-9]{1,16}:(?:open|preview|review|check|list:[0-9]{1,3}|clear:[0-9]{1,3}|toggle:(?:welcome|antiflood|captcha):[01])$",
    access=CallbackAccess(public=True),
)
async def group_settings_callback(client, query):
    if not personal_actor(query):
        return await query.answer()
    _, target, action, *args = query.data.split(":")
    chat_id = int(target)
    if is_panel(query.message) and query.message.chat.id != chat_id:
        return await query.answer()
    stale = False
    try:
        admin = await _admin(client, chat_id, query.from_user.id)
        if not member_is_admin(admin):
            return await query.answer(tr("ui.settings.admin_required"), show_alert=True)
        title = await _group_title(client, chat_id)
        if title is None:
            return await query.answer(tr("ui.settings.invalid_group"), show_alert=True)
        owner = member_has_permission(admin, owner=True)
        if action == "preview" and not is_panel(query.message):
            from Emilia.ui.settings_widget import send_preview

            values, _ = await get_setup(chat_id)
            await send_preview(client, query.from_user.id, title, values)
            return await query.answer()
        if action in {"review", "list"}:
            entries = await blocklist_snapshot(chat_id)
            screen = blocklist_view(
                title, chat_id, entries, int(args[0]) if args else 0, owner=owner
            )
        elif action == "clear":
            if not owner:
                return await query.answer(tr("ui.settings.owner_required"), show_alert=True)
            entries = await blocklist_snapshot(chat_id)
            if not entries:
                return await query.answer(tr("ui.settings.no_entries"), show_alert=True)
            token = await stash(
                {
                    "action": "clear_blocklist",
                    "target": chat_id,
                    "entries": entries,
                    "page": int(args[0]),
                },
                ttl=900,
                client=client,
                user_id=query.from_user.id,
                chat_id=query.message.chat.id,
                message_id=panel_id(query.message),
            )
            screen = blocklist_review(
                title,
                len(entries),
                confirm=f"gsc:{token}:clear",
                cancel=f"gsc:{token}:cancel",
            )
        elif action == "toggle":
            option, enabled = SetupOption(args[0]), args[1] == "1"
            if denied := _missing_admin_rights(admin, {option}):
                return await query.answer(
                    tr("ui.settings.user_rights", rights=", ".join(denied)), show_alert=True
                )
            if missing := await _missing_rights(client, chat_id, _needed_bot_rights({option})):
                screen = setup_permissions(
                    title,
                    missing,
                    retry=f"gs:{chat_id}:check",
                    back=f"gs:{chat_id}:open",
                )
            else:
                if option is SetupOption.ANTIFLOOD:
                    stale = await apply_antiflood(chat_id, enabled) != enabled
                else:
                    original, _ = await get_setup(chat_id)
                    saved, _ = await apply_setup(
                        chat_id, original, original.choose(option, enabled)
                    )
                    stale = not saved
                screen = await _settings_hub(
                    chat_id, title, dm_client=None if is_panel(query.message) else client
                )
        else:
            screen = await _settings_hub(
                chat_id, title, dm_client=None if is_panel(query.message) else client
            )
    except _WRITE_ERRORS:
        LOGGER.exception("Group settings failed for %s", chat_id)
        return await query.answer(tr("ui.settings.try_again"), show_alert=True)
    except _LOOKUP_ERRORS:
        return await query.answer(tr("ui.settings.try_again"), show_alert=True)
    if stale:
        await query.answer(tr("ui.settings.stale"), show_alert=True)
    else:
        await query.answer()
    await screen.edit(query.message)


@callbackquery(r"gsc:[A-Za-z0-9_-]{16}:(?:clear|cancel)$", access=CallbackAccess(public=True))
async def confirm_group_blocklist(client, query):
    if not personal_actor(query):
        return await query.answer()
    origin = {
        "client": client,
        "user_id": query.from_user.id,
        "chat_id": query.message.chat.id,
        "message_id": panel_id(query.message),
    }
    _, token, action = query.data.split(":")
    try:
        reviewed = await unstash(token, **origin)
        if not reviewed or reviewed.get("action") != "clear_blocklist":
            return await query.answer(tr("ui.settings.expired_review"), show_alert=True)
        chat_id = reviewed["target"]
        admin = await _admin(client, chat_id, query.from_user.id)
        if not member_is_admin(admin):
            return await query.answer(tr("ui.settings.admin_required"), show_alert=True)
        if action == "clear" and not member_has_permission(admin, owner=True):
            return await query.answer(tr("ui.settings.owner_required"), show_alert=True)
        title = await _group_title(client, chat_id)
        if title is None:
            return await query.answer(tr("ui.settings.invalid_group"))
        if not await unstash(token, **origin, consume=True):
            return await query.answer(tr("ui.settings.expired_review"), show_alert=True)
        cleared = action == "clear" and await clear_reviewed_blocklist(chat_id, reviewed["entries"])
        entries = await blocklist_snapshot(chat_id)
    except _WRITE_ERRORS:
        LOGGER.exception("Blocklist confirmation failed")
        return await query.answer(tr("ui.settings.unconfirmed"), show_alert=True)
    except _LOOKUP_ERRORS:
        return await query.answer(tr("ui.settings.try_again"), show_alert=True)
    if action == "cancel":
        await query.answer()
    else:
        await query.answer(
            tr("ui.settings.cleared" if cleared else "ui.settings.changed_blocklist"),
            show_alert=not cleared,
        )
    await blocklist_view(
        title, chat_id, entries, reviewed["page"], owner=member_has_permission(admin, owner=True)
    ).edit(query.message)
