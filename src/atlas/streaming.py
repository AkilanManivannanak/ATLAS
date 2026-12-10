"""Event streaming: publish a simulated day's hash-chained ledger events to a topic, consume them elsewhere, and
prove the consumer rebuilt exactly the same ledger.

* Messages are keyed by ``simulation_id``, so all events of one day land in one partition and keep their order
  (Kafka guarantees order within a partition, not across partitions).
* Each message carries the event's canonical record plus ``prev_hash`` and ``record_hash``. The consumer recomputes
  every hash, checks the links, writes the events into its own event store and compares the head hash with the
  producer's. A dropped, duplicated, reordered or edited message is detected.

Two backends with the same interface: :class:`InMemoryLog` (partitions, offsets, consumer-group commits; used by the
app and unit tests) and :class:`KafkaBus` (``confluent-kafka``; set ``ATLAS_KAFKA_BOOTSTRAP``). The Kafka backend is
tested against a real broker in CI (``tests/integration/test_services.py``).
"""

from __future__ import annotations

import hashlib
import json
import os
import zlib
from dataclasses import dataclass
from datetime import datetime

from atlas.domain.models import FinancialEvent
from atlas.store.event_store import GENESIS_HASH, EventStore, canonical_record

TOPIC = "atlas.settlement.events"


@dataclass(frozen=True)
class Record:
    topic: str
    partition: int
    offset: int
    key: str
    value: dict


class InMemoryLog:
    """A partitioned, append-only log with per-consumer-group committed offsets."""

    def __init__(self, partitions: int = 3) -> None:
        self.n = partitions
        self.topics: dict[str, list[list[tuple[str, str]]]] = {}
        self.committed: dict[tuple[str, str, int], int] = {}

    def partition_for(self, key: str) -> int:
        return zlib.crc32(key.encode()) % self.n

    def produce(self, topic: str, key: str, value: dict) -> tuple[int, int]:
        parts = self.topics.setdefault(topic, [[] for _ in range(self.n)])
        p = self.partition_for(key)
        parts[p].append((key, json.dumps(value)))
        return p, len(parts[p]) - 1

    def flush(self) -> None:
        return None

    def consume(self, topic: str, group: str, max_records: int = 1_000_000, timeout_s: float = 0) -> list[Record]:
        out: list[Record] = []
        for p, rows in enumerate(self.topics.get(topic, [])):
            start = self.committed.get((group, topic, p), 0)
            for off in range(start, len(rows)):
                if len(out) >= max_records:
                    break
                k, v = rows[off]
                out.append(Record(topic, p, off, k, json.loads(v)))
                self.committed[(group, topic, p)] = off + 1
        return out

    def lag(self, topic: str, group: str) -> int:
        return sum(len(rows) - self.committed.get((group, topic, p), 0) for p, rows in enumerate(self.topics.get(topic, [])))


def kafka_security() -> dict:
    """SASL settings from the environment. Azure Event Hubs' Kafka endpoint, for example:
    ``ATLAS_KAFKA_BOOTSTRAP=<namespace>.servicebus.windows.net:9093 ATLAS_KAFKA_SASL_USERNAME='$ConnectionString'
    ATLAS_KAFKA_SASL_PASSWORD='Endpoint=sb://...'``. Unset means plaintext (local Redpanda or Kafka)."""
    user = os.environ.get("ATLAS_KAFKA_SASL_USERNAME")
    if not user:
        return {}
    return {"security.protocol": "SASL_SSL", "sasl.mechanism": os.environ.get("ATLAS_KAFKA_SASL_MECHANISM", "PLAIN"),
            "sasl.username": user, "sasl.password": os.environ["ATLAS_KAFKA_SASL_PASSWORD"]}


class KafkaBus:
    """Same interface on a real Kafka (or Kafka-compatible, e.g. Redpanda, Azure Event Hubs) cluster."""

    def __init__(self, bootstrap: str | None = None) -> None:
        from confluent_kafka import Producer
        self.bootstrap = bootstrap or os.environ["ATLAS_KAFKA_BOOTSTRAP"]
        self.security = kafka_security()
        self.producer = Producer({"bootstrap.servers": self.bootstrap, "enable.idempotence": True, "acks": "all"} | self.security)
        self._errors: list[str] = []

    def produce(self, topic: str, key: str, value: dict) -> tuple[int, int]:
        def cb(err, _msg):
            if err is not None:
                self._errors.append(str(err))
        self.producer.produce(topic, key=key.encode(), value=json.dumps(value).encode(), on_delivery=cb)
        self.producer.poll(0)
        return -1, -1                                  # assigned by the broker; known after delivery

    def flush(self) -> None:
        self.producer.flush(30)
        if self._errors:
            raise RuntimeError(f"{len(self._errors)} Kafka delivery errors, first: {self._errors[0]}")

    def consume(self, topic: str, group: str, max_records: int = 1_000_000, timeout_s: float = 20) -> list[Record]:
        from confluent_kafka import Consumer
        c = Consumer({"bootstrap.servers": self.bootstrap, "group.id": group, "auto.offset.reset": "earliest", "enable.auto.commit": False} | self.security)
        c.subscribe([topic])
        out: list[Record] = []
        idle = 0.0
        try:
            while len(out) < max_records and idle < timeout_s:
                msgs = c.consume(num_messages=min(500, max_records - len(out)), timeout=1.0)
                if not msgs:
                    idle += 1.0
                    continue
                idle = 0.0
                for m in msgs:
                    if m.error():
                        raise RuntimeError(str(m.error()))
                    out.append(Record(m.topic(), m.partition(), m.offset(), m.key().decode(), json.loads(m.value())))
                c.commit(asynchronous=False)
        finally:
            c.close()
        return out


def make_bus():
    return KafkaBus() if os.environ.get("ATLAS_KAFKA_BOOTSTRAP") else InMemoryLog()


def publish_run(store: EventStore, simulation_id: str, bus, topic: str = TOPIC) -> dict:
    n = 0
    for s in store.iter_events(simulation_id):
        bus.produce(topic, simulation_id, json.loads(canonical_record(s.event)) | {"prev_hash": s.prev_hash, "record_hash": s.record_hash})
        n += 1
    bus.flush()
    return {"topic": topic, "key": simulation_id, "published": n, "producer_head": store.verify_chain(simulation_id).head_hash}


def _event(v: dict) -> FinancialEvent:
    return FinancialEvent(event_id=v["event_id"], event_type=v["event_type"], aggregate_id=v["aggregate_id"], aggregate_type=v["aggregate_type"],
                          event_at=datetime.fromisoformat(v["event_at"]), ingested_at=datetime.fromisoformat(v["ingested_at"]),
                          sequence_number=v["sequence_number"], correlation_id=v["correlation_id"], simulation_id=v["simulation_id"],
                          payload_json=v["payload_json"], causation_id=v["causation_id"], schema_version=v["schema_version"])


def rebuild(records: list[Record], simulation_id: str) -> dict:
    """Consumer side: verify every message, materialize the ledger into a fresh store, report its head hash."""
    mine = [r for r in records if r.key == simulation_id]
    partitions = {r.partition for r in mine}
    prev, problems = GENESIS_HASH, []
    for i, r in enumerate(mine):
        v = r.value
        if v["sequence_number"] != i:
            problems.append(f"offset {r.offset}: sequence {v['sequence_number']}, expected {i}")
            break
        if v["prev_hash"] != prev:
            problems.append(f"sequence {i}: broken link")
            break
        body = {k: v[k] for k in v if k not in ("prev_hash", "record_hash")}
        if hashlib.sha256((prev + json.dumps(body, sort_keys=True, separators=(",", ":"))).encode()).hexdigest() != v["record_hash"]:
            problems.append(f"sequence {i}: content does not match its hash")
            break
        prev = v["record_hash"]
    head = None
    if not problems and mine:
        with EventStore() as local:
            local.append_many(_event(r.value) for r in mine)
            chk = local.verify_chain(simulation_id)
            head = chk.head_hash
            if not chk.valid:
                problems.append(chk.reason)
    return {"consumed": len(mine), "partitions": sorted(partitions), "valid": not problems, "problems": problems, "consumer_head": head}
