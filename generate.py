"""Create a music assistant session interactively in memory and print the result once."""

import asyncio
from getpass import getpass

from pyrogram import Client


async def main():
    print("Get your Telegram API ID and hash at https://my.telegram.org.")
    api_id = int(input("Telegram API ID: ").strip())
    api_hash = getpass("Telegram API hash: ").strip()

    async with Client(
        "emilia_setup",
        api_id=api_id,
        api_hash=api_hash,
        in_memory=True,
        no_updates=True,
    ) as client:
        session = await client.export_session_string()

    print("Copy this session string into SESSION_STRING in your private .env.")
    print(session)


if __name__ == "__main__":
    asyncio.run(main())
