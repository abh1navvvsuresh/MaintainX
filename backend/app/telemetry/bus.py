"""Telemetry transport between the producer (simulator or real gateways) and the
ingest consumer.

Two interchangeable backends:
- RedisStreamBus: Redis Streams with a consumer group, used when REDIS_URL is set. Events
  survive an API restart and several consumers can share the work.
- MemoryBus: an in-process queue, used for local development without Redis.
"""

from __future__ import annotations

import asyncio
import json
from typing import Protocol

STREAM_KEY = "telemetry:readings"
GROUP = "ingest"
MAX_STREAM_LENGTH = 50_000


class TelemetryBus(Protocol):
    backend: str

    async def publish(self, event: dict) -> None: ...

    async def consume(self, timeout: float = 1.0) -> list[dict]:
        """Return the next batch of events, or an empty list after `timeout` seconds."""
        ...

    async def close(self) -> None: ...


class MemoryBus:
    backend = "memory"

    def __init__(self, maxsize: int = 10_000) -> None:
        self._queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=maxsize)

    async def publish(self, event: dict) -> None:
        if self._queue.full():  # drop the oldest rather than block the producer
            self._queue.get_nowait()
        self._queue.put_nowait(event)

    async def consume(self, timeout: float = 1.0) -> list[dict]:
        try:
            first = await asyncio.wait_for(self._queue.get(), timeout)
        except TimeoutError:
            return []
        events = [first]
        while not self._queue.empty() and len(events) < 100:
            events.append(self._queue.get_nowait())
        return events

    async def close(self) -> None:
        return None


class RedisStreamBus:
    backend = "redis-streams"

    def __init__(self, client, consumer_name: str = "api-1") -> None:  # type: ignore[no-untyped-def]
        self._redis = client
        self._consumer = consumer_name
        self._group_ready = False

    @classmethod
    def from_url(cls, url: str) -> RedisStreamBus:
        import redis.asyncio as redis

        return cls(redis.from_url(url, decode_responses=True))

    async def _ensure_group(self) -> None:
        if self._group_ready:
            return
        try:
            await self._redis.xgroup_create(STREAM_KEY, GROUP, id="$", mkstream=True)
        except Exception as error:  # noqa: BLE001 - redis raises ResponseError("BUSYGROUP ...")
            if "BUSYGROUP" not in str(error):
                raise
        self._group_ready = True

    async def publish(self, event: dict) -> None:
        await self._ensure_group()
        await self._redis.xadd(STREAM_KEY, {"data": json.dumps(event)}, maxlen=MAX_STREAM_LENGTH, approximate=True)

    async def consume(self, timeout: float = 1.0) -> list[dict]:
        await self._ensure_group()
        response = await self._redis.xreadgroup(
            GROUP, self._consumer, {STREAM_KEY: ">"}, count=100, block=max(1, int(timeout * 1000))
        )
        events, ids = [], []
        for _stream, messages in response or []:
            for message_id, fields in messages:
                ids.append(message_id)
                events.append(json.loads(fields["data"]))
        if ids:
            await self._redis.xack(STREAM_KEY, GROUP, *ids)
        return events

    async def close(self) -> None:
        await self._redis.aclose()


def create_bus(redis_url: str | None) -> TelemetryBus:
    return RedisStreamBus.from_url(redis_url) if redis_url else MemoryBus()
