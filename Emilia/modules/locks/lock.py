from Emilia.custom_filter import command
from Emilia.locales import tr
from Emilia.modules.locks.lock_map import LocksMap
from Emilia.services.chat_permissions import update_group_locks
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import check_bot, check_user
from Emilia.utils.decorators import anonadmin_checker


@command("lock", chat_scope="group", allow_connected=True)
@anonadmin_checker
async def lock(client, message):
    return await change_locks(client, message, enabled=True)


async def change_locks(client, message, *, enabled):
    action = "lock" if enabled else "unlock"
    args = list(dict.fromkeys(message.command[1:]))
    actor_rights = (
        ["can_change_info", "can_restrict_members"] if "all" in args else "can_change_info"
    )
    if not await check_user(message, privileges=actor_rights):
        return
    if not args:
        return await message.reply(tr(f"{action}.you_haven_t_specified_a_type_to"))
    unknown = [name for name in args if name not in LocksMap.__members__]
    if unknown:
        text = tr(f"{action}.unknown_{action}_types")
        return await message.reply(
            text + "".join(f"• {name}\n" for name in unknown) + tr("lock.check_locktypes")
        )

    if enabled and args != ["all"]:
        rights = ["can_delete_messages", "can_restrict_members"]
    else:
        rights = ["can_restrict_members"] if "all" in args else []
    if rights and not await check_bot(message, privileges=rights):
        return

    items = [LocksMap[name].value for name in args]
    changed = await update_group_locks(client, effective_chat_id(message), items, enabled=enabled)
    if not changed:
        args.remove("all")
        await message.reply(tr("unlock.all_items_are_already_unlocked"))
        if not args:
            return
    label = "Locked" if enabled else "Unlocked"
    if len(args) == 1:
        return await message.reply(f"{label} `{args[0]}`.")
    return await message.reply(f"{label}:\n" + "".join(f"• `{name}`\n" for name in args))
