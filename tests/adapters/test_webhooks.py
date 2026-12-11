import asyncio
import hmac
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from nacl.signing import SigningKey
from test_http_routes import RAIL, FakeGateways, _client, _qr

from countersign import bootstrap
from countersign.application.execute_payout import ExecutePayout
from countersign.domain.payout import (
    GaianStatus,
    Order,
    OrderStatus,
    Payout,
    PayoutState,
    Withdrawal,
    WithdrawalRef,
    WithdrawalStatus,
)
from countersign.domain.vop import BankDetails
from countersign.entrypoints.app import create_app
from countersign.entrypoints.settings import Settings

NOW = datetime(2026, 12, 10, 12, tzinfo=UTC)
TEST_HMAC_KEY = "local-webhook-test"
GAIAN_EVENT = "order.status.updated"
FYSTACK_EVENT = "withdrawal.confirmed"


def _gaian(order_id="order", *, event=GAIAN_EVENT, age=0, delivery="delivery-1"):
    payload = {
        "statusLabel": "Pending",
        "status": 1,
        "orderId": order_id,
        "updatedAt": NOW.isoformat(),
        "amount": "999999",
    }
    body = json.dumps(payload, indent=2).encode()
    timestamp = str(int(NOW.timestamp()) - age)
    digest = hmac.digest(TEST_HMAC_KEY.encode(), timestamp.encode() + b"." + body, "sha256")
    return {
        "content": body,
        "headers": {
            "X-Gaian-Signature": f"sha256={digest.hex()}",
            "X-Gaian-Timestamp": timestamp,
            "X-Gaian-Event": event,
            "X-Gaian-Delivery": delivery,
        },
    }


def _fystack(key, *, event=FYSTACK_EVENT, metadata=True, webhook_id="hook"):
    # Build the signed bytes independently, including nested and non-ASCII values.
    status = "FAILED" if event == "withdrawal.failed" else "SUCCESS"
    extra = f',"status":"{status}","updated_at":"{NOW.isoformat()}"' if metadata else ""
    canonical = (
        '{"event":"'
        + event
        + '","payload":{"id":"withdrawal","nested":[{"a":"Đ","z":1}]'
        + extra
        + f'}},"resource_id":"resource","url":"https://example.test","webhook_id":"{webhook_id}"}}'
    ).encode()
    payload = json.loads(canonical)
    payload["payload"]["nested"][0] = {"z": 1, "a": "Đ"}
    body = json.dumps(dict(reversed(list(payload.items()))), indent=2).encode()
    signature = key.sign(canonical).signature.hex()
    return {"content": body, "headers": {"x-webhook-signature": signature}}


@pytest.fixture
def signing_key(monkeypatch):
    key = SigningKey.generate()
    monkeypatch.setenv("GAIAN_WEBHOOK_SECRET", TEST_HMAC_KEY)
    monkeypatch.setenv("FYSTACK_WEBHOOK_PUBLIC_KEY", key.verify_key.encode().hex())
    return key


def _payout():
    return Payout(
        "payout",
        "key",
        _qr(),
        Decimal(125000),
        "VND",
        Decimal("1.2592593"),
        BankDetails("970407", "00123456"),
    )


@pytest.fixture
def webhooks(tmp_path, monkeypatch, signing_key):
    poller = Mock(spec=bootstrap.PayoutPoller)
    settings = Settings(db_path=tmp_path / "payouts.sqlite3")
    monkeypatch.setattr(bootstrap, "_configure_gaian", lambda *_: None)
    monkeypatch.setattr(bootstrap, "_configure_poller", lambda *_: poller)
    monkeypatch.setattr(bootstrap, "_SystemClock", lambda: SimpleNamespace(now=lambda: NOW))
    app = create_app(settings)
    with TestClient(app) as client:
        yield client, app.state.api_services.payouts, poller.schedule, signing_key, settings


def _seed(repository, provider, *, out_of_order=False):
    payout = _payout()
    if provider == "gaian":
        state = PayoutState.ORDERED if out_of_order else PayoutState.GAIAN_VERIFIED
        order = Order("order", "deposit", "memo", "unsigned", NOW, Decimal("1.2345679"))
        payout = replace(payout, state=state, order=order)
    else:
        state = PayoutState.VAULT_FUNDED if out_of_order else PayoutState.WITHDRAWAL_REQUESTED
        payout = replace(payout, state=state, withdrawal_ref=WithdrawalRef("withdrawal"))
    return repository.save(payout)


@pytest.mark.parametrize(
    "problem",
    [
        "missing",
        "incorrect",
        "non-ascii",
        "expired",
        "future",
        "malformed-timestamp",
        "tampered-json",
        "reserialized-json",
    ],
)
def test_gaian_rejects_bad_signatures_and_timestamps_without_claiming_event(webhooks, problem):
    client, repository, schedule, _, _ = webhooks
    payout = _seed(repository, "gaian")
    request = _gaian(age={"expired": 301, "future": -301}.get(problem, 0))
    headers = request["headers"]
    if problem == "missing":
        del headers["X-Gaian-Signature"]
    elif problem == "incorrect":
        headers["X-Gaian-Signature"] = "sha256=" + "0" * 64
    elif problem == "non-ascii":
        request["headers"] = [
            (name.encode(), value.encode() if name != "X-Gaian-Signature" else b"sha256=\xff")
            for name, value in headers.items()
        ]
    elif problem == "malformed-timestamp":
        headers["X-Gaian-Timestamp"] = "yesterday"
    elif problem == "tampered-json":
        request["content"] = request["content"].replace(b"999999", b"123456")
    elif problem == "reserialized-json":
        request["content"] = json.dumps(json.loads(request["content"])).encode()

    assert client.post("/webhooks/gaian", **request).status_code == 400
    assert repository.get(payout.id) == payout
    schedule.assert_not_called()
    accepted = client.post("/webhooks/gaian", **_gaian())
    assert accepted.status_code == 202
    schedule.assert_called_once_with(payout.id)


@pytest.mark.parametrize("problem", ["missing", "incorrect", "malformed", "tampered-json"])
def test_fystack_rejects_bad_signatures_without_claiming_event(webhooks, problem):
    client, repository, schedule, key, _ = webhooks
    payout = _seed(repository, "fystack")
    request = _fystack(key)
    if problem == "missing":
        request["headers"].clear()
    elif problem == "incorrect":
        request = _fystack(SigningKey.generate())
    elif problem == "malformed":
        request["headers"]["x-webhook-signature"] = "not-hex"
    else:
        payload = json.loads(request["content"])
        payload["payload"]["nested"][0]["z"] = 2
        request["content"] = json.dumps(payload).encode()

    assert client.post("/webhooks/fystack", **request).status_code == 400
    assert repository.get(payout.id) == payout
    schedule.assert_not_called()
    accepted = client.post("/webhooks/fystack", **_fystack(key))
    assert accepted.status_code == 202
    schedule.assert_called_once_with(payout.id)


@pytest.mark.parametrize("provider", ["gaian", "fystack"])
def test_duplicates_are_persisted_across_app_lifetimes(webhooks, provider):
    client, repository, schedule, key, settings = webhooks
    payout = _seed(repository, provider)
    path = f"/webhooks/{provider}"
    first = _gaian(age=300) if provider == "gaian" else _fystack(key, metadata=False)
    retry = (
        _gaian(age=-300, delivery="delivery-2")
        if provider == "gaian"
        else {
            **first,
            "content": json.dumps(json.loads(first["content"]), ensure_ascii=False).encode(),
        }
    )
    assert client.post(path, **first).status_code == 202
    with TestClient(create_app(settings)) as restarted:
        response = restarted.post(path, **retry)
        assert response.status_code == 200
        assert response.json() == {"duplicate": True}
    schedule.assert_called_once_with(payout.id)
    assert repository.get(payout.id) == payout


def test_fystack_deduplicates_metadata_across_webhook_registrations(webhooks):
    client, repository, schedule, key, _ = webhooks
    payout = _seed(repository, "fystack")
    assert client.post("/webhooks/fystack", **_fystack(key)).status_code == 202
    retry = client.post("/webhooks/fystack", **_fystack(key, webhook_id="other"))
    assert retry.status_code == 200
    assert retry.json() == {"duplicate": True}
    schedule.assert_called_once_with(payout.id)


def test_unknown_payout_is_logged_ignored_and_deduplicated(webhooks, caplog):
    client, repository, schedule, _, _ = webhooks
    payout = _seed(repository, "gaian")
    with caplog.at_level("INFO"):
        response = client.post("/webhooks/gaian", **_gaian("unknown"))
    assert response.status_code == 200
    assert response.json() == {"ignored": True}
    assert "unknown payout" in caplog.text
    assert TEST_HMAC_KEY not in caplog.text
    assert "999999" not in caplog.text
    assert client.post("/webhooks/gaian", **_gaian("unknown")).json() == {"duplicate": True}
    assert repository.get(payout.id) == payout
    schedule.assert_not_called()


@pytest.mark.parametrize("provider", ["gaian", "fystack"])
def test_out_of_order_event_is_logged_and_ignored(webhooks, provider, caplog):
    client, repository, schedule, key, _ = webhooks
    payout = _seed(repository, provider, out_of_order=True)
    with caplog.at_level("INFO"):
        response = client.post(
            f"/webhooks/{provider}", **(_gaian() if provider == "gaian" else _fystack(key))
        )
    assert response.status_code == 200
    assert response.json() == {"ignored": True}
    assert "out of order" in caplog.text
    assert "payout=payout" in caplog.text
    assert repository.get(payout.id) == payout
    schedule.assert_not_called()


@pytest.mark.parametrize("provider", ["gaian", "fystack"])
def test_unsupported_signed_event_is_ignored(webhooks, provider, caplog):
    client, repository, schedule, key, _ = webhooks
    _seed(repository, provider)
    request = (
        _gaian(event="user.updated")
        if provider == "gaian"
        else _fystack(key, event="withdrawal.pending")
    )
    with caplog.at_level("INFO"):
        response = client.post(f"/webhooks/{provider}", **request)
    assert response.status_code == 200
    assert response.json() == {"ignored": True}
    assert "ignored" in caplog.text
    schedule.assert_not_called()


@pytest.mark.parametrize("provider", ["gaian", "fystack"])
def test_unconfigured_webhook_is_unavailable(webhooks, provider):
    _, _, schedule, _, settings = webhooks
    field = "gaian_webhook_secret" if provider == "gaian" else "fystack_webhook_public_key"
    with TestClient(create_app(settings.model_copy(update={field: None}))) as client:
        response = client.post(f"/webhooks/{provider}")
    assert response.status_code == 503
    assert response.json() == {"detail": "webhook not configured"}
    schedule.assert_not_called()


@pytest.mark.parametrize("provider", ["gaian", "fystack"])
def test_replay_rejects_webhooks_before_examining_body(provider):
    with TestClient(create_app(Settings(countersign_mode="replay"))) as client:
        response = client.post(f"/webhooks/{provider}", content=b"{malformed")
    assert response.status_code == 403
    assert response.headers["X-Countersign-Mode"] == "replay"
    assert "read-only replay" in response.json()["detail"]


class WaitingGateways(FakeGateways):
    def __init__(self):
        super().__init__()
        self.funding = WithdrawalStatus.PENDING_APPROVAL
        self.funding_checked = False
        self.processing_checks = 0
        self.submissions = []

    def withdrawal_status(self, ref):
        assert ref == WithdrawalRef("withdrawal")
        status = self.funding
        tx_hash = "funding-hash" if status == WithdrawalStatus.SUCCESS else None
        self.funding_checked = True
        return Withdrawal(status, tx_hash)

    def quote(self, qr, fiat_amount, fiat_currency):
        return replace(
            super().quote(qr, fiat_amount, fiat_currency), expires_at=NOW + timedelta(seconds=120)
        )

    def place_order(self, quote_id, payer_address, idempotency_key):
        return replace(
            super().place_order(quote_id, payer_address, idempotency_key),
            expires_at=NOW + timedelta(minutes=5),
        )

    def order_status(self, order_id):
        assert order_id == "order"
        status = self.fiat_status
        if status == GaianStatus.PROCESSING:
            self.processing_checks += 1
        tx_hash = "payment-hash" if status != GaianStatus.AWAITING_DEPOSIT else None
        return OrderStatus(status, tx_hash)

    def submit(self, signed_xdr):
        self.submissions.append(signed_xdr)
        return super().submit(signed_xdr)


def test_webhooks_wake_existing_poller_and_match_polling_without_extra_money_steps(
    tmp_path, monkeypatch, signing_key
):
    async def until(predicate):
        async with asyncio.timeout(3):
            while not predicate():
                await asyncio.sleep(0.005)

    async def run(*, via_webhooks):
        gateway = WaitingGateways()
        path = tmp_path / ("webhooks" if via_webhooks else "polling")
        path.mkdir()
        monkeypatch.setattr(bootstrap, "_SystemClock", lambda: SimpleNamespace(now=lambda: NOW))
        monkeypatch.setattr(bootstrap, "_configure_gaian", lambda *_: gateway)

        def configure_poller(settings, clients, payouts, offramp, clock, events):
            execute = ExecutePayout(payouts, gateway, offramp, gateway, events, clock, RAIL)
            return bootstrap.PayoutPoller(
                payouts, execute, events, clock, interval=60 if via_webhooks else 0.01
            )

        monkeypatch.setattr(bootstrap, "_configure_poller", configure_poller)
        app = create_app(Settings(db_path=path / "payouts.sqlite3"))
        async with app.router.lifespan_context(app), _client(app) as client:
            services = app.state.api_services
            payout = services.payouts.save(_payout())
            services.schedule_payout(payout.id)

            def state():
                return services.payouts.get(payout.id).state

            await until(lambda: gateway.funding_checked)
            assert state() == PayoutState.WITHDRAWAL_REQUESTED
            gateway.funding = WithdrawalStatus.SUCCESS
            if via_webhooks:
                # The signed failure signal should trigger a status check and see SUCCESS.
                request = _fystack(signing_key, event="withdrawal.failed")
                responses = await asyncio.gather(
                    client.post("/webhooks/fystack", **request),
                    client.post("/webhooks/fystack", **request),
                )
                assert sorted(response.status_code for response in responses) == [200, 202]
                assert next(r for r in responses if r.status_code == 200).json() == {
                    "duplicate": True
                }
            await until(lambda: gateway.processing_checks >= 2)
            assert state() == PayoutState.GAIAN_VERIFIED

            gateway.fiat_status = GaianStatus.COMPLETED
            if via_webhooks:
                # The signed pending status and amount are ignored. The provider returns COMPLETED.
                assert (await client.post("/webhooks/gaian", **_gaian())).status_code == 202
            await until(lambda: state() == PayoutState.REMAINDER_RETURNED)
            final = services.payouts.get(payout.id)
            if via_webhooks:
                retry = await client.post("/webhooks/gaian", **_gaian(delivery="retry"))
                assert retry.json() == {"duplicate": True}
                assert services.payouts.get(payout.id) == final
            assert final.outcome == PayoutState.COMPLETED
            assert len(gateway.withdrawal_keys) == 1
            assert gateway.submissions == ["payment-hash", "remainder-hash"]
            return final

    assert asyncio.run(run(via_webhooks=True)) == asyncio.run(run(via_webhooks=False))
