import re
import secrets
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

from Emilia.application import db
from Emilia.locales import tr
from Emilia.services.mutations import mutation_claim
from Emilia.utils.client_context import bot_id
from Emilia.utils.menu_guard import CallbackAccess
from Emilia.utils.tasks import finish_cleanup

MAX_ATTEMPTS = 3
PUZZLE_TTL = timedelta(minutes=15)


def _key(client, chat_id, user_id):
    return f"{bot_id(client)}:{chat_id}:{user_id}"


async def preserve_pending(database):
    await database.captcha_challenges.update_many(
        {
            "expires_at": {"$gt": datetime.now(UTC)},
            "stage": {"$in": ["button", "text", "math", "rules"]},
        },
        [{"$set": {"puzzle_until": "$expires_at"}}, {"$unset": "expires_at"}],
    )


def pending_for(client, user_id):
    return {"bot_id": bot_id(client), "user_id": user_id, "expires_at": None}


async def has_pending(client, user_id):
    return (
        await db.captcha_challenges.find_one(pending_for(client, user_id), {"_id": 1}) is not None
    )


async def pending_page(client, user_id, offset, limit):
    return (
        await db.captcha_challenges.find(
            pending_for(client, user_id), {"token": 1, "chat_title": 1, "chat_id": 1}
        )
        .sort("chat_id", 1)
        .skip(offset)
        .limit(limit)
        .to_list(length=limit)
    )


async def recover(client, user_id, token):
    return await db.captcha_challenges.find_one({**pending_for(client, user_id), "token": token})


def puzzle_stale(challenge):
    until = challenge.get("puzzle_until")
    return bool(challenge.get("rendered")) and (not until or until <= datetime.now(UTC))


def start_payload(message):
    parts = (message.text or "").split(maxsplit=1)
    match = (
        re.fullmatch(r"captcha_(button|text|math)_(?:(\d+)_(-?\d+)_)?([A-Za-z0-9_-]{16})", parts[1])
        if len(parts) == 2
        else None
    )
    if match:
        mode, user, chat, token = match.groups()
        return mode, int(user) if user else None, int(chat) if chat else None, token
    return None


async def from_link(client, message, payload):
    _, user_id, chat_id, token = payload
    if user_id is not None and user_id != message.from_user.id:
        await message.reply(tr("text_captcha.this_wasn_t_for_you"))
        return None
    query = {
        "bot_id": bot_id(client),
        "token": token,
        "expires_at": None,
    }
    if chat_id is not None:
        query["chat_id"] = chat_id
    challenge = await db.captcha_challenges.find_one(query)
    if not challenge or challenge["source"] != "member" or challenge["mode"] != payload[0]:
        await message.reply(tr("captcha.expired_prompt"))
        return None
    if challenge["user_id"] != message.from_user.id:
        await message.reply(tr("text_captcha.this_wasn_t_for_you"))
        return None
    if await busy(challenge):
        await message.reply(tr("captcha.processing"))
        return None
    return challenge


def _state(challenge, claimed):
    return {
        "_id": challenge["_id"],
        "token": challenge["token"],
        "claimed": claimed,
        "claim_until": challenge.get("claim_until"),
        "stage": challenge["stage"],
        "expires_at": None,
        "attempts": challenge["attempts"],
        "answer": challenge.get("answer"),
        "prompt_chat_id": challenge.get("prompt_chat_id"),
        "prompt_message_id": challenge.get("prompt_message_id"),
    }


async def begin(
    client,
    chat_id,
    user_id,
    mode,
    *,
    welcome_id=0,
    source="member",
    guardian_id=None,
    request_mode=None,
    rules=False,
    private_chat_id=None,
    chat_title=None,
):
    if mode not in {"button", "text", "math", "rules"}:
        raise ValueError("Unknown CAPTCHA mode")
    challenge = {
        "_id": _key(client, chat_id, user_id),
        "bot_id": bot_id(client),
        "chat_id": chat_id,
        "user_id": user_id,
        "private_chat_id": private_chat_id or user_id,
        "chat_title": chat_title,
        "token": secrets.token_urlsafe(12),
        "welcome_id": welcome_id,
        "source": source,
        "guardian_id": guardian_id,
        "request_mode": request_mode,
        "stage": mode,
        "mode": mode,
        "rules": rules,
        "attempts": 0,
        "claimed": False,
        "created_at": datetime.now(UTC),
    }
    await db.captcha_challenges.replace_one({"_id": challenge["_id"]}, challenge, upsert=True)
    return challenge


async def get(client, chat_id, user_id):
    return await db.captcha_challenges.find_one(
        {
            "_id": _key(client, chat_id, user_id),
            "expires_at": None,
            "claimed": False,
        }
    )


async def bind_prompt(challenge, message, *, stage=None, **changes):
    changes.update(
        prompt_chat_id=message.chat.id,
        prompt_message_id=message.id,
        claimed=False,
        claim_until=None,
    )
    if stage:
        changes["stage"] = stage
    result = await db.captcha_challenges.update_one(
        _state(challenge, challenge.get("claimed", False)),
        {"$set": changes},
    )
    if not result.matched_count:
        return False
    challenge.update(changes)
    return True


async def publish_prompt(challenge, message, markup, **changes):
    previous = challenge.copy()
    if not await bind_prompt(challenge, message, **changes):
        return False
    try:
        await message.edit_reply_markup(markup)
        message.reply_markup = markup
    except BaseException:
        # Keep the previous prompt usable if Telegram rejects the new keyboard.
        # The state selector prevents reverting a challenge already being consumed.
        fields = set(changes) | {"prompt_chat_id", "prompt_message_id", "claimed", "claim_until"}
        previous_fields = {key: previous[key] for key in fields if key in previous}
        new_fields = dict.fromkeys(fields - previous.keys(), "")
        rollback = {"$set": previous_fields}
        if new_fields:
            rollback["$unset"] = new_fields
        result = await finish_cleanup(
            db.captcha_challenges.update_one(_state(challenge, False), rollback)
        )
        if result.matched_count:
            challenge.clear()
            challenge.update(previous)
        raise
    return True


async def pending_welcome(client, chat_id, message_id):
    return (
        await db.captcha_challenges.find_one(
            {
                "bot_id": bot_id(client),
                "chat_id": chat_id,
                "welcome_id": message_id,
                "expires_at": None,
            },
            {"_id": 1},
        )
        is not None
    )


async def verifying_join_request(client, chat_id, user_id):
    now = datetime.now(UTC)
    result = await db.captcha_challenges.update_one(
        {
            "_id": _key(client, chat_id, user_id),
            "source": "join_request",
            "approving": True,
            "joined": {"$ne": True},
            "claim_until": {"$gt": now},
            "$or": [{"expires_at": None}, {"expires_at": {"$gt": now}}],
        },
        {"$set": {"joined": True}},
    )
    return bool(result.modified_count)


async def from_prompt(client, user_id, token, message, stages):
    if not message or not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16}", token):
        return None
    challenge = await db.captcha_challenges.find_one(
        {
            "bot_id": bot_id(client),
            "user_id": user_id,
            "token": token,
            "expires_at": None,
        }
    )
    if (
        not challenge
        or challenge["stage"] not in stages
        or challenge.get("prompt_chat_id") != message.chat.id
        or challenge.get("prompt_message_id") != message.id
    ):
        return None
    return challenge


class CaptchaAccess(CallbackAccess):
    """Authorize against the exact prompt saved before publishing its keyboard."""

    async def allows(self, client, query, *, notify=True):
        async def deny(key):
            if notify:
                await query.answer(tr(key), show_alert=True)
            return False

        message = query.message
        if (
            not message
            or not message.chat
            or not query.from_user
            or getattr(message, "forward_origin", None)
            or getattr(message, "empty", False)
            or (message.from_user and message.from_user.id != bot_id(client))
        ):
            return await deny("captcha.expired_prompt")

        # Each handler's anchored regex already checked the token and index syntax.
        prefix, _, payload = query.data.partition("_")
        token, _, index = payload.partition(":")
        challenge = await db.captcha_challenges.find_one(
            {
                "bot_id": bot_id(client),
                "token": token,
                "expires_at": None,
                "prompt_chat_id": message.chat.id,
                "prompt_message_id": message.id,
            }
        )
        if not challenge or challenge["stage"] == "approved":
            return await deny("captcha.expired_prompt")
        if challenge["user_id"] != query.from_user.id:
            return await deny("button_captcha.this_button_isn_t_made_for_you")
        stage = challenge["stage"]
        joining = challenge["source"] == "join_request"
        if stage == "button":
            valid = prefix == ("cjrcap" if joining else "captcha") and (
                joining or not challenge["rules"]
            )
        elif stage == "rules":
            valid = prefix == "captcharule" or (joining and prefix == "cjrrul")
        else:
            valid = (
                stage in {"text", "math"}
                and prefix == "textc"
                and index in {str(i) for i in range(len(challenge.get("choices", [])))}
            )
        if not valid:
            return await deny("captcha.expired_prompt")
        if await busy(challenge):
            return await deny("captcha.processing")
        query._captcha_challenge = challenge
        return True


async def busy(challenge):
    if not challenge["claimed"]:
        return False
    # A worker can die between claiming and releasing a prompt. Only reclaim
    # its exact lease, so a late callback cannot release a newer worker's claim.
    until = challenge.get("claim_until")
    if until and until > datetime.now(UTC):
        return True
    await release(challenge)
    return challenge["claimed"]


async def mark_approving(challenge):
    # Rendering a puzzle and recording wrong answers also claim the row.
    # Only the actual approval may suppress the member-join challenge.
    result = await db.captcha_challenges.update_one(
        _state(challenge, True), {"$set": {"approving": True}}
    )
    return bool(result.matched_count)


async def is_current(challenge):
    return await db.captcha_challenges.find_one(_state(challenge, True), {"_id": 1}) is not None


async def claim(challenge):
    until = datetime.now(UTC) + timedelta(minutes=2)
    result = await db.captcha_challenges.update_one(
        _state(challenge, False),
        {"$set": {"claimed": True, "claim_until": until}},
    )
    if not result.modified_count:
        return False
    challenge.update(claimed=True, claim_until=until)
    return True


async def release(challenge, **changes):
    result = await db.captcha_challenges.update_one(
        {
            "_id": challenge["_id"],
            "token": challenge["token"],
            "claimed": True,
            "claim_until": challenge.get("claim_until"),
        },
        {"$set": {"claimed": False, "claim_until": None, "approving": False, **changes}},
    )
    if result.matched_count:
        challenge.update(claimed=False, claim_until=None, **changes)


async def remove(challenge):
    await db.captcha_challenges.delete_one(
        {
            "_id": challenge["_id"],
            "token": challenge["token"],
            "claim_until": challenge.get("claim_until"),
        }
    )


async def clear_guardian(challenge):
    result = await db.captcha_challenges.update_one(
        {"_id": challenge["_id"], "token": challenge["token"]},
        {"$set": {"guardian_id": None}},
    )
    if result.matched_count:
        challenge["guardian_id"] = None


async def left_restricted(client, chat_id, user_id):
    key = _key(client, chat_id, user_id)
    await db.captcha_challenges.replace_one(
        {"_id": key, "source": "member"},
        {
            "_id": key,
            "bot_id": bot_id(client),
            "chat_id": chat_id,
            "source": "departed",
            "token": secrets.token_urlsafe(12),
        },
    )


async def retained_mute(client, chat_id, user_id):
    return (
        await db.captcha_challenges.find_one(
            {"_id": _key(client, chat_id, user_id), "source": "departed"}, {"_id": 1}
        )
        is not None
    )


async def bot_left(client, chat_id):
    await db.captcha_challenges.delete_many({"bot_id": bot_id(client), "chat_id": chat_id})


async def invalidate(client, chat_id, user_id):
    await db.captcha_challenges.delete_one({"_id": _key(client, chat_id, user_id)})


def member_restriction_claim(chat_id, user_id):
    return mutation_claim(db.workflow_claims, f"member-restriction:{chat_id}:{user_id}")


async def complete(client, challenge, *, claimed=False):
    from Emilia.modules.greetings.utils.actions import passedAction

    if not claimed and not await claim(challenge):
        return False
    try:
        guard = (
            member_restriction_claim(challenge["chat_id"], challenge["user_id"])
            if challenge["source"] == "member"
            else nullcontext()
        )
        async with guard:
            if not await is_current(challenge):
                return False
            await passedAction(
                client,
                challenge["chat_id"],
                challenge["user_id"],
                challenge["welcome_id"],
                source=challenge["source"],
                challenge=challenge,
            )
            if challenge["source"] == "join_request":
                # The membership update may arrive after Telegram acknowledges approval.
                await db.captcha_challenges.update_one(
                    _state(challenge, True),
                    {
                        "$set": {
                            "stage": "approved",
                            "expires_at": min(
                                challenge["claim_until"], datetime.now(UTC) + timedelta(seconds=30)
                            ),
                        }
                    },
                )
            else:
                await remove(challenge)
    except BaseException:
        await finish_cleanup(release(challenge))
        raise
    return True
