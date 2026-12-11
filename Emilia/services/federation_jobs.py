from contextlib import AsyncExitStack
from datetime import UTC, datetime

from pyrogram.errors import FloodWait, RPCError

from Emilia.application import db
from Emilia.database import federations as store
from Emilia.locales import tr
from Emilia.services.mutations import mutation_claim


async def _current_version(federation, data):
    banned, _, timestamp = await store.get_fban_user(federation, data["user_id"])
    return banned and timestamp == data["ban_at"]


async def _ban_chat(client, data, federation, chat_id):
    root = data["federation"]
    async with AsyncExitStack() as locks:
        for identity in sorted({root, federation}):
            await locks.enter_async_context(
                mutation_claim(db.federation_mutations, identity, wait=1, timeout=25)
            )
        if not await _current_version(root, data):
            return "superseded"
        if federation != root and (
            root not in await store.get_my_subs(federation)
            or not await _current_version(federation, data)
        ):
            return "skipped"
        if await store.get_chat_fed(chat_id) != federation:
            return "skipped"
        try:
            await client.ban_chat_member(chat_id, data["user_id"], revoke_messages=True)
        except FloodWait:
            raise
        except (RPCError, OSError):
            return "failed"
        return "sent"


async def run_propagation(client, job):
    state = job.document
    data = state["payload"]
    root = data["federation"]
    if not await _current_version(root, data):
        if not state.get("begun") and (datetime.now(UTC) - data["ban_at"]).total_seconds() < 60:
            # Admission is persisted before the ban. Let its owner finish the initial write.
            return None
        await job.save(superseded=True)
        return False
    if not state.get("begun"):
        await job.save(begun=True)
    active = state.get("federation", root)
    if active != root and not await store.propagate_subscription_ban(active, data):
        return await _next_federation(job, root, active)
    chats = sorted(set(map(int, await store.get_all_fed_chats(active))))
    last = state.get("last")
    if last is not None:
        chats = [chat_id for chat_id in chats if chat_id > last]
    for chat_id in chats[:10]:
        outcome = await _ban_chat(client, data, active, chat_id)
        if outcome == "superseded":
            await job.save(superseded=True)
            return False
        await job.save(last=chat_id, **{outcome: state.get(outcome, 0) + 1})
    if len(chats) > 10:
        return None
    return await _next_federation(job, root, active)


async def _next_federation(job, root, active):
    subscribers = sorted(set(await store.get_fed_subs(root)) - {root})
    following = next((fed for fed in subscribers if active == root or fed > active), None)
    if following is None:
        return True
    await job.save(federation=following, last=None)
    return None


async def finish_propagation(client, job, completed):
    state = job.document
    if state.get("superseded"):
        key = "federations.ban_job_superseded"
    else:
        key = "federations.ban_job_complete" if completed else "federations.ban_job_incomplete"
    await client.send_message(
        state["payload"]["origin"],
        tr(
            key,
            sent=state.get("sent", 0),
            failed=state.get("failed", 0),
            skipped=state.get("skipped", 0),
        ),
    )
