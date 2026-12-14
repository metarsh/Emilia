import datetime
import random

from pymongo.errors import DuplicateKeyError
from pyrogram.enums import ParseMode
from pyrogram.errors import (
    RPCError,
)

from Emilia.application import LOGGER, pgram
from Emilia.database import birthday as db
from Emilia.locales import tr
from Emilia.services.chat_lifecycle import (
    allows_delivery,
    chat_lock,
    delivery_state,
    read_state,
    reconcile_membership,
    record_destination_failure,
)
from Emilia.services.outbound import automatic_send
from Emilia.utils.client_context import bot_id
from Emilia.utils.get_user import mention_html

BIRTHDAY_WISHES = [
    tr("birthday.happy_birthday_may_day_filled_joy_laughter"),
    tr("birthday.wishing_very_happy_birthday_have_fantastic_year_ahead"),
    tr("birthday.happy_birthday_hope_all_birthday_wishes_come_true"),
    tr("birthday.many_happy_returns_day_enjoy_special_day"),
    tr("birthday.happy_birthday_may_year_bring_success_happiness"),
    tr("birthday.happy_birthday_eat_lots_cake_have_fun"),
    tr("birthday.wishing_happiest_birthdays"),
    tr("birthday.happy_birthday_shine_bright_like_diamond_today"),
]


async def _save_birthday(user_id, day, month, chat_id):
    if chat_id is None:
        return await db.set_birthday(user_id, day, month)
    async with chat_lock(pgram, chat_id):
        state = await read_state(pgram, chat_id)
        if state and not state["present"]:
            state = await reconcile_membership(pgram, chat_id)
        await db.set_birthday(
            user_id, day, month, chat_id, departure=state["departure"] if state else 0
        )


async def check_birthdays():
    from zoneinfo import ZoneInfo

    from Emilia.config import Config

    today = datetime.datetime.now(ZoneInfo(Config.TIMEZONE))
    day = today.day
    month = today.month

    checked_chats = set()
    async for b in db.get_birthdays_by_date(day, month):
        user_id = b["user_id"]
        chats = b.get("chats", [])

        wish = random.choice(BIRTHDAY_WISHES)

        # Try to get user name
        try:
            user = await pgram.get_users(user_id)
            name = user.first_name
        except (RPCError, OSError):
            name = "User"

        mention = mention_html(user_id, name, client=pgram)
        text = tr("birthday.happy_birthday", wish=wish, user_mention=mention)

        # Send to chats
        for chat_id in chats:
            if chat_id in b.get("paused_chats", []):
                continue
            async with chat_lock(pgram, chat_id):
                try:
                    if chat_id in checked_chats:
                        state = await read_state(pgram, chat_id)
                    else:
                        checked_chats.add(chat_id)
                        state = await delivery_state(pgram, chat_id)
                    if allows_delivery(state, b.get("chat_departures", {}).get(str(chat_id), 0)):
                        if await _claim_delivery(today, user_id, chat_id):
                            await automatic_send(
                                pgram,
                                chat_id,
                                "birthday",
                                pgram.send_message,
                                chat_id,
                                text,
                                parse_mode=ParseMode.HTML,
                            )
                except (RPCError, OSError) as error:
                    if not await record_destination_failure(pgram, chat_id, error):
                        LOGGER.warning("Birthday delivery failed in chat %s: %s", chat_id, error)

        # If no chats, send PM
        if not chats and await _claim_delivery(today, user_id, user_id):
            try:
                await automatic_send(pgram, user_id, "birthday", pgram.send_message, user_id, wish)
            except (RPCError, OSError) as e:
                LOGGER.error(f"Failed to send birthday PM to {user_id}: {e}")


async def _claim_delivery(today, user_id, destination):
    from Emilia.application import db as database

    key = f"birthday:{bot_id(pgram)}:{today.date().isoformat()}:{user_id}:{destination}"
    try:
        await database.scheduled_deliveries.insert_one(
            {"_id": key, "expires_at": today + datetime.timedelta(days=3)}
        )
    except DuplicateKeyError:
        return False
    return True
