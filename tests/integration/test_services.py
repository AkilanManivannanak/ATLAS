"""Integration tests against real services. They skip unless the service is configured, and run in CI where
GitHub Actions starts Redpanda (Kafka API) and Redis as service containers.

    ATLAS_KAFKA_BOOTSTRAP=localhost:9092 ATLAS_REDIS_URL=redis://localhost:6379/0 pytest tests/integration
"""

import os
import uuid

import pytest

from atlas.store import EventStore


@pytest.mark.skipif(not os.environ.get("ATLAS_KAFKA_BOOTSTRAP"), reason="set ATLAS_KAFKA_BOOTSTRAP to test against a Kafka broker")
def test_kafka_round_trip_rebuilds_the_same_ledger():
    from atlas.scenario import NexusPayConfig, generate_scenario
    from atlas.sim import SimulationSettings, run_day
    from atlas.streaming import KafkaBus, publish_run, rebuild
    from atlas.stress import build_scenario
    sim = f"sim-kafka-{uuid.uuid4().hex[:8]}"
    topic = f"atlas.it.{uuid.uuid4().hex[:8]}"
    from confluent_kafka.admin import AdminClient, NewTopic
    admin = AdminClient({"bootstrap.servers": os.environ["ATLAS_KAFKA_BOOTSTRAP"]})
    for f in admin.create_topics([NewTopic(topic, num_partitions=3, replication_factor=1)]).values():
        f.result(30)                                   # three partitions: one day's events must still land in one
    with EventStore() as store:
        run_day(generate_scenario(NexusPayConfig(n_institutions=8, payments_per_day=600, instant_payments_per_day=300), seed=5),
                SimulationSettings(policy="priority"), build_scenario("combined"), simulation_id=sim, store=store)
        bus = KafkaBus()
        pub = publish_run(store, sim, bus, topic)
    res = rebuild(bus.consume(topic, f"g-{uuid.uuid4().hex[:6]}", max_records=pub["published"], timeout_s=30), sim)
    assert res["valid"], res["problems"]
    assert res["consumed"] == pub["published"] and res["consumer_head"] == pub["producer_head"] and len(res["partitions"]) == 1


@pytest.mark.skipif(not os.environ.get("ATLAS_REDIS_URL"), reason="set ATLAS_REDIS_URL to test against Redis")
def test_redis_cache_is_shared_between_sessions():
    import atlas.cache as c
    from atlas.agent.tools import ToolSession
    c._DEFAULT = None
    cache = c.default_cache()
    assert cache.backend == "redis", cache.fallback_reason
    cache.client.flushdb()
    a, b = ToolSession(), ToolSession()
    ra = a.call("simulate_day", {"stress": "rtgs_outage"})
    rb = b.call("simulate_day", {"stress": "rtgs_outage"})
    assert ra == rb and b.cache_hits == 1 and cache.summary()["hits"] >= 1
