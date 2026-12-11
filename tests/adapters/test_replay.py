import asyncio
import json
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from shutil import copytree
from unittest.mock import AsyncMock

import httpx
import pytest
import respx
from pydantic import TypeAdapter

from countersign.adapters.replay import journal
from countersign.adapters.replay.errors import ReplayMismatch
from countersign.adapters.replay.fx import ReplayFxOracle
from countersign.adapters.replay.gateways import (
    ReplayClock,
    ReplayCustodyGateway,
    ReplayLedgerGateway,
    ReplayOffRampGateway,
)
from countersign.adapters.replay.recording import ReplayRecording
from countersign.bootstrap import build_app
from countersign.domain.passport import OracleRate
from countersign.domain.payout import LedgerStatus, Payout, XdrRejected
from countersign.entrypoints.settings import Settings

PROJECT = Path(__file__).resolve().parents[2]
API = PROJECT / "tests/fixtures/api"
RECORDING = PROJECT / "demo/replay/testnet-run-2026-12-10.json"
REFUSAL = (
    "This is a read-only replay of a recorded testnet run. "
    "Live actions need an operator in live mode."
)


def read(path):
    return json.loads(path.read_bytes())


def test_replay_demo_uses_recorded_payment_and_timing(tmp_path, monkeypatch):
    sleep = AsyncMock()
    monkeypatch.setattr(journal, "sleep", sleep)
    recorded = read(API / "live/e2e-payout-record.json")
    payout_path = f"/api/payouts/{recorded['id']}"
    passport_path = f"/api/passports/{recorded['id']}"
    sentinel = tmp_path / "live.sqlite3"
    sentinel.write_bytes(b"live database sentinel")
    monkeypatch.setenv("COUNTERSIGN_MODE", "replay")
    monkeypatch.setenv("REPLAY_SPEEDUP", "10")
    for name in ("VAULT_SECRET", "GAIAN_API_KEY", "GAIAN_SECRET"):
        monkeypatch.setenv(name, "unused-in-replay")
    monkeypatch.chdir(tmp_path)
    app = build_app(
        Settings(
            db_path=sentinel,
            registry_path=tmp_path / "missing-registry.json",
            operator_tokens="Judge:demo-operator",
        )
    )

    async def exercise():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            meta = await client.get("/api/meta")
            assert meta.json() == {
                "mode": "replay",
                "network": "testnet",
                "recordedAt": "2026-12-10T18:31:07.528131Z",
                "recording": "testnet-run-2026-12-10",
            }
            assert meta.headers["X-Countersign-Mode"] == "replay"
            operator = await client.get(
                "/api/operator", headers={"Authorization": "Bearer demo-operator"}
            )
            assert operator.json() == {"name": "Judge"}
            for path, fixture in (
                ("/api/invoices", "invoices.json"),
                ("/api/suppliers", "suppliers.json"),
                ("/api/batches", "batches.json"),
                ("/api/batches/batch-match", "batch.json"),
                (payout_path, "payout-summary.json"),
                ("/api/passports", "passports.json"),
            ):
                response = await client.get(path)
                assert response.status_code == 200
                assert response.headers["X-Countersign-Mode"] == "replay"
                assert response.json() == read(API / fixture)

            detail = await client.get("/api/invoices/details_changed")
            assert detail.json() == read(API / "invoices.json")[-1]
            assert detail.json()["vop"]["bankNameSupplier"] == "Tran Minh Quang"
            response = await client.get(f"{payout_path}/events")
            assert response.status_code == 200
            assert response.headers["X-Countersign-Mode"] == "replay"
            assert response.headers["Content-Type"].startswith("text/event-stream")
            frames = response.text.removesuffix("\n\n").split("\n\n")
            assert frames.pop() == "event: end\ndata: {}"
            events = [json.loads(frame.removeprefix("data: ")) for frame in frames]
            assert events == read(API / "payout-events.json")
            assert (
                next(event for event in events if event["step"] == "vault_funded")["txHash"]
                == recorded["withdrawal_tx_hash"]
            )
            assert events[-1]["step"] == "remainder_returned"
            assert events[-1]["txHash"] == recorded["remainder"]["tx_hash"]
            times = [datetime.fromisoformat(event["at"]) for event in events]
            assert [call.args[0] for call in sleep.await_args_list] == [
                max(0.3, min(2.5, (end - start).total_seconds() / 10))
                for start, end in pairwise(times)
            ]
            response = await client.get(passport_path)
            assert response.status_code == 200
            assert response.headers["X-Countersign-Mode"] == "replay"
            assert response.json() == read(API / "passport.json")
            assert [approval["kind"] for approval in response.json()["approvals"]] == ["custody"]
            csv = await client.get(f"{passport_path}/csv")
            assert csv.status_code == 200
            assert csv.headers["X-Countersign-Mode"] == "replay"
            assert recorded["order"]["id"] in csv.text

            missing = await client.get("/api/unknown")
            assert missing.status_code == 404
            assert missing.headers["X-Countersign-Mode"] == "replay"

            services = app.state.api_services
            saved = services.payouts.get(recorded["id"])
            assert saved is not None
            actual = TypeAdapter(Payout).dump_python(saved, mode="json")
            quote = actual["quote"]
            assert quote.pop("recipient") == {
                "bank_bin": saved.recipient.bank_bin,
                "account_number": saved.recipient.account_number,
            }
            assert actual["custody_approvals"] == [
                ["Treasury approver (Fystack)", "2026-12-10T18:31:36.249652Z"]
            ]
            for field, value in recorded.items():
                if field in {
                    "withdrawal_started_at",
                    "paid_at",
                    "quote",
                    "order",
                    "payment",
                    "remainder",
                }:
                    # The recording and the serializer use equivalent UTC suffixes.
                    value = json.loads(json.dumps(value).replace("+00:00", "Z"))
                if field == "quote":
                    assert actual[field]["recipient_name"] is None
                    value = {**value, "recipient_name": None, "rate": None}
                assert actual[field] == value, field

            before = services.invoices.list(), services.batches.get("batch-match"), saved
            for path in (
                "/api/invoices",
                "/api/batches",
                "/api/batches/batch-match/approve",
                "/api/batches/batch-match/payout",
                "/api/payouts/batch-match/decision",
                "/api/payouts/batch-match/reapprove",
                "/api/payouts/batch-match/cancel",
            ):
                for headers in ({}, {"Authorization": "Bearer demo-operator"}):
                    response = await client.post(
                        path,
                        content="{malformed",
                        headers={"Content-Type": "application/json", **headers},
                    )
                    assert response.status_code == 403
                    assert response.json() == {"detail": REFUSAL}
                    assert response.headers["X-Countersign-Mode"] == "replay"
            assert (
                services.invoices.list(),
                services.batches.get("batch-match"),
                services.payouts.get(saved.id),
            ) == before
            assert services.schedule_payout is None

    with respx.mock(assert_all_called=False):
        asyncio.run(exercise())

    assert sentinel.read_bytes() == b"live database sentinel"


def test_live_meta_and_unauthenticated_write():
    async def exercise():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=build_app(Settings(countersign_mode="live"))),
            base_url="http://test",
        ) as client:
            response = await client.get("/api/meta")
            assert response.json() == {
                "mode": "live",
                "network": "testnet",
                "recordedAt": None,
                "recording": None,
            }
            assert response.headers["X-Countersign-Mode"] == "live"
            response = await client.post("/api/batches/batch-match/payout")
            assert response.status_code == 401
            assert response.headers["X-Countersign-Mode"] == "live"

    asyncio.run(exercise())


def test_unhandled_api_error_still_identifies_the_mode():
    app = build_app(Settings(countersign_mode="replay"))

    @app.get("/api/test-error")
    async def broken_route():
        raise RuntimeError("unexpected failure")

    async def exercise():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False, root_path="/demo"),
            base_url="http://test",
        ) as client:
            response = await client.get("/demo/api/test-error")
            assert response.status_code == 500
            assert response.headers["X-Countersign-Mode"] == "replay"
            response = await client.post("/demo/api/invoices")
            assert response.status_code == 403
            assert response.headers["X-Countersign-Mode"] == "replay"

    asyncio.run(exercise())


def test_replay_gateways_require_recorded_terms_and_run_the_guard():
    source = ReplayRecording.load(RECORDING)
    final = source.evidence.final
    clock = ReplayClock(source.recorded_at)
    custody = ReplayCustodyGateway(source, clock)
    offramp = ReplayOffRampGateway(source, clock)
    ledger = ReplayLedgerGateway(source, clock)
    order, quote, rail, payment = final.order, final.quote, final.rail, final.payment
    assert order and quote and rail and payment

    with pytest.raises(ReplayMismatch, match="No recorded Gaian parseQr"):
        offramp.parse_qr("other QR")
    with pytest.raises(ReplayMismatch, match="quote fiat amount"):
        offramp.quote(final.qr, Decimal(1), final.fiat_currency)
    with pytest.raises(ReplayMismatch, match="withdrawal idempotency key"):
        custody.request_withdrawal(final.approved_ceiling, rail.vault_address, "unknown key")
    with pytest.raises(ReplayMismatch, match="Gaian quote ID"):
        offramp.recover_order("unknown quote", rail.vault_address, final.order_request_key)
    with pytest.raises(ReplayMismatch, match="Gaian order ID"):
        offramp.order_status("unknown order")
    with pytest.raises(ReplayMismatch, match="No recorded Stellar transaction"):
        ledger.find_transaction("unknown hash")

    assert ledger.usdc_balance(rail.vault_address) == final.approved_ceiling
    expected = order.expected_payment(rail)
    assert ledger.check_xdr(order.encoded_xdr, expected).ok
    with pytest.raises(XdrRejected, match="memo"):
        ledger.sign_if_valid(order.encoded_xdr, replace(expected, memo="wrong memo"))
    assert ledger.sign_if_valid(order.encoded_xdr, expected) == payment
    assert ledger.find_transaction(payment.tx_hash) == LedgerStatus.NOT_FOUND
    assert ledger.submit(payment.xdr) == payment.tx_hash
    assert ledger.find_transaction(payment.tx_hash) == LedgerStatus.CONFIRMED
    assert ledger.usdc_balance(rail.vault_address) == final.remainder_due()


def test_replay_fx_uses_reflector_simulation():
    oracle = ReplayFxOracle(ReplayRecording.load(RECORDING).reflector)
    assert oracle.usd_per_unit("PHP") == OracleRate(
        Decimal("0.01559310118460"), datetime.fromtimestamp(1796928300, UTC)
    )
    assert oracle.usd_per_unit("VND") is None
    assert oracle.usd_per_unit("XXX") is None


def test_recording_is_current(tmp_path):
    result = _build_recording(PROJECT, tmp_path / "recording.json")
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "recording.json").read_bytes() == RECORDING.read_bytes()


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        (("payment", "tx_hash"), None, "payment transaction hash"),
        (("order", "memo"), None, "payment memo"),
        (("order", "encoded_xdr"), ("remainder", "xdr"), "payment XDR transaction hash"),
    ],
)
def test_builder_and_loader_reject_conflicting_recording(tmp_path, field, value, error):
    source_dir = tmp_path / "source"
    copytree(PROJECT / "tests/fixtures", source_dir / "tests/fixtures")
    copytree(PROJECT / "demo", source_dir / "demo", ignore=lambda *_: ["replay"])
    source_file = source_dir / "tests/fixtures/api/live/e2e-payout-record.json"
    payload = read(source_file)
    replacement = payload[value[0]][value[1]] if value else "different"
    payload[field[0]][field[1]] = replacement
    source_file.write_text(json.dumps(payload))
    output = tmp_path / "broken.json"
    result = _build_recording(source_dir, output)
    assert result.returncode != 0
    assert error in result.stderr
    assert not output.exists()

    recording = read(RECORDING)
    recording["payout"][field[0]][field[1]] = replacement
    output.write_text(json.dumps(recording))
    with pytest.raises(ReplayMismatch, match=error):
        ReplayRecording.load(output)


def _build_recording(project, output):
    return subprocess.run(
        [
            sys.executable,
            str(PROJECT / "scripts/build_replay_recording.py"),
            "--project",
            str(project),
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
