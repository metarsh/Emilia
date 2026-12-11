from Emilia.custom_filter import command
from Emilia.modules.locks.lock import change_locks
from Emilia.utils.decorators import anonadmin_checker


@command("unlock", chat_scope="group", allow_connected=True)
@anonadmin_checker
async def lock(client, message):
    return await change_locks(client, message, enabled=False)
