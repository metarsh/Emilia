# greetings (goodbye, welcome, captcha)

from Emilia.application import db
from Emilia.database.common import atomic_upsert
from Emilia.locales import tr

welcome = db.welcome

DEFAUT_WELCOME = tr("welcome.hey_there_welcome_how")
DEFAUT_GOODBYE = tr("welcome.left_chat")


async def _set_greeting(chat_id, kind, content, text, data_type, *, defaults=None):
    key = f"{kind}_message"
    update = {
        "$set": {f"{key}.content": content, f"{key}.text": text, f"{key}.data_type": data_type}
    }
    if defaults is not None:
        update["$setOnInsert"] = defaults
    await atomic_upsert(welcome, {"chat_id": chat_id}, update)


async def _unset_greeting(chat_id, kind):
    fields = dict.fromkeys(
        (f"{kind}_message.{field}" for field in ("content", "text", "data_type")), 1
    )
    await welcome.update_one({"chat_id": chat_id}, {"$unset": fields})


async def _get_greeting(chat_id, kind):
    field = f"{kind}_message"
    doc = await welcome.find_one({"chat_id": chat_id}, {"_id": 0, field: 1})
    greeting = (doc or {}).get(field)
    if greeting and "text" in greeting:
        return greeting.get("content"), greeting.get("text"), greeting.get("data_type")
    return None


async def _greeting_flag(chat_id, field, default):
    doc = await welcome.find_one({"chat_id": chat_id}, {"_id": 0, field: 1})
    return doc.get(field, default) if doc else default


async def SetWelcome(chat_id, Content, Text, DataType, *, private=False):
    await _set_greeting(
        chat_id,
        "private_welcome" if private else "welcome",
        Content,
        Text,
        DataType,
        defaults={"welcome": True, "clean_service": False},
    )


async def UnSetWelcome(chat_id, *, private=False):
    await _unset_greeting(chat_id, "private_welcome" if private else "welcome")


async def set_welcome_audience(chat_id, audience):
    if audience not in {"public", "private", "both"}:
        raise ValueError("Unknown welcome audience")
    await atomic_upsert(
        welcome, {"chat_id": chat_id}, {"$set": {"welcome": True, "welcome_audience": audience}}
    )


async def welcome_delivery(chat_id):
    doc = (
        await welcome.find_one(
            {"chat_id": chat_id},
            {
                "welcome": 1,
                "welcome_audience": 1,
                "welcome_message": 1,
                "private_welcome_message": 1,
            },
        )
        or {}
    )

    def greeting(key):
        saved = doc.get(key)
        if saved and "text" in saved:
            return saved.get("content"), saved["text"], saved.get("data_type")
        return None

    public = greeting("welcome_message")
    return (
        doc.get("welcome", True),
        doc.get("welcome_audience", "public"),
        public,
        greeting("private_welcome_message") or public,
    )


async def GetWelcome(chat_id):
    return await _get_greeting(chat_id, "welcome")


async def SetWelcomeMessageOnOff(chat_id, welcome_message):
    await atomic_upsert(welcome, {"chat_id": chat_id}, {"$set": {"welcome": welcome_message}})


async def GetWelcomemessageOnOff(chat_id) -> bool:
    return await _greeting_flag(chat_id, "welcome", True)


async def get_welcome_and_captcha(chat_id):
    settings = await welcome.find_one(
        {"chat_id": chat_id}, {"_id": 0, "welcome": 1, "captcha._captcha": 1}
    )
    settings = settings or {}
    return settings.get("welcome", True), (settings.get("captcha") or {}).get("_captcha") is True


async def SetGoodBye(chat_id, Content, Text, DataType):
    await _set_greeting(chat_id, "goodbye", Content, Text, DataType)


async def UnSetGoodbye(chat_id):
    await _unset_greeting(chat_id, "goodbye")


async def GetGoobye(chat_id):
    return await _get_greeting(chat_id, "goodbye")


async def SetGoodbyeMessageOnOff(chat_id, goodbye_message):
    await atomic_upsert(welcome, {"chat_id": chat_id}, {"$set": {"goodbye": goodbye_message}})


async def GetGoodbyemessageOnOff(chat_id) -> bool:
    return await _greeting_flag(chat_id, "goodbye", True)


async def SetCleanService(chat_id, clean_service):
    await atomic_upsert(welcome, {"chat_id": chat_id}, {"$set": {"clean_service": clean_service}})


async def GetCleanService(chat_id) -> bool:
    doc = await welcome.find_one({"chat_id": chat_id}, {"_id": 0, "clean_service": 1})
    return doc.get("clean_service", False) if doc else False


async def SetCleanWelcome(chat_id, clean_welcome):
    await atomic_upsert(
        welcome,
        {"chat_id": chat_id},
        {"$set": {"clean_welcome": clean_welcome, "clean_welcome_message": None}},
    )


async def SetCleanWelcomeMessage(chat_id, message_id):
    await welcome.update_one({"chat_id": chat_id}, {"$set": {"clean_welcome_message": message_id}})


async def GetCleanWelcome(chat_id) -> bool:
    doc = await welcome.find_one({"chat_id": chat_id}, {"_id": 0, "clean_welcome": 1})
    return doc.get("clean_welcome", True) if doc else True


async def GetCleanWelcomeMessage(chat_id):
    doc = await welcome.find_one({"chat_id": chat_id}, {"_id": 0, "clean_welcome_message": 1})
    return doc.get("clean_welcome_message") if doc else None


async def SetCaptcha(chat_id, captcha):
    await atomic_upsert(welcome, {"chat_id": chat_id}, {"$set": {"captcha._captcha": captcha}})


async def isGetCaptcha(chat_id) -> bool:
    return (
        await welcome.find_one({"chat_id": chat_id, "captcha._captcha": True}, {"_id": 1})
        is not None
    )


async def GetCaptchaSettings(chat_id):
    doc = await welcome.find_one(
        {"chat_id": chat_id},
        {
            "_id": 0,
            "captcha.captcha_mode": 1,
            "captcha.captcha_text": 1,
            "captcha.captcha_kick_time": 1,
        },
    )
    return _captcha_settings((doc or {}).get("captcha") or {})


def _captcha_settings(settings):
    mode = settings.get("captcha_mode")
    if mode is None:
        mode = "button"
    elif mode not in {"button", "text", "math"}:
        raise ValueError("Unknown CAPTCHA mode")
    label = settings.get("captcha_text") or tr("welcome.click_here_prove_re_human")
    return mode, label, settings.get("captcha_kick_time")


async def get_captcha_policy(chat_id, user_id):
    cursor = await welcome.aggregate(
        [
            {"$match": {"chat_id": chat_id}},
            {"$limit": 1},
            {
                "$project": {
                    "_id": 0,
                    "captcha._captcha": 1,
                    "captcha.captcha_mode": 1,
                    "captcha.captcha_text": 1,
                    "verified": {
                        "$in": [
                            {"$literal": user_id},
                            {"$ifNull": ["$captcha.verified_users", []]},
                        ]
                    },
                    "reCaptcha": 1,
                    "rule_captcha": 1,
                }
            },
        ]
    )
    docs = await cursor.to_list(length=1)
    doc = docs[0] if docs else {}
    settings = doc.get("captcha") or {}
    mode, label, _ = _captcha_settings(settings)
    return {
        "enabled": bool(settings.get("_captcha")),
        "mode": mode,
        "label": label,
        "verified": bool(doc.get("verified")),
        "reverify": bool(doc.get("reCaptcha")),
        "rules": bool(doc.get("rule_captcha")),
    }


async def SetCaptchaText(chat_id, captcha_text):
    await atomic_upsert(
        welcome, {"chat_id": chat_id}, {"$set": {"captcha.captcha_text": captcha_text}}
    )


async def SetCaptchaMode(chat_id, captcha_mode):
    if captcha_mode not in {"button", "text", "math"}:
        raise ValueError("Unknown CAPTCHA mode")
    await atomic_upsert(
        welcome, {"chat_id": chat_id}, {"$set": {"captcha.captcha_mode": captcha_mode}}
    )


async def DeleteUsercaptchaData(chat_id, user_id):
    await welcome.update_one(
        {"chat_id": chat_id},
        {"$pull": {"captcha.users_welcomeIDs": {"user_id": user_id}}},
    )


async def AppendVerifiedUsers(chat_id, user_id):
    await atomic_upsert(
        welcome, {"chat_id": chat_id}, {"$addToSet": {"captcha.verified_users": user_id}}
    )


async def setReCaptcha(chat_id: int, reCaptcha: bool):
    await atomic_upsert(welcome, {"chat_id": chat_id}, {"$set": {"reCaptcha": reCaptcha}})


async def isReCaptcha(chat_id: int) -> bool:
    doc = await welcome.find_one({"chat_id": chat_id}, {"_id": 0, "reCaptcha": 1})
    return doc.get("reCaptcha", False) if doc else False


async def setRuleCaptcha(chat_id: int, rule_captcha: bool):
    await atomic_upsert(welcome, {"chat_id": chat_id}, {"$set": {"rule_captcha": rule_captcha}})


async def isRuleCaptcha(chat_id: int) -> bool:
    doc = await welcome.find_one({"chat_id": chat_id}, {"_id": 0, "rule_captcha": 1})
    return doc.get("rule_captcha", False) if doc else False
