from urllib.parse import quote

from pyrogram.errors import ChatWriteForbidden
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from Emilia.custom_filter import command
from Emilia.locales import tr
from Emilia.utils.command_help import reply_usage
from Emilia.utils.http import get


async def get_ud_definition(text):
    url = "https://api.urbandictionary.com/v0/define"
    response = await get(url, params={"term": text})
    if response.status == 200:
        data = response.json()
        if "list" in data and data["list"]:
            return data["list"][0]
    return None


@command("ud", disable=True)
async def ud_command(client, message):
    words = (message.text or "").split(" ")

    if len(words) != 2:
        await reply_usage(message)
        return

    text = words[1]
    result = await get_ud_definition(text)

    if result:
        definition = result["definition"]
        example = result["example"]

        reply_text = (
            (f"**{text}**\n\n{definition}\n\n__{example}__").replace("[", "").replace("]", "")
        )
    else:
        reply_text = tr("findanime.no_results_found")

    search_url = f"https://www.google.com/search?q={text}"
    buttons = InlineKeyboardMarkup([[InlineKeyboardButton(tr("ud.google_it"), url=search_url)]])

    try:
        await message.reply_text(reply_text, reply_markup=buttons)
    except ChatWriteForbidden:
        await message.reply_text(reply_text)


async def definition_for(word):
    escaped = quote(word, safe="")
    response = await get(f"https://api.dictionaryapi.dev/api/v2/entries/en/{escaped}")
    if response.status == 404:
        return None
    response.raise_for_status()
    try:
        return response.json()[0]["meanings"][0]["definitions"][0]["definition"]
    except (TypeError, IndexError, KeyError):
        return None


@command("define", disable=True)
async def define_command(client, message):
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2:
        return await reply_usage(message)

    definition = await definition_for(args[1])
    if not definition:
        return await message.reply_text(tr("ud.no_results_found"))
    await message.reply_text(
        tr(
            "ud.define_command_user_input_definition",
            user_input=args[1].capitalize(),
            definition=definition,
        )
    )
