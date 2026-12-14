"""Print daily aggregate performance without opening Telegram or reading user data."""

import argparse
import json
from datetime import UTC, datetime, timedelta

from redis import Redis

from Emilia.config import Config
from Emilia.utils.performance import summary


def report(client, day):
    date = day.strftime("%Y%m%d")
    commands, observations = (
        client.pipeline(transaction=False)
        .hgetall(f"metrics:v2:cmd:day:{date}")
        .hgetall(f"metrics:v2:perf:{date}")
        .execute()
    )
    return {
        "date_utc": day.isoformat(),
        "commands": {name: int(count) for name, count in commands.items()},
        **summary(observations),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, choices=range(1, 41), default=2)
    parser.add_argument("--complete", action="store_true", help="Exclude the current UTC day")
    args = parser.parse_args()
    start = datetime.now(UTC).date() - timedelta(days=int(args.complete))
    with Redis.from_url(
        Config.REDIS_URL,
        password=Config.REDIS_PASSWORD,
        decode_responses=True,
        socket_timeout=5,
        socket_connect_timeout=5,
    ) as client:
        print(
            json.dumps(
                [report(client, start - timedelta(days=n)) for n in range(args.days)],
                indent=2,
                sort_keys=True,
            )
        )


if __name__ == "__main__":
    main()
