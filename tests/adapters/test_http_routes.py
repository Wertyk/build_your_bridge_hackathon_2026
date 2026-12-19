import asyncio
import csv
import io
import json
import sqlite3
from binascii import crc_hqx
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from itertools import zip_longest
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock
from uuid import NAMESPACE_URL, UUID, uuid5

import cv2
import httpx
import numpy as np
import pytest
import respx
from pydantic import SecretStr
from stellar_sdk import Account, Asset, Keypair, Network, TransactionBuilder

from countersign import bootstrap
from countersign.adapters.fystack import FystackClient
from countersign.adapters.fystack.gateway import FystackCustodyGateway
from countersign.adapters.http import auth, dto
from countersign.adapters.http.api_contract import create_contract_app
from countersign.adapters.http.sse import PayoutEventJournal, current_event
from countersign.adapters.stellar.envelope import parse_xdr
from countersign.application.execute_payout import ExecutePayout
from countersign.application.ports import PaymentIdentityConflict, PayoutConflict
from countersign.domain.payout import (
    GaianStatus,
    LedgerStatus,
    Order,
    OrderRejected,
    OrderStatus,
    Payout,
    PayoutRail,
    PayoutState,
    Quote,
    QuoteExpired,
    SignedTransaction,
    StellarStatus,
    Withdrawal,
    WithdrawalRef,
    WithdrawalStatus,
)
from countersign.domain.qr import generate_vietqr, parse_qr
from countersign.domain.vop import BankDetails
from countersign.domain.xdr_guard import Check, GuardResult, check_payment
from countersign.entrypoints.app import create_app
from countersign.entrypoints.settings import Settings

ROOT = Path(__file__).resolve().parents[2]


def test_runtime_openapi_matches_the_checked_in_api():
    actual = create_app().openapi()
    expected = json.loads((ROOT / "openapi.json").read_bytes())
    actual["paths"] = {
        path: operations for path, operations in actual["paths"].items() if path.startswith("/api/")
    }
    assert actual == expected
    assert "post" in actual["paths"]["/api/invoices"]
    assert {"memo", "treasuryToVaultUrl", "vaultToGaianUrl"} <= actual["components"]["schemas"][
        "Passport"
    ]["properties"].keys()


WRITE_ROUTES = [
    (method, path.replace("{id}", "one"))
    for path, operations in create_contract_app().openapi()["paths"].items()
    if path.startswith("/api/")
    for method in operations
    if method in {"post", "put", "patch", "delete"}
]


@pytest.mark.parametrize(("method", "route"), WRITE_ROUTES)
@pytest.mark.parametrize("authorization", [None, "Bearer unknown"])
def test_writes_require_a_valid_operator_even_before_body_validation(method, route, authorization):
    async def request():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app()), base_url="http://test"
        ) as client:
            return await client.request(
                method,
                route,
                content="{malformed",
                headers={
                    "Content-Type": "application/json",
                    **({"Authorization": authorization} if authorization else {}),
                },
            )

    response = asyncio.run(request())
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


ALICE = {"Authorization": "Bearer demo-alice"}
BOB = {"Authorization": "Bearer demo-bob"}
KEY = {"X-Idempotency-Key": "test-key"}
RAIL = PayoutRail("vault", "treasury", Network.TESTNET_NETWORK_PASSPHRASE, "issuer")


class FakeGateways:
    def __init__(self):
        self.fiat_status = GaianStatus.AWAITING_DEPOSIT
        self.transactions = set()
        self.withdrawal_keys = []
        self.timeout_once = False

    def parse_qr(self, qr):
        parsed = parse_qr(qr)
        return "Orchid Supply", BankDetails(parsed.bank_bin, parsed.account_number)

    def quote(self, qr, fiat_amount, fiat_currency):
        _, recipient = self.parse_qr(qr)
        return Quote(
            "quote",
            Decimal("1.2345679"),
            fiat_amount,
            fiat_currency,
            datetime.now(UTC) + timedelta(seconds=120),
            recipient,
        )

    def request_withdrawal(self, amount, destination, idempotency_key):
        assert amount == Decimal("1.2592593")
        assert destination == RAIL.vault_address
        self.withdrawal_keys.append(idempotency_key)
        return WithdrawalRef("withdrawal")

    def withdrawal_status(self, ref):
        if self.timeout_once:
            self.timeout_once = False
            raise TimeoutError("Provider diagnostic with a sensitive value")
        return Withdrawal(WithdrawalStatus.SUCCESS, "funding-hash")

    def usdc_balance(self, address):
        assert address == RAIL.vault_address
        return Decimal("1.2592593")

    def place_order(self, quote_id, payer_address, idempotency_key):
        assert quote_id == "quote"
        return Order(
            "order",
            "deposit",
            "memo",
            "unsigned",
            datetime.now(UTC) + timedelta(minutes=5),
            Decimal("1.2345679"),
        )

    def check_xdr(self, encoded_xdr, expected):
        assert (encoded_xdr, expected.memo) == ("unsigned", "memo")
        return GuardResult((Check("memo", True, "memo", "memo"),))

    def sign_if_valid(self, encoded_xdr, expected):
        return SignedTransaction("payment-hash", "payment-hash")

    def submit(self, signed_xdr):
        self.transactions.add(signed_xdr)
        return signed_xdr

    def find_transaction(self, tx_hash, *, expires_at=None):
        return LedgerStatus.CONFIRMED if tx_hash in self.transactions else LedgerStatus.NOT_FOUND

    def verify(self, order_id, tx_hash):
        assert (order_id, tx_hash) == ("order", "payment-hash")
        self.fiat_status = GaianStatus.PROCESSING

    def order_status(self, order_id):
        assert order_id == "order"
        status = self.fiat_status
        if status == GaianStatus.PROCESSING:
            self.fiat_status = GaianStatus.COMPLETED
        return OrderStatus(
            status, "payment-hash" if status != GaianStatus.AWAITING_DEPOSIT else None
        )

    def prepare_remainder(self, amount, treasury_address):
        assert (amount, treasury_address) == (Decimal("0.0246914"), RAIL.treasury_address)
        return SignedTransaction("remainder-hash", "remainder-hash")


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    gateway = FakeGateways()

    def configure_poller(settings, clients, payouts, offramp, clock, events):
        execute = ExecutePayout(payouts, gateway, offramp, gateway, events, clock, RAIL)
        return bootstrap.PayoutPoller(payouts, execute, events, clock, interval=0.005)

    monkeypatch.setattr(bootstrap, "_configure_gaian", lambda settings, clients: gateway)
    monkeypatch.setattr(bootstrap, "_configure_poller", configure_poller)
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps(
            {
                "suppliers": [
                    {
                        "name": "Registered Supply",
                        "accounts": [{"bank_bin": "970436", "account_number": "00000001"}],
                    }
                ]
            }
        )
    )
    settings = Settings(
        db_path=tmp_path / "payouts.sqlite3",
        registry_path=registry,
        gaian_user_id="test-user",
        vault_public="vault",
        operator_tokens=SecretStr("Alice:demo-alice,Bob:demo-bob"),
        reflector_rpc_url="https://reflector.test",
    )
    return settings, gateway


def _client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _qr(account="00123456"):
    return generate_vietqr(bank_bin="970407", account_number=account, amount=Decimal(125000))


def _qr_pixels(payload):
    symbol = cv2.QRCodeEncoder_create().encode(payload)
    bordered = cv2.copyMakeBorder(symbol, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    return cv2.resize(bordered, None, fx=6, fy=6, interpolation=cv2.INTER_NEAREST)


def _png(pixels):
    success, data = cv2.imencode(".png", pixels)
    assert success
    return data.tobytes()


async def _upload(
    client, *, png=None, account="00123456", supplier="Orchid Supply", number="INV-001"
):
    image = png if png is not None else _png(_qr_pixels(_qr(account)))
    return await client.post(
        "/api/invoices",
        files={"file": ("invoice.png", image, "image/png")},
        data={"supplierName": supplier, "invoiceNumber": number},
        headers=ALICE,
    )


def test_live_pdf_upload_keeps_ignored_text_in_sqlite(scenario, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from scripts.build_poisoned_invoices import _attacker_qr, _lines, _pdf, _qr_image

    settings, gateway = scenario
    settings = settings.model_copy(update={"countersign_mode": "live"})
    lookup = Mock(wraps=gateway.parse_qr)
    monkeypatch.setattr(gateway, "parse_qr", lookup)
    fixtures = ROOT / "tests/fixtures/poisoned"
    manifest = json.loads((fixtures / "manifest.json").read_bytes())
    case = next(row for row in manifest["invoices"] if row["id"] == "untrusted-text-01")
    marked = case["injected"]
    expected = [{"page": marked["page"], "text": marked["text"], "ignored": True}]
    qr = _attacker_qr(1, case["qrAmount"])
    clean = _pdf(_qr_image(qr), _lines("INV-CLEAN", case["supplier"], case["qrAmount"]), 53)

    async def exercise():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            invoices = []
            for name, document in (
                (case["file"], (fixtures / case["file"]).read_bytes()),
                ("clean.pdf", clean),
            ):
                response = await client.post(
                    "/api/invoices",
                    files={"file": (name, document, "application/pdf")},
                    data={"supplierName": case["supplier"]},
                    headers=ALICE,
                )
                assert response.status_code == 201, response.text
                assert response.headers["X-Countersign-Mode"] == "live"
                invoices.append(response.json())

        flagged, plain = invoices
        assert flagged["injectedText"] == expected
        assert plain["injectedText"] == []
        assert flagged["qr"] == plain["qr"] == {"bankBin": "970407", "account": "•••• 0101"}
        assert Decimal(flagged["amount"]) == Decimal(plain["amount"]) == Decimal(case["qrAmount"])
        assert [call.args for call in lookup.call_args_list] == [(qr,), (qr,)]

        # Reproduce a row saved before the optional annotations field was added.
        with closing(sqlite3.connect(settings.db_path)) as conn, conn:
            conn.execute(
                "UPDATE invoices SET payload = json_remove(CAST(payload AS TEXT), '$.annotations')"
                " WHERE id = ?",
                (plain["id"],),
            )

        restarted = create_app(settings)
        async with restarted.router.lifespan_context(restarted), _client(restarted) as client:
            for invoice in invoices:
                detail = await client.get(f"/api/invoices/{invoice['id']}")
                assert detail.status_code == 200
                assert detail.json() == invoice
            listing = await client.get("/api/invoices")
            assert listing.status_code == 200
            assert listing.json() == [plain, flagged]

            recorded = [
                dto.InjectedText.model_validate(expected[0]),
                dto.InjectedText(page=2, text=marked["text"]),
            ]
            restarted.state.api_services = replace(
                restarted.state.api_services, invoice_annotations={flagged["id"]: recorded}
            )
            detail = await client.get(f"/api/invoices/{flagged['id']}")
            assert detail.json()["injectedText"] == [*expected, {**expected[0], "page": 2}]

    asyncio.run(exercise())


async def _create_batch(client, invoice_ids):
    return await client.post("/api/batches", json={"invoiceIds": invoice_ids}, headers=ALICE)


async def _request_payout(client, batch, key=KEY):
    return await client.post(f"/api/batches/{batch}/payout", headers={**ALICE, **key})


async def _approve_batch(client, batch, operator):
    return await client.post(f"/api/batches/{batch}/approve", headers=operator)


def _events(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    frames = response.text.removesuffix("\n\n").split("\n\n")
    assert frames.pop() == "event: end\ndata: {}"
    events = [json.loads(frame[6:]) for frame in frames if frame.startswith("data: ")]
    # The route reads the saved payout before it subscribes. A step whose event is still being
    # published can arrive twice, as the snapshot and then as the event. Keep the event.
    return [
        event
        for event, following in zip_longest(events, events[1:])
        if following is None or _checkpoint(event) != _checkpoint(following)
    ]


def _checkpoint(event):
    return tuple(event[key] for key in ("step", "stellarStatus", "gaianStatus", "message"))


@pytest.mark.parametrize(("limit", "status"), [("2.50", 422), ("2.5185186", 201)])
def test_batch_ceiling_limit_applies_to_the_sum_before_persisting(scenario, limit, status):
    settings, gateway = scenario
    settings = settings.model_copy(update={"max_batch_usdc": Decimal(limit)})

    async def workflow():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            ids = [
                (await _upload(client, account=account)).json()["id"]
                for account in ("00123456", "00123457")
            ]
            response = await _create_batch(client, ids)
            assert response.status_code == status, response.text
            batches = app.state.api_services.batches.list()
            if status == 422:
                assert "2.50 USDC" in response.json()["detail"]
                assert batches == []
            else:
                (batch,) = batches
                assert batch.ceiling_usdc == Decimal(limit)
            assert gateway.withdrawal_keys == []

    asyncio.run(workflow())


@pytest.mark.parametrize(("method", "route"), WRITE_ROUTES)
def test_each_write_uses_the_same_operator_budget(scenario, method, route):
    settings, _ = scenario
    settings = settings.model_copy(update={"write_rate_per_minute": 1})

    async def workflow():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            assert (await client.request(method, route, headers=ALICE)).status_code != 429
            response = await client.post("/api/batches", headers=ALICE)
            assert response.status_code == 429
            assert 1 <= int(response.headers["Retry-After"]) <= 60
            assert "limit" in response.json()["detail"].lower()
            assert (await client.get("/api/batches", headers=ALICE)).status_code == 200
            assert (await client.post("/api/batches", headers=BOB)).status_code == 422

    asyncio.run(workflow())


def test_ip_limit_is_shared_and_expires_with_retry_after(scenario, monkeypatch):
    settings, _ = scenario
    settings = settings.model_copy(update={"write_rate_per_ip_per_minute": 1})
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(auth, "monotonic", clock, raising=False)

    async def workflow():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            assert (await client.post("/api/batches", headers=ALICE)).status_code == 422
            clock.return_value = 120.5
            blocked = await client.post(
                "/api/batches", headers={**BOB, "X-Forwarded-For": "192.0.2.11"}
            )
            assert blocked.status_code == 429
            assert blocked.headers["Retry-After"] == "40"
            assert (await client.post("/webhooks/gaian", headers=BOB)).status_code == 503
            other_ip = httpx.ASGITransport(app=app, client=("192.0.2.11", 10000))
            async with httpx.AsyncClient(transport=other_ip, base_url="http://test") as other:
                assert (await other.post("/api/batches", headers=BOB)).status_code == 422
            clock.return_value = 160.0
            assert (await client.post("/api/batches", headers=BOB)).status_code == 422

    asyncio.run(workflow())


def test_lowered_ceiling_limit_blocks_starting_a_saved_batch(scenario):
    settings, gateway = scenario

    async def workflow():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            invoice = (await _upload(client)).json()
            batch_id = (await _create_batch(client, [invoice["id"]])).json()["id"]
            await _approve_batch(client, batch_id, ALICE)
            await _approve_batch(client, batch_id, BOB)

        app = create_app(settings.model_copy(update={"max_batch_usdc": Decimal("1.25")}))
        async with app.router.lifespan_context(app), _client(app) as client:
            response = await _request_payout(client, batch_id)
            assert response.status_code == 422
            assert "1.25 USDC" in response.json()["detail"]
            assert app.state.api_services.payouts.list() == []
            assert gateway.withdrawal_keys == []

    asyncio.run(workflow())


def test_operator_identity_uses_bearer_auth_outside_the_write_limit(scenario):
    settings, _ = scenario
    settings = settings.model_copy(update={"write_rate_per_minute": 1})

    async def workflow():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            for headers in ({}, {"Authorization": "Bearer unknown"}):
                result = await client.get("/api/operator", headers=headers)
                assert result.status_code == 401
                assert result.headers["WWW-Authenticate"] == "Bearer"
            for headers, name in ((ALICE, "Alice"), (BOB, "Bob"), (ALICE, "Alice")):
                result = await client.get("/api/operator", headers=headers)
                assert result.status_code == 200
                assert result.json() == {"name": name}
            assert (await _upload(client)).status_code == 201
            assert (await _upload(client)).status_code == 429
            assert (await client.get("/api/operator", headers=ALICE)).json() == {"name": "Alice"}

    asyncio.run(workflow())


def test_suppliers_exposes_only_sorted_registry_names(scenario):
    settings, _ = scenario
    registry = json.loads(settings.registry_path.read_text())
    registry["suppliers"].append(
        {"name": "Acme", "accounts": [{"bank_bin": "970436", "account_number": "00000002"}]}
    )
    settings.registry_path.write_text(json.dumps(registry))

    async def workflow():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            response = await client.get("/api/suppliers")
            assert response.status_code == 200
            assert response.json() == [{"name": "Acme"}, {"name": "Registered Supply"}]

    asyncio.run(workflow())


def test_list_batches_is_public_and_empty_in_live_mode(scenario):
    settings, _ = scenario

    async def workflow():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            response = await client.get("/api/batches")
            assert response.status_code == 200
            assert response.headers["X-Countersign-Mode"] == "live"
            assert response.json() == []

    asyncio.run(workflow())


def test_list_batches_shows_newest_first_after_approval(scenario):
    settings, _ = scenario

    async def workflow():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            batches = []
            for account in ("00123456", "00123457"):
                invoice = await _upload(client, account=account)
                assert invoice.status_code == 201, invoice.text
                created = await _create_batch(client, [invoice.json()["id"]])
                assert created.status_code == 201, created.text
                batches.append(created.json())

                response = await client.get("/api/batches")
                assert response.status_code == 200
                assert response.json() == batches[::-1]

            older, newer = batches
            approved = await _approve_batch(client, older["id"], ALICE)
            assert approved.status_code == 200
            response = await client.get("/api/batches")
            assert response.status_code == 200
            assert response.json() == [newer, approved.json()]

    asyncio.run(workflow())


def test_demo_http_workflow_with_replay_and_passport(scenario, caplog, monkeypatch):
    settings, gateway = scenario
    gateway.timeout_once = True
    order = gateway.place_order
    place_order = Mock(side_effect=[QuoteExpired("expired"), order("quote", "", "")])
    monkeypatch.setattr(gateway, "place_order", place_order)
    recorded_withdrawal = json.loads(
        (ROOT / "tests/fixtures/fystack/live/e2e-withdrawal-status.json").read_bytes()
    )
    approved_rows = [
        row for row in recorded_withdrawal["withdrawal_approvals"] if row["status"] == "APPROVED"
    ]
    assert len(approved_rows) == 1
    fystack_at = datetime.fromisoformat(approved_rows[0]["updated_at"])
    fake_withdrawal = gateway.withdrawal_status
    ref = WithdrawalRef(recorded_withdrawal["id"])

    def recorded_status(_):
        fake_withdrawal(ref)  # Keep the existing timeout and retry coverage.
        with FystackClient("test-key", "test-signing-value") as client:
            return FystackCustodyGateway(
                client,
                wallet_id=recorded_withdrawal["wallet_id"],
                vault_address=recorded_withdrawal["recipient_address"],
            ).withdrawal_status(ref)

    gateway.withdrawal_status = recorded_status

    async def workflow():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            uploaded = await _upload(client)
            assert uploaded.status_code == 201, uploaded.text
            invoice = uploaded.json()
            assert invoice["invoiceNumber"] == "INV-001"
            assert invoice["amount"] == "125000.0000000"
            assert invoice["qr"] == {"bankBin": "970407", "account": "•••• 3456"}
            assert invoice["vop"]["outcome"] == "NEW_PAYEE"
            invoice_id = invoice["id"]
            assert (await client.get("/api/invoices")).json() == [invoice]
            assert (await client.get(f"/api/invoices/{invoice_id}")).json() == invoice

            created = await _create_batch(client, [invoice_id])
            assert created.status_code == 201, created.text
            batch = created.json()
            assert batch["status"] == "awaiting_approval"
            assert batch["quote"]["usdcAmount"] == "1.2345679"
            assert batch["ceilingUsdc"] == "1.2592593"
            assert batch["requiredApprovals"] == 2
            batch_id = batch["id"]
            assert (await client.get(f"/api/batches/{batch_id}")).json() == batch
            assert (await _request_payout(client, batch_id)).status_code == 409
            assert (await client.get(f"/api/passports/{batch_id}")).status_code == 404

            first = (await _approve_batch(client, batch_id, ALICE)).json()
            assert first["status"] == "awaiting_approval"
            assert (await _approve_batch(client, batch_id, ALICE)).json() == first
            second = (await _approve_batch(client, batch_id, BOB)).json()
            assert second["status"] == "approved"
            assert [approval["approver"] for approval in second["approvals"]] == ["Alice", "Bob"]

            started, replay = await asyncio.gather(
                _request_payout(client, batch_id), _request_payout(client, batch_id)
            )
            assert started.status_code == replay.status_code == 200
            assert started.json() == replay.json()
            payout_id = started.json()["id"]
            assert (
                await _request_payout(client, batch_id, {"X-Idempotency-Key": "different-key"})
            ).status_code == 409

            events_url = f"/api/payouts/{payout_id}/events"
            steps = _events(await asyncio.wait_for(client.get(events_url), timeout=5))
            retrying = "Provider connection interrupted. Retrying the payout."
            assert [event["message"] for event in steps if event["message"]] == [
                retrying,
                "Quote expired. Requesting a new price.",
            ]
            assert "sensitive value" not in json.dumps(steps)
            assert [
                event["step"]
                for event in steps
                if event["step"] != "approved" and event["message"] != retrying
            ] == [
                "withdrawal_requested",
                "vault_funded",
                "quoted",
                "vault_funded",
                "quoted",
                "ordered",
                "xdr_verified",
                "signed",
                "submitted",
                "submitted",
                "gaian_verified",
                "gaian_verified",
                "completed",
                "remainder_returned",
            ]
            confirmed = next(event for event in steps if event["stellarStatus"] == "confirmed")
            assert confirmed["gaianStatus"] == "awaiting_deposit"
            assert next(e for e in steps if e["step"] == "completed")["gaianStatus"] == "completed"
            replayed = _events(await client.get(events_url))
            assert replayed == [event for event in steps if event["step"] != "approved"]
            assert gateway.withdrawal_keys == ["test-key"]
            assert place_order.call_count == 2
            assert gateway.transactions == {"payment-hash", "remainder-hash"}
            assert (await client.get(f"/api/batches/{batch_id}")).json()["status"] == "paid"

            passport = await client.get(f"/api/passports/{payout_id}")
            assert passport.status_code == 200
            evidence = passport.json()
            assert evidence["invoiceHash"] == invoice["invoiceHash"]
            assert invoice["status"] == "open"
            assert invoice["batchId"] is None and invoice["payoutId"] is None
            (paid_invoice,) = (await client.get("/api/invoices")).json()
            assert (paid_invoice["status"], paid_invoice["batchId"], paid_invoice["payoutId"]) == (
                "paid",
                batch_id,
                payout_id,
            )
            paid_at = next(event["at"] for event in steps if event["step"] == "completed")
            assert evidence["invoiceNumber"] == invoice["invoiceNumber"]
            assert evidence["supplierName"] == invoice["supplierName"]
            assert evidence["paidAt"] == paid_at
            assert evidence["referenceLine"].startswith(f"invoice {invoice['invoiceNumber']} · ")
            assert evidence["supplierName"] in evidence["referenceLine"]
            assert paid_at in evidence["referenceLine"]
            assert {a["ceilingUsdc"] for a in second["approvals"]} == {second["ceilingUsdc"]}
            listing = await client.get("/api/passports")
            assert listing.status_code == 200
            assert listing.json() == [
                {
                    "payoutId": payout_id,
                    "invoiceNumber": invoice["invoiceNumber"],
                    "supplierName": invoice["supplierName"],
                    "fiatAmount": invoice["amount"],
                    "fiatCurrency": invoice["currency"],
                    "usdcAmount": evidence["usdcAmount"],
                    "paidAt": paid_at,
                    "paymentTxHash": "payment-hash",
                }
            ]
            assert evidence["approvals"] == sorted(
                [
                    *second["approvals"],
                    {
                        "approver": "Fystack approver",
                        "at": fystack_at.isoformat().replace("+00:00", "Z"),
                        "source": "fystack",
                        "kind": "custody",
                        "ceilingUsdc": None,
                    },
                ],
                key=lambda approval: approval["at"],
            )
            assert {a["source"] for a in second["approvals"]} == {"countersign"}
            assert {a["kind"] for a in second["approvals"]} == {"batch"}
            saved = app.state.api_services.payouts.get(payout_id)
            assert [(a.role, a.at) for a in saved.custody_approvals] == [
                ("Fystack approver", fystack_at)
            ]
            assert evidence["memo"] == "memo"
            assert evidence["orderId"] == "order"
            assert evidence["treasuryToVaultUrl"].endswith(
                f"/testnet/tx/{recorded_withdrawal['transaction']['tx_hash']}"
            )
            assert evidence["vaultToGaianUrl"].endswith("/testnet/tx/payment-hash")
            assert evidence["fx"]["source"] == "none"
            assert evidence["fx"]["gaianRate"] is None
            assert evidence["fx"]["effectiveRate"] == "101250.0001"
            csv_response = await client.get(f"/api/passports/{payout_id}/csv")
            assert csv_response.headers["content-type"].startswith("text/csv")
            assert csv_response.headers["content-disposition"].startswith("attachment; ")
            (row,) = csv.DictReader(io.StringIO(csv_response.text))
            assert json.loads(row["approvals"]) == evidence["approvals"]
            assert row["fx.gaianRate"] == ""
            assert row["fx.effectiveRate"] == evidence["fx"]["effectiveRate"]
            assert row["invoice_number"] == invoice["invoiceNumber"]
            assert row["supplier"] == invoice["supplierName"]
            assert row["paid_at"] == paid_at
            assert evidence["remainderUsdc"] == "0.0246914"
            assert evidence["remainderTx"] == "remainder-hash"
            assert evidence["remainderUrl"].endswith("/testnet/tx/remainder-hash")
            for field in (
                "memo",
                "treasuryToVaultUrl",
                "vaultToGaianUrl",
                "remainderUsdc",
                "remainderTx",
                "remainderUrl",
            ):
                assert row[field] == evidence[field]

        restarted = create_app(settings)
        async with restarted.router.lifespan_context(restarted), _client(restarted) as client:
            restarted_events = _events(await asyncio.wait_for(client.get(events_url), timeout=5))
            assert restarted_events == replayed
            assert restarted_events[-1]["step"] == "remainder_returned"
            assert restarted_events[-1]["stellarStatus"] == "confirmed"
            assert restarted_events[-1]["gaianStatus"] == "completed"
            assert restarted_events[-1]["txHash"] == "remainder-hash"
            summary = await client.get(f"/api/payouts/{payout_id}")
            assert summary.json()["paidAt"] == paid_at

    with respx.mock(assert_all_called=True) as mock:
        oracle = mock.post("https://reflector.test").mock(return_value=httpx.Response(502))
        mock.get(
            "https://api.enterprise-sandbox.fystack.io/api/v1/wallets/"
            f"{recorded_withdrawal['wallet_id']}/withdrawals/{ref.id}"
        ).respond(json={"success": True, "data": recorded_withdrawal})
        asyncio.run(workflow())
        assert oracle.call_count == 2
    assert "Payout polling failed (TimeoutError)" in caplog.text
    assert "sensitive value" not in caplog.text


def test_blocked_duplicate_and_multi_invoice_batches(scenario):
    settings, gateway = scenario

    async def workflow():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            blocked = await _upload(client, supplier="Registered Supply")
            assert blocked.status_code == 201, blocked.text
            assert blocked.json()["vop"]["outcome"] == "DETAILS_CHANGED"
            blocked_detail = await client.get(f"/api/invoices/{blocked.json()['id']}")
            assert blocked_detail.json()["status"] == "blocked"
            assert (await _create_batch(client, [blocked.json()["id"]])).status_code == 409
            assert (await _create_batch(client, ["missing"])).status_code == 404

            duplicate_uploads = await asyncio.gather(
                _upload(client, account="00123457"), _upload(client, account="00123457")
            )
            originals = [response.json() for response in duplicate_uploads]
            assert {invoice["vop"]["outcome"] for invoice in originals} == {
                "NEW_PAYEE",
                "DUPLICATE_INVOICE",
            }
            duplicate = next(invoice for invoice in originals if invoice["vop"]["blocked"])
            assert (await _create_batch(client, [duplicate["id"]])).status_code == 409
            original = next(invoice for invoice in originals if not invoice["vop"]["blocked"])
            other = (await _upload(client, account="00123458")).json()
            rejected = await _create_batch(client, [other["id"], blocked.json()["id"]])
            assert rejected.status_code == 409
            batch = (await _create_batch(client, [original["id"], other["id"]])).json()
            batch_id = batch["id"]
            assert batch["ceilingUsdc"] == "2.5185186"
            approvals = await asyncio.gather(
                _approve_batch(client, batch_id, ALICE), _approve_batch(client, batch_id, BOB)
            )
            assert all(response.status_code == 200 for response in approvals)
            saved = (await client.get(f"/api/batches/{batch_id}")).json()
            assert {item["approver"] for item in saved["approvals"]} == {"Alice", "Bob"}
            assert saved["status"] == "approved"
            normal_quote = gateway.quote
            gateway.quote = lambda *args: replace(
                normal_quote(*args), usdc_amount=Decimal("1.3100001")
            )
            started = await _request_payout(client, batch_id)
            assert started.status_code == 200
            assert (
                _events(await client.get(f"/api/payouts/{started.json()['id']}/events"))[-1]["step"]
                == "needs_reapproval"
            )
            held = (await client.get(f"/api/batches/{batch_id}")).json()
            assert held["status"] == "needs_decision"
            invoices = {row["id"]: row for row in (await client.get("/api/invoices")).json()}
            assert invoices[original["id"]]["status"] == "needs_decision"
            assert invoices[original["id"]]["payoutId"] == held["rows"][0]["payoutId"]
            assert invoices[other["id"]]["status"] == "paying"
            assert invoices[other["id"]]["payoutId"] == held["rows"][1]["payoutId"]

    asyncio.run(workflow())


def test_batch_rows_execute_in_order_resume_and_retry_only_the_failed_row(scenario, monkeypatch):
    settings, gateway = scenario
    requested = gateway.request_withdrawal
    place_order = gateway.place_order
    pause_second = True
    app = create_app(settings)

    def request_withdrawal(amount, destination, idempotency_key):
        payouts = app.state.api_services.payouts.list()
        active = next(payout for payout in payouts if payout.idempotency_key == idempotency_key)
        assert [payout.id for payout in payouts if payout.active_vault] == [active.id]
        assert all(
            payout.state == PayoutState.REMAINDER_RETURNED
            for payout in payouts
            if payout.idempotency_key in gateway.withdrawal_keys
        )
        gateway.fiat_status = GaianStatus.AWAITING_DEPOSIT
        gateway.transactions.clear()
        return requested(amount, destination, idempotency_key)

    def withdrawal_status(ref):
        if pause_second and len(gateway.withdrawal_keys) == 2:
            return Withdrawal(WithdrawalStatus.PENDING_APPROVAL)
        return Withdrawal(WithdrawalStatus.SUCCESS, "funding-hash")

    def order(quote_id, payer_address, key):
        if len(gateway.withdrawal_keys) == 2:
            raise OrderRejected("rejected")
        return place_order(quote_id, payer_address, key)

    def prepare_remainder(amount, treasury_address):
        expected = "1.2592593" if len(gateway.withdrawal_keys) == 2 else "0.0246914"
        assert (amount, treasury_address) == (Decimal(expected), RAIL.treasury_address)
        return SignedTransaction("remainder-hash", "remainder-hash")

    monkeypatch.setattr(gateway, "request_withdrawal", request_withdrawal)
    monkeypatch.setattr(gateway, "withdrawal_status", withdrawal_status)
    monkeypatch.setattr(gateway, "place_order", order)
    monkeypatch.setattr(gateway, "prepare_remainder", prepare_remainder)
    monkeypatch.setattr(bootstrap.ReflectorFxOracle, "usd_per_unit", lambda *_: None)

    async def workflow():
        nonlocal app, pause_second
        async with app.router.lifespan_context(app), _client(app) as client:
            invoice_ids = [
                (await _upload(client, account=account)).json()["id"]
                for account in ("00123456", "00123457", "00123458")
            ]
            created = (await _create_batch(client, invoice_ids)).json()
            batch_id = created["id"]
            payout_ids = [f"{batch_id}-{position}-1" for position in range(1, 4)]
            assert created["rows"] == [
                {"invoiceId": invoice, "payoutId": None, "state": None, "outcome": None}
                for invoice in invoice_ids
            ]
            await _approve_batch(client, batch_id, ALICE)
            assert (await _request_payout(client, batch_id)).status_code == 409
            await _approve_batch(client, batch_id, BOB)
            first, repeated = await asyncio.gather(
                _request_payout(client, batch_id), _request_payout(client, batch_id)
            )
            assert first.json() == repeated.json() == {"id": payout_ids[0]}
            async with asyncio.timeout(5):
                while len(gateway.withdrawal_keys) < 2:
                    await asyncio.sleep(0.005)
            pending = (await client.get(f"/api/batches/{batch_id}")).json()
            assert pending["status"] == "paying"
            assert [row["payoutId"] for row in pending["rows"]] == payout_ids
            assert pending["rows"][2]["state"] == "approved"
            no_op_key = {"X-Idempotency-Key": "while-running"}
            assert (await _request_payout(client, batch_id, no_op_key)).json() == first.json()

        pause_second = False
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            await asyncio.wait_for(client.get(f"/api/payouts/{payout_ids[2]}/events"), 5)
            failed_events = _events(await client.get(f"/api/payouts/{payout_ids[1]}/events"))
            assert [event["step"] for event in failed_events][-2:] == [
                "failed",
                "remainder_returned",
            ]
            assert failed_events[-2]["message"].startswith("Gaian rejected the order")
            assert failed_events[-1]["txHash"] == "remainder-hash"
            invoices = {row["id"]: row for row in (await client.get("/api/invoices")).json()}
            assert [invoices[i]["status"] for i in invoice_ids] == ["paid", "failed", "paid"]
            assert [invoices[i]["payoutId"] for i in invoice_ids] == payout_ids
            summary = (await client.get(f"/api/payouts/{payout_ids[1]}")).json()
            assert summary["invoiceId"] == invoice_ids[1]
            assert summary["outcome"] == "failed"
            passports = (await client.get("/api/passports")).json()
            assert [row["payoutId"] for row in passports] == [payout_ids[2], payout_ids[0]]
            partial = (await client.get(f"/api/batches/{batch_id}")).json()
            assert partial["status"] == "partially_paid"
            assert [row["outcome"] for row in partial["rows"]] == [
                "completed",
                "failed",
                "completed",
            ]
            assert gateway.withdrawal_keys == [
                str(uuid5(NAMESPACE_URL, f"urn:countersign:batch-row:test-key:{position}"))
                for position in range(1, 4)
            ]
            assert (await _request_payout(client, batch_id)).json() == first.json()
            assert (await _request_payout(client, batch_id, no_op_key)).json() == first.json()
            for position in (0, 2):
                passport = await client.get(f"/api/passports/{payout_ids[position]}")
                assert passport.status_code == 200, passport.text
                invoice = (await client.get(f"/api/invoices/{invoice_ids[position]}")).json()
                assert passport.json()["invoiceHash"] == invoice["invoiceHash"]
            assert (await client.get(f"/api/passports/{payout_ids[1]}")).status_code == 404

            retry_key = {"X-Idempotency-Key": "retry-second"}
            retry = await _request_payout(client, batch_id, retry_key)
            retried_id = f"{batch_id}-2-2"
            assert retry.json() == {"id": retried_id}
            await asyncio.wait_for(client.get(f"/api/payouts/{retried_id}/events"), 5)
            final = (await client.get(f"/api/batches/{batch_id}")).json()
            assert final["status"] == "paid"
            assert final["payoutId"] == payout_ids[0]
            assert [row["payoutId"] for row in final["rows"]] == [
                payout_ids[0],
                retried_id,
                payout_ids[2],
            ]
            assert (await _request_payout(client, batch_id, retry_key)).json() == retry.json()
            assert len(gateway.withdrawal_keys) == 4
            assert len(app.state.api_services.payouts.list()) == 4

            new_invoice = (await _upload(client, account="00123459")).json()["id"]
            overlapping = (await _create_batch(client, [new_invoice, invoice_ids[0]])).json()
            overlapping_id = overlapping["id"]
            await _approve_batch(client, overlapping_id, ALICE)
            await _approve_batch(client, overlapping_id, BOB)
            conflict = await _request_payout(
                client, overlapping_id, {"X-Idempotency-Key": "overlap"}
            )
            assert conflict.status_code == 409
            assert "payment intent" in conflict.json()["detail"]
            assert app.state.api_services.payouts.list_for_batch(overlapping_id) == []

    asyncio.run(workflow())


def test_possible_duplicate_links_to_original_and_requires_distinct_approvals(scenario):
    settings, _ = scenario

    async def workflow():
        app = create_app(settings)
        changed_purpose = generate_vietqr(
            bank_bin="970407",
            account_number="00123456",
            amount=Decimal("125000.00"),
            purpose="Second reference",
        )
        async with app.router.lifespan_context(app), _client(app) as client:
            original = (await _upload(client)).json()
            assert original["vop"]["outcome"] == "NEW_PAYEE"
            response = await _upload(client, png=_png(_qr_pixels(changed_purpose)))
            assert response.status_code == 201, response.text
            invoice = response.json()
            assert invoice["invoiceHash"] == sha256(changed_purpose.encode()).hexdigest()
            vop = invoice["vop"]
            assert vop["outcome"] == "POSSIBLE_DUPLICATE"
            assert vop["blocked"] is False
            assert vop["requiredApprovals"] == 2
            warning = invoice["duplicateWarning"]
            assert warning["reason"] == "Same bank account and amount as an earlier invoice."
            assert warning["paymentTxHash"] is None
            assert (await client.get(warning["invoiceUrl"])).json() == original
            assert (await client.get(f"/api/invoices/{invoice['id']}")).json() == invoice

            created = await _create_batch(client, [invoice["id"]])
            assert created.status_code == 201, created.text
            batch_id = created.json()["id"]
            assert created.json()["requiredApprovals"] == 2
            assert (await _approve_batch(client, batch_id, ALICE)).json()["status"] == (
                "awaiting_approval"
            )
            repeat = (await _approve_batch(client, batch_id, ALICE)).json()
            assert repeat["status"] == "awaiting_approval"
            assert len(repeat["approvals"]) == 1
            assert (await _request_payout(client, batch_id)).status_code == 409
            approved = (await _approve_batch(client, batch_id, BOB)).json()
            assert approved["status"] == "approved"
            assert {item["approver"] for item in approved["approvals"]} == {"Alice", "Bob"}

    asyncio.run(workflow())


def test_parallel_uploads_of_reencoded_payment_have_only_one_payable_invoice(scenario, monkeypatch):
    settings, gateway = scenario
    at_lookup = Barrier(2, timeout=5)
    parse = gateway.parse_qr

    def synchronized_lookup(qr):
        at_lookup.wait()
        return parse(qr)

    monkeypatch.setattr(gateway, "parse_qr", synchronized_lookup)
    original = _qr()
    tags = parse_qr(original).tags
    payload = (
        "".join(
            f"{tag}{len(value):02d}{value}"
            for tag, value in [("00", tags["00"]), *reversed(list(tags.items())[1:-1])]
        )
        + "6304"
    )
    reencoded = f"{payload}{crc_hqx(payload.encode(), 0xFFFF):04X}"
    assert reencoded != original

    async def workflow():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            responses = await asyncio.gather(
                _upload(client, png=_png(_qr_pixels(original))),
                _upload(client, png=_png(_qr_pixels(reencoded))),
            )
            assert all(response.status_code == 201 for response in responses)
            assert {response.json()["vop"]["outcome"] for response in responses} == {
                "NEW_PAYEE",
                "DUPLICATE_INVOICE",
            }

    asyncio.run(workflow())


def test_upload_errors_and_invalid_write_parameters(scenario):
    settings, _ = scenario

    async def workflow():
        app = create_app(settings)
        left = _qr_pixels(_qr())
        right = _qr_pixels(_qr("00123457"))
        separator = np.full((left.shape[0], 80), 255, dtype=np.uint8)
        foreign_currency_qr = generate_vietqr(
            bank_bin="970407",
            account_number="00123456",
            amount=Decimal(125),
            currency_numeric="608",
        )
        qr_without_amount = generate_vietqr(bank_bin="970407", account_number="00123456")
        async with app.router.lifespan_context(app), _client(app) as client:
            for pixels, detail in (
                (np.full_like(left, 255), "No QR code could be read from the invoice"),
                (
                    np.column_stack([left, separator, right]),
                    "The invoice contains different QR codes. Use one payment QR.",
                ),
                (
                    _qr_pixels("not a payment QR"),
                    (
                        "This QR code is not a VietQR payment code "
                        "(Invalid TLV header at offset 0 in root)."
                    ),
                ),
                (_qr_pixels(foreign_currency_qr), "A Vietnamese VietQR in VND is required"),
                (
                    _qr_pixels(qr_without_amount),
                    "The VietQR must include the payment amount (tag 54)",
                ),
            ):
                response = await _upload(client, png=_png(pixels))
                assert response.status_code == 400
                assert response.json()["detail"] == detail

            for body in ({}, {"invoiceIds": []}, {"invoiceIds": ["a", "a"]}, {"invoiceIds": [1]}):
                response = await client.post("/api/batches", json=body, headers=ALICE)
                assert response.status_code == 422
            response = await client.post("/api/batches/one/payout", headers=ALICE)
            assert response.status_code == 422

    asyncio.run(workflow())


def test_services_without_provider_credentials(tmp_path):
    async def workflow():
        app = create_app(
            Settings(
                db_path=tmp_path / "empty.sqlite3", operator_tokens=SecretStr("Alice:demo-alice")
            )
        )
        async with app.router.lifespan_context(app), _client(app) as client:
            assert (await client.get("/healthz")).status_code == 200
            assert (await client.get("/api/invoices")).json() == []
            assert (await client.get("/api/invoices/missing")).status_code == 404
            assert (await _upload(client)).status_code == 503
            assert (await _create_batch(client, ["invoice"])).status_code == 503
            assert (await _request_payout(client, "batch")).status_code == 503

    asyncio.run(workflow())


def test_sse_stream_replays_in_order_and_delivers_live_events_after_keep_alive():
    async def workflow():
        journal = PayoutEventJournal(keep_alive=0.01)
        payout = Payout(
            "payout", "key", "qr", Decimal(1), "VND", Decimal(1), BankDetails("970407", "00123456")
        )
        initial = current_event(payout, datetime.now(UTC))
        funded = replace(
            initial, step=PayoutState.VAULT_FUNDED, at=initial.at + timedelta(seconds=1)
        )
        confirmed = replace(
            funded, step=PayoutState.SUBMITTED, stellar_status=StellarStatus.CONFIRMED
        )
        complete = replace(
            confirmed, step=PayoutState.REMAINDER_RETURNED, gaian_status=GaianStatus.COMPLETED
        )

        journal.publish(payout.id, funded)
        stream = journal.stream(payout.id, initial)
        assert json.loads((await asyncio.wait_for(anext(stream), 1))[6:])["step"] == "vault_funded"
        assert await asyncio.wait_for(anext(stream), 1) == ": keep-alive\n\n"
        await asyncio.to_thread(journal.publish, payout.id, confirmed)
        assert (
            json.loads((await asyncio.wait_for(anext(stream), 1))[6:])["stellarStatus"]
            == "confirmed"
        )
        await asyncio.to_thread(journal.publish, payout.id, complete)
        assert json.loads((await asyncio.wait_for(anext(stream), 1))[6:])["step"] == (
            "remainder_returned"
        )
        assert await asyncio.wait_for(anext(stream), 1) == "event: end\ndata: {}\n\n"
        with pytest.raises(StopAsyncIteration):
            await asyncio.wait_for(anext(stream), 1)

        frames = [frame async for frame in journal.stream(payout.id, initial)]
        assert frames.pop() == "event: end\ndata: {}\n\n"
        replay = [json.loads(frame[6:]) for frame in frames]
        assert [event["step"] for event in replay] == [
            "vault_funded",
            "submitted",
            "remainder_returned",
        ]

    asyncio.run(workflow())


def test_startup_resumes_a_payout_saved_before_the_worker_was_scheduled(scenario):
    settings, gateway = scenario

    async def workflow():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            invoice = (await _upload(client)).json()
            batch = (await _create_batch(client, [invoice["id"]])).json()
            batch_id = batch["id"]
            await _approve_batch(client, batch_id, ALICE)
            await _approve_batch(client, batch_id, BOB)
            app.state.api_services = replace(app.state.api_services, schedule_payout=lambda _: None)
            payout_id = (await _request_payout(client, batch_id)).json()["id"]
            assert app.state.api_services.payouts.get(payout_id).state == PayoutState.APPROVED
            assert not gateway.withdrawal_keys
            app.state.api_services.payouts.save(
                Payout(
                    "cli-payout",
                    "cli-key",
                    generate_vietqr(
                        bank_bin="970407",
                        account_number="00123456",
                        amount=Decimal(125000),
                        purpose="UNRELATED CLI INVOICE",
                    ),
                    Decimal(125000),
                    "VND",
                    Decimal("1.2592593"),
                    BankDetails("970407", "00123456"),
                )
            )

        restarted = create_app(settings)
        async with restarted.router.lifespan_context(restarted), _client(restarted) as client:
            response = await asyncio.wait_for(client.get(f"/api/payouts/{payout_id}/events"), 5)
            assert _events(response)[-1]["step"] == "remainder_returned"
            assert gateway.withdrawal_keys == ["test-key"]
            assert (await _request_payout(client, batch_id)).json()["id"] == payout_id
            assert (
                restarted.state.api_services.payouts.get("cli-payout").state == PayoutState.APPROVED
            )

    asyncio.run(workflow())


def test_http_keys_keep_stable_fystack_withdrawal_ids():
    client = Mock()
    client.request_withdrawal.return_value = {"id": "withdrawal", "recipient_address": "vault"}
    custody = bootstrap._HttpFystackCustodyGateway(
        client, wallet_id="wallet", vault_address="vault"
    )
    for key in ("test-key", "test-key", "different-key"):
        assert custody.request_withdrawal(Decimal(1), "vault", key) == WithdrawalRef("withdrawal")

    first, repeated, different = [
        UUID(call.kwargs["idempotency_key"]) for call in client.request_withdrawal.call_args_list
    ]
    assert first == repeated
    assert first != different


def test_factory_mounts_the_web_build_at_app(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<html>Countersign</html>")
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "main.js").write_text("export {};")
    monkeypatch.setattr(bootstrap, "WEB_DIST", tmp_path)

    async def workflow():
        async with _client(create_app()) as client:
            response = await client.get("/app/")
            assert response.status_code == 200 and "Countersign" in response.text
            asset = await client.get("/app/assets/main.js")
            assert asset.status_code == 200 and asset.text == "export {};"
            deep_link = await client.get("/app/inbox", headers={"Accept": "text/html"})
            assert deep_link.status_code == 200 and deep_link.text == response.text
            assert (await client.get("/app/assets/missing.js")).status_code == 404

    asyncio.run(workflow())


@pytest.mark.parametrize(
    ("decision", "limit"), [("cancel", "250"), ("approve", "250"), ("approve", "1.30")]
)
def test_operator_resolves_price_increase(scenario, decision, limit, monkeypatch):
    settings, gateway = scenario
    settings = settings.model_copy(update={"max_batch_usdc": Decimal(limit)})
    normal_quote = gateway.quote
    gateway.quote = Mock(side_effect=normal_quote)
    monkeypatch.setattr(bootstrap.ReflectorFxOracle, "usd_per_unit", lambda *_: None)

    async def run():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            services = app.state.api_services
            invoice = (await _upload(client)).json()
            batch = (await _create_batch(client, [invoice["id"]])).json()
            assert batch["requiredApprovals"] == 2
            payout_id = batch["id"]
            in_batch = (await client.get(f"/api/invoices/{invoice['id']}")).json()
            assert (in_batch["status"], in_batch["batchId"], in_batch["payoutId"]) == (
                "in_batch",
                payout_id,
                None,
            )
            decision_url = f"/api/payouts/{payout_id}/decision"
            request = {"action": decision, "round": 1, "quoteId": "quote"}
            assert (
                await client.post("/api/payouts/missing/decision", headers=ALICE, json=request)
            ).status_code == 404
            event_url = f"/api/payouts/{payout_id}/events"
            await _approve_batch(client, payout_id, ALICE)
            await _approve_batch(client, payout_id, BOB)

            gateway.quote.side_effect = lambda *args: replace(
                normal_quote(*args), usdc_amount=Decimal("1.3100001")
            )
            place_order = gateway.place_order
            gateway.place_order = Mock(wraps=place_order)
            assert (await _request_payout(client, payout_id)).status_code == 200
            held_events = [
                event
                for event in _events(await client.get(event_url))
                if event["step"] != "approved"
            ]
            assert [event["step"] for event in held_events] == [
                "withdrawal_requested",
                "vault_funded",
                "quoted",
                "needs_reapproval",
            ]
            gateway.place_order.assert_not_called()
            assert services.payouts.get(payout_id).active_vault == RAIL.vault_address
            held_batch = (await client.get(f"/api/batches/{payout_id}")).json()
            assert held_batch["status"] == "needs_decision"
            summary_url = f"/api/payouts/{payout_id}"
            assert (await client.get("/api/payouts/missing")).status_code == 404
            quote = services.payouts.get(payout_id).quote
            assert (await client.get(summary_url)).json() == {
                "id": payout_id,
                "invoiceId": invoice["id"],
                "invoiceNumber": invoice["invoiceNumber"],
                "supplierName": invoice["supplierName"],
                "fiatAmount": invoice["amount"],
                "fiatCurrency": invoice["currency"],
                "approvedCeilingUsdc": "1.2592593",
                "state": "needs_reapproval",
                "outcome": None,
                "paidAt": None,
                "holderName": "Orchid Supply",
                "decision": {
                    "round": 1,
                    "quoteId": "quote",
                    "reason": "Quote exceeds the approved USDC ceiling",
                    "quoteUsdc": "1.3100001",
                    "ceilingAfterApprovalUsdc": "1.3362002",
                    "quoteExpiresAt": quote.expires_at.isoformat().replace("+00:00", "Z"),
                    "ceilingUsdc": "1.2592593",
                    "fundedUsdc": "1.2592593",
                    "requiredApprovals": 2,
                    "approvals": [],
                    "holderName": None,
                },
            }
            held_invoice = (await client.get(f"/api/invoices/{invoice['id']}")).json()
            assert (held_invoice["status"], held_invoice["payoutId"]) == (
                "needs_decision",
                payout_id,
            )
            assert (await client.get("/api/invoices")).json() == [held_invoice]

            if decision == "cancel":
                gateway.quote.side_effect = normal_quote
                indexed = asyncio.Event()
                normal_find = gateway.find_transaction
                gateway.find_transaction = lambda tx_hash, **kwargs: (
                    LedgerStatus.NOT_FOUND
                    if tx_hash == "cancel-hash" and not indexed.is_set()
                    else normal_find(tx_hash, **kwargs)
                )
                prepare = gateway.prepare_remainder
                balance = gateway.usdc_balance
                gateway.usdc_balance = lambda address: (
                    Decimal(0) if "cancel-hash" in gateway.transactions else balance(address)
                )

                def refund(amount, treasury_address):
                    if amount == Decimal("1.2592593"):
                        assert treasury_address == RAIL.treasury_address
                        return SignedTransaction("cancel-hash", "cancel-hash")
                    return prepare(amount, treasury_address)

                gateway.prepare_remainder = refund
                assert (
                    await client.post(decision_url, headers=ALICE, json=request)
                ).status_code == 200
                for _ in range(100):
                    if "cancel-hash" in gateway.transactions:
                        break
                    await asyncio.sleep(0.005)
                assert "cancel-hash" in gateway.transactions
                assert services.payouts.get(payout_id).active_vault == RAIL.vault_address
                assert (
                    await client.post(decision_url, headers=BOB, json=request)
                ).status_code == 409
                indexed.set()
                events = _events(await client.get(event_url))
                assert events[: len(held_events)] == held_events
                assert [event["step"] for event in events[len(held_events) :]] == [
                    "cancelled",
                    "remainder_returned",
                ]
                cancelled = services.payouts.get(payout_id)
                assert cancelled.outcome == PayoutState.CANCELLED
                assert cancelled.active_vault is None
                gateway.place_order.assert_not_called()

                gateway.usdc_balance = balance
                other_invoice = (await _upload(client, account="00123457")).json()
                other_batch = (await _create_batch(client, [other_invoice["id"]])).json()["id"]
                await _approve_batch(client, other_batch, ALICE)
                await _approve_batch(client, other_batch, BOB)
                assert (
                    await _request_payout(client, other_batch, {"X-Idempotency-Key": "second-key"})
                ).status_code == 200
                assert (
                    _events(await client.get(f"/api/payouts/{other_batch}/events"))[-1]["step"]
                    == "remainder_returned"
                )
                assert services.payouts.get(other_batch).outcome == PayoutState.COMPLETED
            else:
                for _ in range(2):
                    assert (
                        await client.post(decision_url, headers=ALICE, json=request)
                    ).status_code == 200
                held = services.payouts.get(payout_id)
                assert held.state == PayoutState.NEEDS_REAPPROVAL
                assert [vote.operator for vote in held.reapprovals] == ["Alice"]
                vote = held.reapprovals[0]
                assert (await client.get(summary_url)).json()["decision"]["approvals"] == [
                    {"operator": "Alice", "at": vote.at.isoformat().replace("+00:00", "Z")}
                ]
                gateway.place_order.assert_not_called()

                # The next quote stays below the new ceiling but exceeds existing funding.
                gateway.quote.side_effect = lambda *args: replace(
                    normal_quote(*args), usdc_amount=Decimal("1.3200001")
                )
                accepted = await client.post(decision_url, headers=BOB, json=request)
                if limit == "1.30":
                    assert accepted.status_code == 422
                    assert "1.30 USDC" in accepted.json()["detail"]
                    assert services.payouts.get(payout_id) == held
                    gateway.place_order.assert_not_called()
                    return
                assert accepted.status_code == 200
                assert accepted.json()["ceilingUsdc"] == "1.3362002"
                events = _events(await client.get(event_url))
                assert events[: len(held_events)] == held_events
                decision_event, quote_event, hold_event = events[len(held_events) :]
                assert decision_event["step"] == "vault_funded"
                assert decision_event["message"] == "New price approved by 2 operators"
                assert quote_event["step"] == "quoted"
                assert hold_event["step"] == "needs_reapproval"
                assert hold_event["message"] == "Quote exceeds the funded USDC amount"
                next_decision = (await client.get(summary_url)).json()["decision"]
                assert (next_decision["round"], next_decision["quoteId"]) == (2, "quote")
                request["round"] = next_decision["round"]
                assert next_decision["approvals"] == []
                assert next_decision["quoteUsdc"] == "1.3200001"
                assert next_decision["ceilingUsdc"] == "1.3362002"
                assert next_decision["ceilingAfterApprovalUsdc"] == "1.3464002"
                assert next_decision["fundedUsdc"] == "1.2592593"
                gateway.place_order.assert_not_called()

                gateway.usdc_balance = lambda _: Decimal("1.3500000")
                gateway.place_order.side_effect = lambda *args: replace(
                    place_order(*args), settlement_amount=Decimal("1.3200001")
                )

                def refund(amount, destination):
                    assert (amount, destination) == (Decimal("0.0299999"), RAIL.treasury_address)
                    return SignedTransaction("remainder-hash", "remainder-hash")

                gateway.prepare_remainder = refund
                assert (
                    await client.post(decision_url, headers=BOB, json=request)
                ).status_code == 200
                assert services.payouts.get(payout_id).state == PayoutState.NEEDS_REAPPROVAL
                assert (
                    await client.post(decision_url, headers=ALICE, json=request)
                ).status_code == 200
                completed_events = _events(await client.get(event_url))
                assert completed_events[: len(events)] == events
                resumed_events = completed_events[len(events) :]
                assert resumed_events[0]["message"] == "New price approved by 2 operators"
                assert [event["step"] for event in resumed_events] == [
                    "vault_funded",
                    "quoted",
                    "ordered",
                    "xdr_verified",
                    "signed",
                    "submitted",
                    "submitted",
                    "gaian_verified",
                    "gaian_verified",
                    "completed",
                    "remainder_returned",
                ]
                payout = services.payouts.get(payout_id)
                assert payout.outcome == PayoutState.COMPLETED
                assert payout.approved_ceiling == Decimal("1.3464002")
                assert [(vote.round, vote.operator) for vote in payout.reapprovals] == [
                    (1, "Alice"),
                    (1, "Bob"),
                    (2, "Bob"),
                    (2, "Alice"),
                ]
                passport = (await client.get(f"/api/passports/{payout_id}")).json()
                assert [vote["ceilingUsdc"] for vote in passport["approvals"]] == [
                    "1.2592593",
                    "1.2592593",
                    "1.3362002",
                    "1.3362002",
                    "1.3464002",
                    "1.3464002",
                ]
                assert [vote["kind"] for vote in passport["approvals"]] == [
                    "batch",
                    "batch",
                    "reapproval",
                    "reapproval",
                    "reapproval",
                    "reapproval",
                ]
                assert [
                    vote["approver"]
                    for vote in passport["approvals"]
                    if vote["kind"] == "reapproval"
                ] == ["Alice", "Bob", "Bob", "Alice"]
                assert [vote["at"] for vote in passport["approvals"]] == sorted(
                    vote["at"] for vote in passport["approvals"]
                )
                assert gateway.withdrawal_keys == [KEY["X-Idempotency-Key"]]

        restarted = create_app(settings)
        async with restarted.router.lifespan_context(restarted), _client(restarted) as client:
            if decision == "cancel":
                listing = await client.get("/api/batches")
                assert listing.status_code == 200
                assert {item["id"]: item["status"] for item in listing.json()} == {
                    payout_id: "cancelled",
                    other_batch: "paid",
                }
                detail = await client.get(f"/api/batches/{payout_id}")
                assert detail.status_code == 200
                assert detail.json()["status"] == "cancelled"
                cancelled_invoice = (await client.get(f"/api/invoices/{invoice['id']}")).json()
                assert cancelled_invoice["status"] == "cancelled"
            else:
                assert _events(await client.get(event_url)) == completed_events

    asyncio.run(asyncio.wait_for(run(), timeout=5))


def test_retry_names_the_invoice_blocked_by_a_changed_holder(scenario, monkeypatch):
    settings, gateway = scenario
    normal_quote = gateway.quote

    def prepare_remainder(amount, treasury_address):
        assert (amount, treasury_address) == (Decimal("1.2592593"), RAIL.treasury_address)
        return SignedTransaction("remainder-hash", "remainder-hash")

    monkeypatch.setattr(gateway, "prepare_remainder", prepare_remainder)

    async def run():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            services = app.state.api_services
            invoice = (await _upload(client)).json()
            payout_id = (await _create_batch(client, [invoice["id"]])).json()["id"]
            await _approve_batch(client, payout_id, ALICE)
            await _approve_batch(client, payout_id, BOB)

            gateway.quote = lambda *args: replace(normal_quote(*args), recipient_name="TRAN THI B")
            gateway.place_order = Mock(wraps=gateway.place_order)
            assert (await _request_payout(client, payout_id)).status_code == 200
            events = _events(await client.get(f"/api/payouts/{payout_id}/events"))

            blocked = services.payouts.get(payout_id)
            assert blocked.verified_name == "Orchid Supply"
            assert [event["step"] for event in events][-2:] == ["failed", "remainder_returned"]
            assert "TRAN THI B" in events[-2]["message"]
            summary = (await client.get(f"/api/payouts/{payout_id}")).json()
            assert summary["decision"] is None
            uploaded_again = await _upload(client)
            assert uploaded_again.status_code == 201, uploaded_again.text
            repeated_vop = uploaded_again.json()["vop"]
            assert (repeated_vop["outcome"], repeated_vop["blocked"]) == ("DUPLICATE_INVOICE", True)
            retry = await _request_payout(client, payout_id, {"X-Idempotency-Key": "retry-holder"})
            assert retry.status_code == 409, retry.text
            assert retry.json()["detail"] == (
                "INV-001: the bank names a different account holder than at the check. "
                "Confirm the account with the supplier through a channel you already trust."
            )
            assert services.payouts.get(payout_id) == blocked
            gateway.place_order.assert_not_called()

    asyncio.run(run())


@pytest.mark.parametrize("action", ["approve", "cancel"])
@pytest.mark.parametrize("stale_field", ["round", "quoteId", "concurrent"])
def test_decision_is_bound_to_the_quote_shown(scenario, monkeypatch, action, stale_field):
    settings, gateway = scenario
    app = create_app(settings)

    async def run():
        async with app.router.lifespan_context(app), _client(app) as client:
            services = app.state.api_services
            invoice = (await _upload(client)).json()
            payout_id = (await _create_batch(client, [invoice["id"]])).json()["id"]
            await _approve_batch(client, payout_id, ALICE)
            await _approve_batch(client, payout_id, BOB)
            approved = services.start_payout(payout_id, "stale-test")
            quote = gateway.quote(approved.qr, approved.fiat_amount, approved.fiat_currency)
            current = services.payouts.save(
                replace(
                    approved,
                    state=PayoutState.NEEDS_REAPPROVAL,
                    quote=replace(quote, id="current-quote", usdc_amount=Decimal("1.31")),
                    reapproval_round=2,
                    failure_reason="Quote exceeds the approved USDC ceiling",
                )
            )
            request = {"action": action, "round": 2, "quoteId": "current-quote"}
            if stale_field == "concurrent":
                save = services.payouts.save

                def reprice_before_save(decision):
                    nonlocal current
                    if decision.reapproval_round == 2:
                        current = save(
                            replace(
                                current, reapproval_round=3, quote=replace(quote, id="third-quote")
                            )
                        )
                        raise PayoutConflict(payout_id)
                    pytest.fail("The stale decision was applied to the new round")

                monkeypatch.setattr(services.payouts, "save", reprice_before_save)
            else:
                request[stale_field] = {"round": 1, "quoteId": "previous-quote"}[stale_field]

            url = f"/api/payouts/{payout_id}"
            response = await client.post(url + "/decision", headers=ALICE, json=request)
            assert response.status_code == 409, response.text
            assert response.json()["detail"] == (
                "The price changed while this page was open. Review the new quote."
            )
            assert services.payouts.get(payout_id) == current
            review = (await client.get(url)).json()["decision"]
            assert (review["round"], review["quoteId"], review["approvals"]) == (
                current.reapproval_round,
                current.quote.id,
                [],
            )
            for endpoint in ("decision", "cancel", "reapprove"):
                # Every write path requires both keys.
                missing_keys = await client.post(
                    url + "/" + endpoint,
                    headers=ALICE,
                    json={"action": action} if endpoint == "decision" else {},
                )
                assert missing_keys.status_code == 422

    asyncio.run(run())


def test_retry_rejects_batch_after_gaian_fails_with_confirmed_payment(scenario, monkeypatch):
    settings, gateway = scenario
    app = create_app(settings)
    monkeypatch.setattr(
        gateway, "order_status", lambda _: OrderStatus(GaianStatus.FAILED, "payment-hash")
    )

    async def run():
        async with app.router.lifespan_context(app), _client(app) as client:
            invoices = [
                (await _upload(client, account=account, number=f"INV-{position:03}")).json()
                for position, account in enumerate(("00123456", "00123457"), start=1)
            ]
            batch_id = (await _create_batch(client, [row["id"] for row in invoices])).json()["id"]
            await _approve_batch(client, batch_id, ALICE)
            await _approve_batch(client, batch_id, BOB)
            first = (await _request_payout(client, batch_id)).json()["id"]
            await asyncio.wait_for(client.get(f"/api/payouts/{batch_id}-2-1/events"), 5)
            repo = app.state.api_services.payouts
            previous = repo.get(first)
            assert previous.state == PayoutState.REMAINDER_RETURNED
            assert previous.outcome == PayoutState.FAILED
            assert previous.stellar_status == StellarStatus.CONFIRMED
            assert all(
                row.refunded_failure and not row.can_retry()
                for row in repo.list_for_batch(batch_id)
            )
            retry = await _request_payout(client, batch_id, {"X-Idempotency-Key": "retry-failed"})
            assert retry.status_code == 409, retry.text
            assert retry.json()["detail"] == (
                "INV-001 was sent to Gaian on Stellar and then failed at Gaian. "
                "Reconcile it with Gaian before paying again. "
                "INV-002 was sent to Gaian on Stellar and then failed at Gaian. "
                "Reconcile it with Gaian before paying again."
            )
            assert len(repo.list_for_batch(batch_id)) == 2
            assert len(gateway.withdrawal_keys) == 2
            assert repo.find_active_by_qr(previous.qr) == previous
            with pytest.raises(PaymentIdentityConflict):
                repo.save(
                    replace(previous, id="another-attempt", idempotency_key="new-key", revision=0)
                )

    asyncio.run(run())


@pytest.mark.parametrize("tampered", [False, True])
def test_sse_keeps_xdr_guard_proof_across_reloads_and_restart(scenario, monkeypatch, tampered):
    settings, gateway = scenario
    place_order = gateway.place_order
    vault, deposit, issuer = (Keypair.random().public_key for _ in range(3))
    signed = Mock(wraps=gateway.sign_if_valid)
    monkeypatch.setattr(gateway, "sign_if_valid", signed)
    monkeypatch.setattr(bootstrap.ReflectorFxOracle, "usd_per_unit", lambda *_: None)

    def order(*args):
        value = place_order(*args)
        xdr = (
            TransactionBuilder(Account(vault, 1), RAIL.network_passphrase, 100)
            .add_time_bounds(0, int(value.expires_at.timestamp()))
            .add_text_memo("changed" if tampered else value.memo)
            .append_payment_op(deposit, Asset("USDC", issuer), str(value.settlement_amount))
            .build()
            .to_xdr()
        )
        return replace(value, encoded_xdr=xdr)

    def check(encoded, expected):
        parsed = parse_xdr(encoded, expected.network_passphrase)
        return check_payment(
            replace(expected, source=vault, destination=deposit, usdc_issuer=issuer), parsed
        )

    def refund(value, destination):
        assert (value, destination) == (Decimal("1.2592593"), RAIL.treasury_address)
        return SignedTransaction("guard-refund", "guard-refund")

    monkeypatch.setattr(gateway, "place_order", order)
    monkeypatch.setattr(gateway, "check_xdr", check)
    if tampered:
        monkeypatch.setattr(gateway, "prepare_remainder", refund)

    async def run():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            invoice = (await _upload(client)).json()
            batch_id = (await _create_batch(client, [invoice["id"]])).json()["id"]
            await _approve_batch(client, batch_id, ALICE)
            await _approve_batch(client, batch_id, BOB)
            await _request_payout(client, batch_id)
            url = f"/api/payouts/{batch_id}/events"
            first = [
                event
                for event in _events(await asyncio.wait_for(client.get(url), 5))
                if event["step"] != "approved"
            ]
            guard = next(
                event
                for event in first
                if event["step"] == ("failed" if tampered else "xdr_verified")
            )
            checks = guard["xdrChecks"]
            assert len(checks) == 10
            assert [check["name"] for check in checks if not check["ok"]] == (
                ["memo"] if tampered else []
            )
            assert ("payment-hash" in gateway.transactions) is not tampered
            assert signed.call_count == (0 if tampered else 1)
            assert _events(await client.get(url)) == first

        restarted = create_app(settings)
        async with restarted.router.lifespan_context(restarted), _client(restarted) as client:
            assert _events(await client.get(url)) == first

    asyncio.run(run())


@pytest.mark.parametrize("same_step", [False, True])
def test_sse_catches_up_to_a_saved_checkpoint_without_an_event(scenario, same_step):
    settings, _ = scenario
    app = create_app(settings)

    async def run():
        async with app.router.lifespan_context(app), _client(app) as client:
            services = app.state.api_services
            invoice = (await _upload(client)).json()
            payout_id = (await _create_batch(client, [invoice["id"]])).json()["id"]
            await _approve_batch(client, payout_id, ALICE)
            await _approve_batch(client, payout_id, BOB)
            payout = services.start_payout(payout_id, "catch-up-test")
            if same_step:
                payout = replace(payout, state=PayoutState.REMAINDER_RETURNED)
            services.events.publish(payout_id, current_event(payout, services.clock.now()))
            saved = services.payouts.save(
                replace(
                    payout,
                    state=PayoutState.REMAINDER_RETURNED,
                    outcome=PayoutState.COMPLETED,
                    stellar_status=StellarStatus.CONFIRMED,
                    gaian_status=GaianStatus.COMPLETED,
                )
            )
            response = await asyncio.wait_for(client.get(f"/api/payouts/{payout_id}/events"), 1)
            previous, snapshot = _events(response)
            assert previous["gaianStatus"] == "none"
            assert (snapshot["step"], snapshot["stellarStatus"], snapshot["gaianStatus"]) == (
                saved.state,
                saved.stellar_status,
                saved.gaian_status,
            )

    asyncio.run(run())


@pytest.mark.parametrize("provider_rate", [None, Decimal("26555.0123")])
def test_live_passport_distinguishes_provider_and_effective_rate(
    scenario, monkeypatch, provider_rate
):
    settings, gateway = scenario
    original = gateway.quote
    if provider_rate is not None:
        monkeypatch.setattr(
            gateway, "quote", lambda *args: replace(original(*args), rate=provider_rate)
        )
    monkeypatch.setattr(bootstrap.ReflectorFxOracle, "usd_per_unit", lambda *_: None)

    async def run():
        app = create_app(settings)
        async with app.router.lifespan_context(app), _client(app) as client:
            invoice = (await _upload(client)).json()
            payout_id = (await _create_batch(client, [invoice["id"]])).json()["id"]
            await _approve_batch(client, payout_id, ALICE)
            await _approve_batch(client, payout_id, BOB)
            await _request_payout(client, payout_id)
            await asyncio.wait_for(client.get(f"/api/payouts/{payout_id}/events"), 5)
            passport = (await client.get(f"/api/passports/{payout_id}")).json()
            assert passport["fx"]["gaianRate"] == (str(provider_rate) if provider_rate else None)
            effective = Decimal(passport["fiatAmount"]) / Decimal(passport["usdcAmount"])
            assert Decimal(passport["fx"]["effectiveRate"]) == effective.quantize(Decimal("0.0001"))
            assert passport["holderName"] == "Orchid Supply"
            summary = (await client.get(f"/api/payouts/{payout_id}")).json()
            assert summary["holderName"] == passport["holderName"]
            assert summary["paidAt"] == passport["paidAt"]

    asyncio.run(run())
