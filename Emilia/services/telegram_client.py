from time import perf_counter

from pyrogram import Client

from Emilia.utils.request_scope import current_request

_MEMBERSHIP_MUTATIONS = {
    "EditAdmin",
    "EditBanned",
    "EditChatAdmin",
    "DeleteChatUser",
    "AddChatUser",
}


class EmiliaClient(Client):
    draining = False

    async def handle_updates(self, updates):
        if self.draining:
            return
        return await super().handle_updates(updates)

    async def invoke(self, query, *args, **kwargs):
        scope = current_request()
        if scope is None:
            return await super().invoke(query, *args, **kwargs)
        scope.rpc_count += 1
        started = perf_counter()
        try:
            result = await super().invoke(query, *args, **kwargs)
        finally:
            scope.rpc_seconds += perf_counter() - started
        method = type(query).__name__
        if method in _MEMBERSHIP_MUTATIONS:
            scope.memberships.clear()
        scope.record_response(method)
        return result
