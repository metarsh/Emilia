from pyrogram import Client, filters
from pyrogram.types import CallbackQuery

from Emilia.custom_filter import callbackquery, command
from Emilia.database.notes import ClearAllNotes, ClearNote, NoteList, isNoteExist
from Emilia.locales import tr
from Emilia.utils.chat_context import effective_chat_id
from Emilia.utils.chat_status import check_admins
from Emilia.utils.command_help import reply_usage
from Emilia.utils.confirmation import apply_chat_reset, confirm_chat_reset
from Emilia.utils.decorators import anonadmin_checker
from Emilia.utils.menu_guard import CallbackAccess


@command("clear", allow_connected=True)
@anonadmin_checker
async def Clear_Note(client, message):
    chat_id = effective_chat_id(message)

    if not await check_admins(message, privileges=None):
        return

    command = message.text.split(" ")
    if len(command) == 1:
        await reply_usage(message, Clear_Note)
        return

    note_name = command[1].lower()

    if await isNoteExist(chat_id, note_name):
        await message.reply(tr("clear_note.ve_removed_note", note_name=note_name))
        await ClearNote(chat_id, note_name)

    else:
        await message.reply(tr("clear_note.you_haven_t_saved_a_note_with"))


@command("clearall", allow_connected=True)
@anonadmin_checker(owner_only=True)
async def ClearAll_Note(client, message):
    return await confirm_chat_reset(
        client,
        message,
        action="clear_notes",
        prefix="clearallnotes",
        prompt="clear_note.are_you_sure_you_want_to_clear",
        label="clear_note.delete_all_notes",
        denied="clear_note.only_owner_can_execute_this_command",
        find_items=NoteList,
        empty="clear_note.no_notes",
    )


@callbackquery(filters=filters.regex("^clearallnotes[yn]_"), access=CallbackAccess(public=True))
async def ClearAllCallback(client: Client, callback_query: CallbackQuery):
    await apply_chat_reset(
        client,
        callback_query,
        action="clear_notes",
        affirmative="clearallnotesy",
        reset=ClearAllNotes,
        success="clear_note.deleted_all_chat_notes",
    )
