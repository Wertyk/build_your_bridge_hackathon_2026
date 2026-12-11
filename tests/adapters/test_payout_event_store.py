import asyncio
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from countersign.adapters.http.mapping import map_payout_event
from countersign.adapters.http.sse import END_EVENT, PayoutEventJournal
from countersign.adapters.sqlite.payout_event_store import SqlitePayoutEventStore
from countersign.domain.payout import GaianStatus, PayoutEvent, PayoutState, StellarStatus
from countersign.domain.xdr_guard import Check, GuardResult, TimeBounds


def test_store_round_trips_every_field_in_append_order_per_payout(tmp_path):
    store = SqlitePayoutEventStore(tmp_path / "payouts.sqlite3")
    event = PayoutEvent(
        step=PayoutState.GAIAN_VERIFIED,
        stellar_status=StellarStatus.CONFIRMED,
        gaian_status=GaianStatus.PROCESSING,
        tx_hash="payment-hash",
        order_id="order",
        at=datetime(2026, 12, 11, 9, 0, 0, 123456, tzinfo=UTC),
        failure_reason="Provider connection interrupted. Retrying the payout.",
    )
    earlier = replace(
        event,
        at=event.at - timedelta(seconds=1),
        tx_hash=None,
        order_id=None,
        failure_reason=None,
    )

    store.append("payout", event)
    store.append("other-payout", earlier)
    store.append("payout", earlier)

    history = store.history("payout")
    assert history == [event, earlier]
    assert history[0].step is PayoutState.GAIAN_VERIFIED
    assert history[0].stellar_status is StellarStatus.CONFIRMED
    assert history[0].gaian_status is GaianStatus.PROCESSING
    assert store.history("other-payout") == [earlier]
    assert store.history("missing") == []


def test_event_store_migrates_v1_and_restores_guard_value_types(tmp_path):
    path = tmp_path / "payouts.sqlite3"
    at = datetime(2026, 12, 11, 9, tzinfo=UTC)
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE payout_events ("
            "payout_id TEXT, seq INTEGER, step TEXT, stellar_status TEXT, gaian_status TEXT, "
            "tx_hash TEXT, order_id TEXT, at TEXT, failure_reason TEXT, PRIMARY KEY (payout_id, seq))"
        )
        conn.execute(
            "INSERT INTO payout_events VALUES ('payout', 1, 'ordered', 'none', "
            "'awaiting_deposit', NULL, 'order', ?, NULL)",
            (at.isoformat(),),
        )
    store = SqlitePayoutEventStore(path)
    (ordered,) = store.history("payout")
    assert ordered.step == PayoutState.ORDERED
    assert ordered.guard_result is None

    guard = GuardResult(
        (
            Check("amount", True, Decimal("1.2345678"), Decimal("1.2345678")),
            Check("source", True, ("vault", "vault"), ("vault", "vault")),
            Check("timebounds", False, 120, TimeBounds(0, 121)),
        )
    )
    store.append("payout", replace(ordered, step=PayoutState.FAILED, guard_result=guard))
    _, failed = SqlitePayoutEventStore(path).history("payout")
    assert failed.guard_result == guard
    assert map_payout_event("payout", failed).xdr_checks[-1].ok is False
    assert map_payout_event("payout", failed, guard_result=GuardResult(())).xdr_checks == []


def test_restarted_journal_replays_and_appends_to_the_same_history(tmp_path):
    path = tmp_path / "payouts.sqlite3"
    payout_id = "payout"
    withdrawal = PayoutEvent(
        step=PayoutState.WITHDRAWAL_REQUESTED,
        stellar_status=StellarStatus.NONE,
        gaian_status=GaianStatus.NONE,
        tx_hash=None,
        order_id=None,
        at=datetime(2026, 12, 11, 9, tzinfo=UTC),
        failure_reason=None,
    )
    hold = replace(
        withdrawal,
        step=PayoutState.NEEDS_REAPPROVAL,
        at=withdrawal.at + timedelta(seconds=1),
        failure_reason="Quote exceeds the approved USDC ceiling",
    )
    decision = replace(
        hold,
        step=PayoutState.VAULT_FUNDED,
        at=hold.at + timedelta(seconds=1),
        failure_reason="New price approved by 2 operators",
    )
    refunded = replace(
        withdrawal,
        step=PayoutState.REMAINDER_RETURNED,
        at=decision.at + timedelta(seconds=1),
        tx_hash="remainder-hash",
    )

    async def assert_replay(journal, snapshot, expected):
        async def collect():
            return [frame async for frame in journal.stream(payout_id, snapshot)]

        frames = await asyncio.wait_for(collect(), 2)
        assert frames[-1] == END_EVENT
        assert frames[:-1] == [
            f"data: {map_payout_event(payout_id, event).model_dump_json()}\n\n"
            for event in expected
        ]

    first = PayoutEventJournal(store=SqlitePayoutEventStore(path))
    first.publish(payout_id, withdrawal)
    first.publish(payout_id, hold)
    del first

    reader = PayoutEventJournal(store=SqlitePayoutEventStore(path))
    asyncio.run(assert_replay(reader, hold, [withdrawal, hold]))
    del reader

    resumed = PayoutEventJournal(store=SqlitePayoutEventStore(path))
    resumed.publish(payout_id, decision)
    resumed.publish(payout_id, refunded)
    history = [withdrawal, hold, decision, refunded]
    asyncio.run(assert_replay(resumed, refunded, history))
    assert SqlitePayoutEventStore(path).history(payout_id) == history
