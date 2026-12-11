import asyncio
import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from itertools import pairwise
from runpy import run_path
from unittest.mock import AsyncMock

import httpx
import pytest
import respx
from test_http_routes import (
    ALICE,
    BOB,
    ROOT,
    _approve_batch,
    _client,
    _create_batch,
    _events,
    _png,
    _qr,
    _qr_pixels,
    _request_payout,
    scenario,
)

from countersign.adapters.http.mapping import map_payout_event
from countersign.adapters.http.routes import READ_ONLY_DETAIL
from countersign.adapters.replay import journal
from countersign.adapters.replay.fx import recorded_fx_results
from countersign.adapters.sqlite.payout_event_store import SqlitePayoutEventStore
from countersign.entrypoints.app import create_app
from countersign.entrypoints.settings import Settings

__all__ = ["scenario"]

EXPORTER = ROOT / "scripts/export_replay_snapshot.py"
MATCH, NEW, BLOCKED = "INV-2026-0412", "INV-2026-0418", "INV-2026-0421"


async def _upload(client, number, account, supplier):
    response = await client.post(
        "/api/invoices",
        files={"file": ("invoice.png", _png(_qr_pixels(_qr(account))), "image/png")},
        data={"supplierName": supplier, "invoiceNumber": number},
        headers=ALICE,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _get(client, path):
    response = await client.get(path)
    assert response.status_code == 200, response.text
    return response


def _export_cli(source, numbers, name, directory):
    return subprocess.run(
        [
            sys.executable,
            str(EXPORTER),
            "--source",
            str(source),
            "--invoices",
            numbers,
            "--name",
            name,
            "--out-dir",
            str(directory),
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def test_snapshot_replays_the_live_quorum_payouts_and_event_history(
    scenario, tmp_path, monkeypatch
):
    settings, gateway = scenario
    simulation = json.loads((ROOT / "tests/fixtures/reflector/live/simulate.json").read_bytes())
    registry = json.loads(settings.registry_path.read_bytes())
    registry["suppliers"].append(
        {
            "name": "Orchid Supply",
            "accounts": [{"bank_bin": "970407", "account_number": "00123456"}],
        }
    )
    settings.registry_path.write_text(json.dumps(registry), encoding="utf-8")
    parse_qr = gateway.parse_qr
    request_withdrawal = gateway.request_withdrawal
    quote = gateway.quote
    reprice = False

    def parse_payee(qr):
        name, bank = parse_qr(qr)
        account_names = {"00123457": "Lotus Supply", "00123459": "Unlisted Supply"}
        return account_names.get(bank.account_number, name), bank

    def withdraw(*args):
        gateway.transactions.clear()
        return request_withdrawal(*args)

    def fresh_quote(*args):
        result = quote(*args)
        if reprice and result.recipient.account_number == "00123457":
            return replace(result, usdc_amount=Decimal("1.3100001"))
        return result

    monkeypatch.setattr(gateway, "parse_qr", parse_payee)
    monkeypatch.setattr(gateway, "request_withdrawal", withdraw)
    monkeypatch.setattr(gateway, "quote", fresh_quote)

    async def exercise():
        nonlocal reprice
        live = create_app(settings)
        async with live.router.lifespan_context(live), _client(live) as client:
            match = await _upload(client, MATCH, "00123456", "Orchid Supply")
            new = await _upload(client, NEW, "00123457", "Lotus Supply")
            blocked = await _upload(client, BLOCKED, "00123458", "Registered Supply")
            extra = await _upload(client, "INV-OUTSIDE", "00123459", "Unlisted Supply")
            assert [invoice["vop"]["outcome"] for invoice in (match, new, blocked)] == [
                "MATCH",
                "NEW_PAYEE",
                "DETAILS_CHANGED",
            ]
            created = await _create_batch(client, [match["id"], new["id"]])
            assert created.status_code == 201, created.text
            batch_id = created.json()["id"]
            first = await _approve_batch(client, batch_id, ALICE)
            assert first.json()["status"] == "awaiting_approval"
            approved = await _approve_batch(client, batch_id, BOB)
            approvals = approved.json()["approvals"]
            assert [row["approver"] for row in approvals] == ["Alice", "Bob"]
            assert all(datetime.fromisoformat(row["at"]).tzinfo for row in approvals)
            assert all(row["ceilingUsdc"] == approved.json()["ceilingUsdc"] for row in approvals)

            reprice = True
            assert (await _request_payout(client, batch_id)).status_code == 200
            batch = (await _get(client, f"/api/batches/{batch_id}")).json()
            payout_ids = [row["payoutId"] for row in batch["rows"]]
            decision = f"/api/payouts/{payout_ids[1]}/reapprove"
            held = _events(
                await asyncio.wait_for(_get(client, f"/api/payouts/{payout_ids[1]}/events"), 5)
            )
            assert held[-1]["step"] == "needs_reapproval"
            reprice = False
            # Since TASK-38.1 a decision names the round and quote the operator saw.
            seen = (await _get(client, f"/api/payouts/{payout_ids[1]}")).json()["decision"]
            quote = {"round": seen["round"], "quoteId": seen["quoteId"]}
            for operator in (ALICE, BOB):
                response = await client.post(decision, headers=operator, json=quote)
                assert response.status_code == 200, response.text

            history = {}
            live_reads = {}
            for payout_id in payout_ids:
                payout_path = f"/api/payouts/{payout_id}"
                events = await asyncio.wait_for(_get(client, f"{payout_path}/events"), 5)
                assert _events(events)[-1]["step"] == "remainder_returned"
                history[payout_id] = events.content
                assert (await _get(client, payout_path)).json()["outcome"] == "completed"
                for path in (
                    payout_path,
                    f"/api/passports/{payout_id}",
                    f"/api/passports/{payout_id}/csv",
                ):
                    live_reads[path] = (await _get(client, path)).content
            passport = json.loads(live_reads[f"/api/passports/{payout_ids[1]}"])
            assert [
                row["approver"] for row in passport["approvals"] if row["kind"] == "reapproval"
            ] == [
                "Alice",
                "Bob",
            ]
            for path in ("/api/batches", "/api/passports"):
                live_reads[path] = (await _get(client, path)).content
            batch = json.loads(live_reads["/api/batches"])[0]
            assert batch["status"] == "paid"
            assert batch["approvals"] == approvals
            assert len(json.loads(live_reads["/api/passports"])) == 2
            live_invoices = [
                invoice
                for invoice in (await _get(client, "/api/invoices")).json()
                if invoice["id"] != extra["id"]
            ]

            extra_batch = (await _create_batch(client, [extra["id"]])).json()["id"]
            await _approve_batch(client, extra_batch, ALICE)
            await _approve_batch(client, extra_batch, BOB)
            assert (
                await _request_payout(client, extra_batch, {"X-Idempotency-Key": "outside"})
            ).status_code == 200
            await asyncio.wait_for(_get(client, f"/api/payouts/{extra_batch}/events"), 5)

        with closing(sqlite3.connect(settings.db_path)) as source, source:
            source.execute("CREATE TABLE provider_events (event_key TEXT PRIMARY KEY)")
            source.execute("INSERT INTO provider_events VALUES ('outside-event')")
        original_db = settings.db_path.read_bytes()
        store = SqlitePayoutEventStore(settings.db_path)
        expected_history = {payout_id: store.history(payout_id) for payout_id in payout_ids}
        out_dir = tmp_path / "demo/replay"
        export = run_path(str(EXPORTER))["export_replay_snapshot"]
        with pytest.raises(ValueError, match=NEW):
            export(settings.db_path, [MATCH], "partial-batch", out_dir)
        export(settings.db_path, [MATCH, NEW, BLOCKED], "judges", out_dir)

        metadata_path = out_dir / "judges.json"
        snapshot_db = metadata_path.with_suffix(".sqlite3")
        metadata = json.loads(metadata_path.read_bytes())
        first_event = min(event.at for events in expected_history.values() for event in events)
        assert metadata["format"] == 2
        assert metadata["name"] == "judges"
        assert metadata["network"] == "testnet"
        assert datetime.fromisoformat(metadata["recordedAt"]) == first_event
        assert metadata["reflector"] == recorded_fx_results(simulation)
        assert metadata["annotations"][BLOCKED]
        assert "INV-OUTSIDE" not in metadata["annotations"]
        with closing(sqlite3.connect(snapshot_db)) as conn:
            assert conn.execute("SELECT id FROM payouts ORDER BY rowid").fetchall() == [
                (payout_id,) for payout_id in payout_ids
            ]
            assert conn.execute("SELECT COUNT(*) FROM batch_payout_requests").fetchone() == (0,)
            assert (
                conn.execute(
                    "SELECT name FROM sqlite_schema WHERE name = 'provider_events'"
                ).fetchone()
                is None
            )

        snapshot_bytes = snapshot_db.read_bytes()
        delay = AsyncMock()
        monkeypatch.setattr(journal, "sleep", delay)
        monkeypatch.setenv("COUNTERSIGN_MODE", "replay")
        monkeypatch.setenv("REPLAY_SNAPSHOT", str(metadata_path))
        monkeypatch.setenv("REPLAY_SPEEDUP", "11")
        replay = create_app(Settings(db_path=settings.db_path))
        async with replay.router.lifespan_context(replay), _client(replay) as client:
            meta = await _get(client, "/api/meta")
            assert meta.headers["X-Countersign-Mode"] == "replay"
            assert meta.json() == {
                "mode": "replay",
                "network": "testnet",
                "recordedAt": first_event.isoformat().replace("+00:00", "Z"),
                "recording": "judges",
            }
            live_invoices[0]["injectedText"] = [
                {**row, "ignored": True} for row in metadata["annotations"][BLOCKED]
            ]
            assert [invoice["status"] for invoice in live_invoices] == ["blocked", "paid", "paid"]
            assert (await _get(client, "/api/invoices")).json() == live_invoices
            assert (await _get(client, f"/api/invoices/{blocked['id']}")).json() == live_invoices[0]
            for path, content in live_reads.items():
                assert (await _get(client, path)).content == content, path
            for payout_id, recorded in expected_history.items():
                delay.reset_mock()
                response = await _get(client, f"/api/payouts/{payout_id}/events")
                assert response.content == history[payout_id]
                assert _events(response) == [
                    map_payout_event(payout_id, event).model_dump(mode="json", by_alias=True)
                    for event in recorded
                ]
                assert [call.args[0] for call in delay.await_args_list] == [
                    max(0.3, min(2.5, (end.at - start.at).total_seconds() / 11))
                    for start, end in pairwise(recorded)
                ]
            assert (await client.get(f"/api/payouts/{extra_batch}/events")).status_code == 404
            for path in ("/api/batches", decision, f"/api/payouts/{payout_ids[1]}/decision"):
                refusal = await client.post(path, headers=ALICE)
                assert refusal.status_code == 403
                assert refusal.json() == {"detail": READ_ONLY_DETAIL}

        assert snapshot_db.read_bytes() == snapshot_bytes
        assert settings.db_path.read_bytes() == original_db
        assert {file.name for file in out_dir.iterdir()} == {"judges.json", "judges.sqlite3"}

    with respx.mock() as rpc:
        rpc.post(settings.reflector_rpc_url).mock(
            side_effect=[
                httpx.Response(200, json=simulation["calls"][key]["response"])
                for key in ("decimals", *["lastprice-VND"] * 4)
            ]
        )
        asyncio.run(exercise())


def test_export_cli_uses_earliest_selected_invoice_if_no_payouts(scenario, tmp_path):
    settings, _ = scenario

    async def exercise():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            await _upload(client, "INV-OUTSIDE", "00123456", "Orchid Supply")
            earlier = await _upload(client, BLOCKED, "00123457", "Registered Supply")
            later = await _upload(client, NEW, "00123458", "Orchid Supply")
        return earlier, later

    earlier, later = asyncio.run(exercise())
    out_dir = tmp_path / "demo/replay"
    result = _export_cli(settings.db_path, f"{NEW},{BLOCKED}", "no-payouts", out_dir)
    assert result.returncode == 0, result.stderr
    metadata = json.loads((out_dir / "no-payouts.json").read_bytes())
    assert datetime.fromisoformat(metadata["recordedAt"]) == datetime.fromisoformat(
        earlier["receivedAt"]
    )
    with closing(sqlite3.connect(out_dir / "no-payouts.sqlite3")) as conn:
        assert conn.execute("SELECT id FROM invoices ORDER BY rowid").fetchall() == [
            (earlier["id"],),
            (later["id"],),
        ]
    bad = _export_cli(settings.db_path, f"{NEW},INV-UNKNOWN", "missing", out_dir)
    assert bad.returncode != 0
    assert "INV-UNKNOWN" in bad.stderr
    assert not list(out_dir.glob("missing.*"))
