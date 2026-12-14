import asyncio
import logging
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from Emilia.application import db, pgram
from Emilia.config import Config
from Emilia.database.backup import archive_database, complete_thread, dump_database, inspect_backup
from Emilia.locales import tr
from Emilia.utils.tg_safe import flood_safe

LOGGER = logging.getLogger(__name__)
_LOCK = asyncio.Lock()


def _due_date(now):
    local = now.astimezone(ZoneInfo(Config.TIMEZONE))
    return local.date() if local.hour >= 3 else local.date() - timedelta(days=1)


async def send(*, now=None) -> bool:
    """One successful delivery for the latest scheduled date, even after downtime."""
    async with _LOCK:
        directory = Path(Config.BACKUP_DIRECTORY)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        marker = directory / f"{Config.BOT_ID}.last-success"
        due = _due_date(now or datetime.now(UTC))
        try:
            if datetime.fromisoformat(marker.read_text().strip()).date() >= due:
                return True
        except FileNotFoundError:
            pass
        except ValueError:
            LOGGER.warning("Invalid backup date marker, preparing a verified replacement")
        target = directory / f"backup_{datetime.now(UTC):%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}.zip"
        sent = False
        try:
            with tempfile.TemporaryDirectory(dir=directory, prefix=".dump-") as temporary:
                manifest = await dump_database(db, Path(temporary))
                await complete_thread(archive_database, Path(temporary), target)
            await complete_thread(inspect_backup, target)
            count = sum(item["count"] for item in manifest["collections"])
            result = await flood_safe(
                lambda: pgram.send_document(
                    Config.BACKUP_CHANNEL_ID,
                    str(target),
                    caption=tr(
                        "backup.full_database_backup_collections_documents",
                        collections=len(manifest["collections"]),
                        count=count,
                    ),
                ),
                retries=5,
            )
            if result is None:
                raise RuntimeError("Telegram did not acknowledge the backup")
            pending = marker.with_suffix(".pending")
            pending.write_text(due.isoformat())
            pending.replace(marker)
            sent = True
            LOGGER.info("Full database backup uploaded")
            return True
        except Exception:
            LOGGER.exception("Database backup upload failed; archive retained")
            return False
        finally:
            if sent:
                target.unlink(missing_ok=True)
            retained = sorted(
                directory.glob("backup_*.zip"), key=lambda path: path.stat().st_mtime, reverse=True
            )
            for old in retained[5:]:
                old.unlink(missing_ok=True)
