from pyrogram import Client
from pyrogram.types import MessageReactionUpdated

from Emilia.utils.reaction_updates import _handle_message_reaction
from Emilia.utils.tg_safe import flood_safe


@Client.on_message_reaction(group=4)
async def moderate_reaction(client: Client, update: MessageReactionUpdated):
    await flood_safe(lambda: _handle_message_reaction(client, update))
