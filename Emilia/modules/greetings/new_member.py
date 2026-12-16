from pymongo.errors import PyMongoError
from pyrogram import Client, filters
from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import MessageDeleteForbidden, RPCError
from pyrogram.types import ChatMemberUpdated, EphemeralMessageParameters, InlineKeyboardMarkup
from redis.exceptions import RedisError

from Emilia.application import LOGGER
from Emilia.database.welcome import (
    DEFAUT_WELCOME,
    GetCleanWelcome,
    GetCleanWelcomeMessage,
    SetCleanWelcomeMessage,
    get_captcha_policy,
    welcome_delivery,
)
from Emilia.locales import tr
from Emilia.modules.greetings.captcha import button_captcha, text_captcha
from Emilia.modules.greetings.group_onboarding import send_group_onboarding
from Emilia.modules.greetings.utils.actions import owns_restriction
from Emilia.services import captcha
from Emilia.services.outbound import automatic_send
from Emilia.utils.auth import is_dev, is_owner
from Emilia.utils.button_gen import button_markdown_parser
from Emilia.utils.chat_status import bot_has_permission, is_user_admin, member_is_present
from Emilia.utils.client_context import bot_id
from Emilia.utils.decorators import leavemute, log_to_channel
from Emilia.utils.logging import log_bot_join
from Emilia.utils.restrictions import member_permissions, restrict_member
from Emilia.utils.tasks import finish_cleanup
from Emilia.utils.welcome_format import DefaultWelcomeFillings
from Emilia.utils.welcome_sender import SendWelcomeMessage
from Emilia.utils.write_guard import MUTED_CHAT_ERRORS


@Client.on_chat_member_updated(filters.group, group=690)
@leavemute
@log_to_channel
async def NewMemeber(client: Client, message: ChatMemberUpdated):
    challenge = None
    try:
        chat_id = message.chat.id
        old, new = message.old_chat_member, message.new_chat_member
        member = new or old
        if not member:
            return
        user_id = member.user.id
        restricted = new is not None and new.status == ChatMemberStatus.RESTRICTED
        our_mute = restricted and getattr(new.restricted_by, "id", None) == bot_id(client)
        if not member_is_present(new):
            if user_id == bot_id(client):
                await captcha.bot_left(client, chat_id)
            elif our_mute:
                await captcha.left_restricted(client, chat_id, user_id)
            else:
                await captcha.invalidate(client, chat_id, user_id)
            return
        if restricted and not our_mute:
            await captcha.invalidate(client, chat_id, user_id)
            return
        if member_is_present(old):
            if not restricted and old.status == ChatMemberStatus.RESTRICTED:
                await captcha.invalidate(client, chat_id, user_id)
            return
        if restricted and not await captcha.retained_mute(client, chat_id, user_id):
            # A moderator may have used Emilia to mute them for another reason.
            return

        if await GetCleanWelcome(chat_id):
            CleanWelcomeMessageID = await GetCleanWelcomeMessage(chat_id)
            if CleanWelcomeMessageID is not None and not await captcha.pending_welcome(
                client, chat_id, CleanWelcomeMessageID
            ):
                try:
                    await client.delete_messages(chat_id=chat_id, message_ids=CleanWelcomeMessageID)
                except MessageDeleteForbidden:
                    LOGGER.info("Cannot delete the previous welcome message in %s", chat_id)
                except (RPCError, OSError) as e:
                    LOGGER.error(f"[Welcome Debug] Failed to delete old welcome message: {e}")

        NewUserJson = new.user

        # Emilia Welcome stuffs
        if user_id == bot_id(client):
            await log_bot_join(client, message)
            if getattr(client, "is_clone", False):
                await client.send_message(
                    chat_id=chat_id,
                    text=tr("new_member.welcome_you_ve_just_added_a_clone"),
                )
                return
            await send_group_onboarding(client, chat_id)
            return

        # Emilia's Special welcome for kami-samas!
        if is_owner(user_id):
            await client.send_message(
                chat_id=chat_id, text=tr("new_member.omfg_the_old_man_s_here_i")
            )
            return "WELCOME_BOT_OWNER", user_id, NewUserJson.first_name

        # Emilia's Special welcome for her onii-chan gang!
        if is_dev(user_id):
            await client.send_message(chat_id=chat_id, text=tr("new_member.onii_chan_is_here_owo"))
            return "WELCOME_DEV", user_id, NewUserJson.first_name

        CaptchaButton = None
        needs_captcha = False
        completing_join_request = False
        policy = await get_captcha_policy(chat_id, user_id)
        if policy["enabled"] and not getattr(NewUserJson, "is_bot", False):
            needs_captcha = not await is_user_admin(
                message, user_id=user_id, chat_id=chat_id, silent=True
            ) and (policy["reverify"] or not policy["verified"])
            if needs_captcha:
                completing_join_request = await captcha.verifying_join_request(
                    client, chat_id, user_id
                )
                if completing_join_request:
                    needs_captcha = False
        if needs_captcha and await bot_has_permission(
            message, privileges="can_restrict_members", silent=True
        ):
            mode, label = policy["mode"], policy["label"]
            try:
                # Store the challenge before muting, serialized with /mute and /unmute.
                async with captcha.member_restriction_claim(chat_id, user_id):
                    if restricted and not await captcha.retained_mute(client, chat_id, user_id):
                        return
                    challenge = await captcha.begin(
                        client,
                        chat_id,
                        user_id,
                        mode,
                        rules=policy["rules"],
                        chat_title=message.chat.title,
                    )
                    try:
                        if not restricted:
                            await client.restrict_chat_member(
                                chat_id, user_id, member_permissions(False)
                            )
                    except RPCError:
                        await captcha.remove(challenge)
                        challenge = None
                        raise
            except (RPCError, PyMongoError, RedisError, OSError) as e:
                LOGGER.warning("Could not start verification in %s: %s", chat_id, e)
                await client.send_message(chat_id, tr("captcha.unavailable"))
                return
            else:
                builder = (
                    button_captcha.CaptchaButton if mode == "button" else text_captcha.textCaptcha
                )
                CaptchaButton = await builder(
                    chat_id, user_id, client=client, challenge=challenge, label=label
                )
        else:
            if restricted and not needs_captcha:
                async with captcha.member_restriction_claim(chat_id, user_id):
                    if await captcha.retained_mute(client, chat_id, user_id) and owns_restriction(
                        client, await client.get_chat_member(chat_id, user_id)
                    ):
                        await restrict_member(
                            chat_id, user_id, client=client, can_send_messages=True
                        )
                        await captcha.invalidate(client, chat_id, user_id)
            elif not restricted and not completing_join_request:
                await captcha.invalidate(client, chat_id, user_id)
            if needs_captcha:
                await client.send_message(chat_id, tr("new_member.i_haven_t_got_the_rights_to"))

        enabled, audience, public, private = await welcome_delivery(chat_id)
        if not enabled or audience == "private":
            if CaptchaButton:
                # Verification has to survive an offline recipient.
                await _send_captcha_prompt(client, chat_id, CaptchaButton, challenge)
        if not enabled:
            return
        if audience in {"both", "private"} and not NewUserJson.is_bot:
            try:
                await automatic_send(
                    client,
                    user_id,
                    "private_welcome",
                    _greet,
                    client,
                    message,
                    NewUserJson,
                    private,
                    private=True,
                )
            except (RPCError, OSError, ValueError) as exc:
                LOGGER.warning("Private welcome failed in %s (%s)", chat_id, type(exc).__name__)
        if audience == "private":
            return
        try:
            if CaptchaButton:
                WelcomeSentMessage = await _greet(client, message, NewUserJson, public)
            else:
                WelcomeSentMessage = await automatic_send(
                    client, chat_id, "welcome", _greet, client, message, NewUserJson, public
                )
            if WelcomeSentMessage is None:
                if not CaptchaButton:
                    return
                raise RuntimeError("The welcome message was not sent")
            await SetNewMemMessageIDs(
                chat_id, WelcomeSentMessage, challenge=challenge, buttons=CaptchaButton
            )
        except MUTED_CHAT_ERRORS:
            return
        except Exception as e:
            if CaptchaButton and not challenge.get("prompt_message_id"):
                LOGGER.warning(
                    "Sending standalone verification in %s after %s", chat_id, type(e).__name__
                )
                await _send_captcha_prompt(client, chat_id, CaptchaButton, challenge)
            else:
                LOGGER.error(f"[Welcome Debug] Failed to send welcome message: {e}")
            return
    except MUTED_CHAT_ERRORS:
        return
    except Exception as e:
        LOGGER.error(f"[Welcome Debug] Unexpected error in NewMemeber: {e}")

    finally:
        if challenge and not challenge.get("prompt_message_id"):
            await finish_cleanup(_undo_unpublished(client, challenge))


async def _undo_unpublished(client, challenge):
    chat_id, user_id = challenge["chat_id"], challenge["user_id"]
    async with captcha.member_restriction_claim(chat_id, user_id):
        if not await captcha.claim(challenge):
            return
        try:
            member = await client.get_chat_member(chat_id, user_id)
            if (
                member.status == ChatMemberStatus.RESTRICTED
                and getattr(member.restricted_by, "id", None) == bot_id(client)
                and await captcha.is_current(challenge)
            ):
                await restrict_member(chat_id, user_id, client=client, can_send_messages=True)
            await captcha.remove(challenge)
        except BaseException:
            await captcha.release(challenge)
            raise


async def _send_captcha_prompt(client, chat_id, buttons, challenge):
    # Some welcome media cannot be edited. Send a standalone keyboard in one RPC.
    sent = await client.send_message(
        chat_id,
        tr("captcha.member_prompt", user_id=challenge["user_id"]),
        reply_markup=InlineKeyboardMarkup(buttons),
    )
    if await captcha.bind_prompt(challenge, sent, welcome_id=sent.id):
        await SetNewMemMessageIDs(chat_id, sent)
    else:
        await sent.delete()


async def SetNewMemMessageIDs(chat_id, sent, *, challenge=None, buttons=None):
    if challenge and buttons:
        markup = sent.reply_markup
        rows = (markup.inline_keyboard if isinstance(markup, InlineKeyboardMarkup) else []) or []
        await captcha.publish_prompt(
            challenge, sent, InlineKeyboardMarkup(rows + buttons), welcome_id=sent.id
        )
    if await GetCleanWelcome(chat_id):
        await SetCleanWelcomeMessage(chat_id, sent.id)


async def _greet(client, message, user, greeting, *, private=False):
    options = {}
    if private:
        options["ephemeral_message_parameters"] = EphemeralMessageParameters(
            receiver_user_id=user.id
        )
    if greeting and greeting[1]:
        content, text, kind = greeting
        text, buttons = button_markdown_parser(text)
        markup = InlineKeyboardMarkup(buttons) if buttons else None
        return await SendWelcomeMessage(
            client, message, user, content, text, kind, markup, **options
        )
    text = await DefaultWelcomeFillings(message, DEFAUT_WELCOME, user)
    return await client.send_message(message.chat.id, text=text, **options)
