import random

from Emilia.custom_filter import command
from Emilia.utils.http import get

_MEME_SUBREDDITS = (
    "Animemes",
    "lostpause",
    "LoliMemes",
    "cleananimemes",
    "animememes",
    "goodanimemes",
    "AnimeFunny",
    "dankmemes",
    "teenagers",
    "shitposting",
    "Hornyjail",
    "wholesomememes",
    "cursedcomments",
)


async def _reply_meme(message, subreddit):
    response = await get(f"https://meme-api.com/gimme/{subreddit}")
    response.raise_for_status()
    meme = response.json()
    await message.reply_photo(meme["url"], caption=meme["title"])


@command("memes", disable=True)
async def memes(client, message):
    await _reply_meme(message, random.choice(_MEME_SUBREDDITS))


@command("dank", disable=True)
async def dank(client, message):
    await _reply_meme(message, "dankmemes")


@command("lolimeme", disable=True)
async def lolimeme(client, message):
    await _reply_meme(message, "LoliMemes")


@command("hornyjail", disable=True)
async def hornyjail(client, message):
    await _reply_meme(message, "Hornyjail")


@command("wmeme", disable=True)
async def wmeme(client, message):
    await _reply_meme(message, "wholesomememes")


@command("pewds", disable=True)
async def pewds(client, message):
    await _reply_meme(message, "PewdiepieSubmissions")


@command("hmeme", disable=True)
async def hmeme(client, message):
    await _reply_meme(message, "hornyresistance")


@command("teen", disable=True)
async def teen(client, message):
    await _reply_meme(message, "teenagers")


@command("fbi", disable=True)
async def fbi(client, message):
    await _reply_meme(message, "FBI_Memes")


@command("shitposting", disable=True)
async def shitposting(client, message):
    await _reply_meme(message, "shitposting")


@command("cursed", disable=True)
async def cursed(client, message):
    await _reply_meme(message, "cursedcomments")
