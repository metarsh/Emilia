"""A single HTTPS reverse proxy can front Emilia and all active clones."""

import base64
import hmac
import json
import time
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import web
from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

from Emilia.config import Config

# https://core.telegram.org/bots/webapps#validating-data-for-third-party-use
TELEGRAM_KEY = VerifyKey(
    bytes.fromhex("e7bf03a2fa4602af4580703d88dda5bb59f32ed8b02a56c187fe7d34caed242d")
)
PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline' https://telegram.org; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; base-uri 'none'",
}


def render_page(name):
    folder = Path(__file__).parent
    page = (folder / name).read_text()
    css = (folder / "mini_app.css").read_text()
    return web.Response(
        text=page.replace("/* shared theme */", css), content_type="text/html", headers=PAGE_HEADERS
    )


def app_client(bot_id: int):
    from Emilia.application import pgram
    from Emilia.services.clone_runtime import clone_manager

    if bot_id == Config.BOT_ID:
        return pgram
    entry = clone_manager.clones.get(bot_id)
    if entry and entry["state"] == "running":
        return entry["client"]
    raise ValueError("Unknown bot")


def validate_init_data(raw: str, bot_token: str) -> dict:
    if not isinstance(raw, str) or not raw or len(raw) > 16384 or not bot_token:
        raise ValueError("Missing Telegram session")
    pairs = parse_qsl(raw, strict_parsing=True, keep_blank_values=True, max_num_fields=32)
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Repeated field")
    digest = fields.pop("hash", "")
    signed = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
    key = hmac.digest(b"WebAppData", bot_token.encode(), "sha256")
    if not digest.isascii() or not hmac.compare_digest(
        digest, hmac.digest(key, signed.encode(), "sha256").hex()
    ):
        raise ValueError("Invalid Telegram signature")
    # A clone owner knows their token. Only Telegram can attest to the user's identity.
    issuer = bot_token.partition(":")[0]
    if issuer != str(Config.BOT_ID):
        signature = fields.pop("signature", "")
        if not signature or any("\n" in k or "=" in k or "\n" in v for k, v in fields.items()):
            raise ValueError("Invalid Telegram session")
        signed = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
        try:
            TELEGRAM_KEY.verify(
                f"{issuer}:WebAppData\n{signed}".encode(),
                base64.urlsafe_b64decode(signature + "=="),
            )
        except BadSignatureError:
            raise ValueError("Invalid Telegram signature") from None
    if not -30 <= time.time() - int(fields.get("auth_date", 0)) <= 900:
        raise ValueError("Reopen this Mini App")
    user = json.loads(fields.get("user", "null"))
    if not isinstance(user, dict) or type(user.get("id")) is not int or user["id"] <= 0:
        raise ValueError("Missing Telegram user")
    return user


async def start_mini_app():
    from Emilia.services import dashboards
    from Emilia.services.guardian import register_routes
    from Emilia.services.settings_app import register_routes as register_settings

    app = web.Application(client_max_size=32768)
    register_routes(app)
    register_settings(app)
    dashboards.register_routes(app)
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=8)
    await runner.setup()
    try:
        await web.TCPSite(runner, "0.0.0.0", Config.MINI_APP_PORT).start()
    except BaseException:
        await runner.cleanup()
        raise
    return runner
