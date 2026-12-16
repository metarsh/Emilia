import base64

from aiohttp import web
from pyrogram.errors import RPCError

from Emilia.database.rules import get_rules
from Emilia.locales import tr
from Emilia.modules.greetings.captcha.text_captcha import puzzle
from Emilia.modules.greetings.utils.actions import failedAction
from Emilia.services import captcha
from Emilia.services.mini_app import app_client, render_page, validate_init_data
from Emilia.utils.message_content import text_value
from Emilia.utils.tasks import finish_cleanup


def register_routes(app):
    path = r"/guardian/{bot:[0-9]+}/{token:[a-zA-Z0-9_-]{16}}"
    app.router.add_get(path, page)
    app.router.add_post(path, verify)


async def page(request):
    return render_page("guardian.html")


async def verify(request):
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError
        client = app_client(int(request.match_info["bot"]))
        user = validate_init_data(body.get("init"), client.bot_token)
    except ValueError:
        raise web.HTTPForbidden() from None
    challenge = await captcha.recover(client, user["id"], request.match_info["token"])
    if not challenge or not challenge.get("guardian_id"):
        raise web.HTTPGone()
    if await captcha.busy(challenge) or not await captcha.claim(challenge):
        raise web.HTTPConflict()
    try:
        result = await _step(client, challenge, body)
        return web.json_response(result, headers={"Cache-Control": "no-store"})
    except (ValueError, RPCError):
        raise web.HTTPConflict() from None
    finally:
        if challenge["claimed"] and not challenge.get("finished"):
            await finish_cleanup(captcha.release(challenge))


async def _step(client, challenge, body):
    stage = challenge["stage"]
    chat = challenge["chat_id"]
    attempts = challenge["attempts"]
    result = {"title": challenge["chat_title"], "stage": stage, "attempts": attempts}
    submitted = body.get("stage") == stage and body.get("attempts") == attempts
    if stage in {"text", "math"}:
        if submitted and challenge.get("answer") and not captcha.puzzle_stale(challenge):
            if str(body.get("answer", "")).strip().casefold() != challenge["answer"]:
                attempts += 1
                if attempts >= captcha.MAX_ATTEMPTS:
                    await failedAction(
                        client,
                        None,
                        challenge["user_id"],
                        chat,
                        0,
                        source="join_request",
                        challenge=challenge,
                    )
                    await captcha.remove(challenge)
                    challenge["finished"] = True
                    return {"done": "Request declined. Ask an admin for help."}
                await captcha.release(challenge, attempts=attempts)
                return {"retry": captcha.MAX_ATTEMPTS - attempts}
        else:
            choices, answer, rendered, image, until = await puzzle(challenge)
            with image:
                result["image"] = base64.b64encode(image.getvalue()).decode()
            await captcha.release(
                challenge, choices=choices, answer=answer, rendered=rendered, puzzle_until=until
            )
            return result
    elif stage == "button":
        if not submitted:
            return result
    elif stage == "rules":
        if not submitted:
            result["rules"] = text_value(await get_rules(chat) or "") or tr("captcha.rules_unset")
            return result
    else:
        raise web.HTTPGone()
    if challenge["rules"] and stage != "rules":
        await captcha.release(challenge, stage="rules")
        return {"next": True}
    if not await captcha.complete(client, challenge, claimed=True):
        raise web.HTTPConflict()
    challenge["finished"] = True
    return {"done": "You’re in. See you there!"}
