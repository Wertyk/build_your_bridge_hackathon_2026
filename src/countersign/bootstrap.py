"""Compose the application's infrastructure and entry point dependencies."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import ExitStack, asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

import httpx
from fastapi import FastAPI
from pydantic import SecretStr, ValidationError
from starlette.concurrency import run_in_threadpool
from stellar_sdk import Network
from stellar_sdk.exceptions import SdkError

from countersign.adapters.fystack import FystackClient, FystackError
from countersign.adapters.fystack.gateway import FystackCustodyGateway
from countersign.adapters.gaian import GaianClient, GaianError
from countersign.adapters.gaian.gateway import GaianOffRampGateway
from countersign.adapters.http.api_contract import create_contract_app
from countersign.adapters.http.auth import OperatorTokens, WriteRateLimiter
from countersign.adapters.http.dto import ApiMeta, InjectedText
from countersign.adapters.http.health import router as health_router
from countersign.adapters.http.log_redaction import install_log_redaction
from countersign.adapters.http.routes import ApiServices
from countersign.adapters.http.sse import current_event
from countersign.adapters.http.static import LANDING_DIR, WEB_DIST, mount_landing, mount_web_app
from countersign.adapters.http.webhooks import WebhookServices
from countersign.adapters.http.webhooks import router as webhook_router
from countersign.adapters.llm.factory import build_invoice_field_extractor
from countersign.adapters.qr import PdfImageQrDecoder, PdfInvoiceTextReader
from countersign.adapters.reflector import ReflectorFxOracle, ReflectorRpcError
from countersign.adapters.registry.json_registry import JsonSupplierRegistry
from countersign.adapters.replay.errors import require_equal
from countersign.adapters.replay.fx import ReplayFxOracle
from countersign.adapters.replay.gateways import (
    ReplayClock,
    ReplayCustodyGateway,
    ReplayLedgerGateway,
    ReplayOffRampGateway,
)
from countersign.adapters.replay.journal import ReplayEventJournal
from countersign.adapters.replay.recording import ReplayRecording
from countersign.adapters.replay.snapshot import ReplaySnapshot, SnapshotEventJournal
from countersign.adapters.sqlite.batch_repository import SQLiteBatchRepository
from countersign.adapters.sqlite.invoice_repository import SQLiteInvoiceRepository
from countersign.adapters.sqlite.payout_event_store import SqlitePayoutEventStore
from countersign.adapters.sqlite.payout_repository import (
    PayoutMigrationError,
    SQLitePayoutRepository,
)
from countersign.adapters.sqlite.provider_event_store import SQLiteProviderEventStore
from countersign.adapters.stellar import StellarClient
from countersign.adapters.stellar.gateway import StellarLedgerGateway
from countersign.application.apply_provider_event import ApplyProviderEvent
from countersign.application.approve_batch import ApproveBatch
from countersign.application.build_passport import BuildPaymentPassport
from countersign.application.create_batch import CreateBatch
from countersign.application.execute_batch import ExecuteBatch
from countersign.application.execute_payout import ExecutePayout
from countersign.application.ingest_invoice import IngestInvoice
from countersign.application.ports import (
    BatchRepository,
    Clock,
    CustodyGateway,
    EventPublisher,
    FxOracle,
    LedgerGateway,
    OffRampGateway,
    PaymentIdentityConflict,
    PayoutConflict,
    PayoutRepository,
    VaultBusy,
)
from countersign.application.read_payouts import ReadPayouts
from countersign.application.start_payout import StartPayout
from countersign.application.verify_payee import VerifyPayee
from countersign.domain.batch import Batch
from countersign.domain.passport import OracleRate
from countersign.domain.payout import (
    RETRYABLE_OUTCOMES,
    Payout,
    PayoutRail,
    PayoutState,
    WithdrawalRef,
    stops_polling,
)
from countersign.domain.qr import ParsedQr
from countersign.domain.vop import VopResult
from countersign.entrypoints.settings import Settings

_HORIZON_TESTNET = "https://horizon-testnet.stellar.org"
_REFLECTOR_FX_CONTRACT = "CBKGPWGKSKZF52CFHMTRR23TBWTPMRDIYZ4O2P5VS65BMHYH4DXMCJZC"
_LOG = logging.getLogger(__name__)
_REPLAY_RECORDING = Path("demo/replay/testnet-run-2026-12-10.json")
_RAIL_SETTINGS = ("USDC_ISSUER", "VAULT_PUBLIC", "VAULT_SECRET", "TREASURY_ADDRESS")
_CUSTODY_SETTINGS = ("FYSTACK_API_KEY", "FYSTACK_API_SECRET", "FYSTACK_WALLET_ID")


class CliConfigurationError(ValueError):
    """A configuration error whose message is safe for the terminal."""

    exit_code = 1


class CliReplayModeError(CliConfigurationError):
    exit_code = 2


class CliRefundPending(RuntimeError):
    def __init__(self, payout: Payout) -> None:
        super().__init__(payout.id)
        self.payout = payout


@dataclass(frozen=True)
class CliServices:
    verify_payee: Callable[[str, str], tuple[ParsedQr, VopResult]]
    run_payout: Callable[[Payout, EventPublisher], Payout]
    find_payout: Callable[[str], Payout | None] | None = None


class _SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


def _require_settings(settings: Settings, *names: str) -> dict[str, str]:
    configured = {}
    for name in names:
        value = getattr(settings, name.lower())
        if isinstance(value, SecretStr):
            value = value.get_secret_value()
        if value and value.strip():
            configured[name] = value
    missing = ", ".join(name for name in names if name not in configured)
    if missing:
        raise CliConfigurationError(f"Missing CLI settings: {missing}.")
    return configured


def _configure_logging(settings: Settings) -> None:
    secrets = [
        value.get_secret_value()
        for value in vars(settings).values()
        if isinstance(value, SecretStr)
    ]
    if settings.operator_tokens is not None:
        secrets.extend(
            entry.partition(":")[2].strip()
            for entry in settings.operator_tokens.get_secret_value().split(",")
        )
    install_log_redaction(secrets)


def build_cli_services(settings: Settings | None = None) -> CliServices:
    if settings is None:
        try:
            settings = Settings()
        except ValidationError as error:
            fields = ", ".join(str(issue["loc"][0]).upper() for issue in error.errors())
            raise CliConfigurationError(f"Invalid CLI settings: {fields}.") from None

    _configure_logging(settings)
    if settings.countersign_mode == "replay":
        raise CliReplayModeError(
            "Replay mode is read-only. Set COUNTERSIGN_MODE=live to verify or pay."
        )

    gaian = _require_settings(settings, "GAIAN_API_KEY", "GAIAN_SECRET")
    try:
        registry = JsonSupplierRegistry(settings.registry_path)
    except ValueError as error:
        raise CliConfigurationError(str(error)) from None

    def verify(qr: str, supplier: str) -> tuple[ParsedQr, VopResult]:
        seen = (
            SQLiteInvoiceRepository(settings.db_path).seen_keys()
            if settings.db_path.is_file()
            else ()
        )
        with GaianClient(gaian["GAIAN_API_KEY"], gaian["GAIAN_SECRET"]) as client:
            lookup = GaianOffRampGateway(client, user_id=settings.gaian_user_id)
            return VerifyPayee(lookup, registry)(qr, supplier, seen_invoices=seen)

    def run_payout(payout: Payout, events: EventPublisher) -> Payout:
        return _run_configured_payout(settings, gaian, payout, events)

    def find_payout(qr: str) -> Payout | None:
        if not settings.db_path.is_file():
            return None
        try:
            return SQLitePayoutRepository(settings.db_path).find_for_cli_by_qr(qr)
        except PayoutMigrationError as error:
            raise CliConfigurationError(str(error)) from None

    return CliServices(verify, run_payout, find_payout)


def _run_configured_payout(
    settings: Settings, gaian: dict[str, str], payout: Payout, events: EventPublisher
) -> Payout:
    config = _require_settings(settings, "GAIAN_USER_ID", *_CUSTODY_SETTINGS, *_RAIL_SETTINGS)
    clock = _SystemClock()
    with ExitStack() as clients:
        rail, ledger = _build_stellar_rail(clients, config, clock)
        gaian_client = clients.enter_context(
            GaianClient(gaian["GAIAN_API_KEY"], gaian["GAIAN_SECRET"])
        )
        fystack_client = clients.enter_context(
            FystackClient(config["FYSTACK_API_KEY"], config["FYSTACK_API_SECRET"])
        )
        offramp = GaianOffRampGateway(
            gaian_client, user_id=config["GAIAN_USER_ID"], vault_address=rail.vault_address
        )
        custody = _HttpFystackCustodyGateway(
            fystack_client, wallet_id=config["FYSTACK_WALLET_ID"], vault_address=rail.vault_address
        )
        repository = SQLitePayoutRepository(settings.db_path)
        return build_payout_runner(repository, custody, offramp, ledger, clock, rail)(
            payout, events
        )


def _build_stellar_rail(
    clients: ExitStack, config: dict[str, str], clock: Clock
) -> tuple[PayoutRail, StellarLedgerGateway]:
    try:
        rail = PayoutRail(
            config["VAULT_PUBLIC"],
            config["TREASURY_ADDRESS"],
            Network.TESTNET_NETWORK_PASSPHRASE,
            config["USDC_ISSUER"],
        )
        stellar = clients.enter_context(
            StellarClient(
                base_url=_HORIZON_TESTNET,
                network_passphrase=rail.network_passphrase,
                usdc_issuer=rail.usdc_issuer,
            )
        )
        horizon = clients.enter_context(
            httpx.Client(base_url=_HORIZON_TESTNET, timeout=10.0, trust_env=False)
        )
        return rail, StellarLedgerGateway(stellar, horizon, rail, config["VAULT_SECRET"], clock)
    except (SdkError, ValueError):
        raise CliConfigurationError(
            "Invalid Stellar rail. Check USDC_ISSUER, VAULT_PUBLIC, VAULT_SECRET and TREASURY_ADDRESS."
        ) from None


def build_payout_runner(
    repository: SQLitePayoutRepository,
    custody: CustodyGateway,
    offramp: OffRampGateway,
    ledger: LedgerGateway,
    clock: Clock,
    rail: PayoutRail,
) -> Callable[[Payout, EventPublisher], Payout]:
    def run_payout(payout: Payout, events: EventPublisher) -> Payout:
        if payout.revision:
            saved = repository.get(payout.id)
        else:
            try:
                saved = repository.add_standalone(payout)
            except PaymentIdentityConflict as error:
                saved = repository.get(error.payout_id)

        if saved is None:
            raise PayoutConflict(payout.id)
        same_terms = (
            saved.fiat_amount,
            saved.fiat_currency,
            saved.approved_ceiling,
            saved.recipient,
        ) == (payout.fiat_amount, payout.fiat_currency, payout.approved_ceiling, payout.recipient)
        if (
            not same_terms
            and saved.outcome not in RETRYABLE_OUTCOMES
            and saved.state != PayoutState.NEEDS_REAPPROVAL
        ):
            raise PayoutConflict(payout.id)

        execute = ExecutePayout(repository, custody, offramp, ledger, events, clock, rail)
        try:
            current = (
                execute.run(saved.id) if saved.state != PayoutState.NEEDS_REAPPROVAL else saved
            )
            if (
                current.state == PayoutState.NEEDS_REAPPROVAL
                and current.active_vault
                and current.batch_id is None
            ):
                if current.rail != rail:
                    raise ValueError("Payout rail differs from the saved withdrawal configuration")
                if repository.save_standalone_cancellation(current.cancel("cli", clock.now())):
                    return execute.run(current.id)
                # The payout may have been attached to an HTTP batch or cancelled concurrently.
                current = repository.get(current.id)
                assert current is not None
                if current.outcome in RETRYABLE_OUTCOMES:
                    return execute.run(current.id)
            if not same_terms and current.outcome not in RETRYABLE_OUTCOMES:
                raise PayoutConflict(payout.id)
            return current
        except Exception:
            pending = repository.get(saved.id)
            if pending and pending.active_vault and pending.outcome in RETRYABLE_OUTCOMES:
                raise CliRefundPending(pending) from None
            raise

    return run_payout


class PayoutPoller:
    """One coroutine per payout, kept alive across transient provider failures."""

    def __init__(
        self,
        payouts: PayoutRepository,
        execute: ExecutePayout,
        events: EventPublisher,
        clock: Clock,
        *,
        interval: float = 3,
    ) -> None:
        self._payouts = payouts
        self._execute = ExecuteBatch(payouts, execute)
        self._events = events
        self._clock = clock
        self._interval = interval
        self._stopping = asyncio.Event()
        self._tasks: dict[str, tuple[asyncio.Task[None], asyncio.Event]] = {}

    def schedule(self, payout_id: str) -> None:
        if self._stopping.is_set():
            return
        if scheduled := self._tasks.get(payout_id):
            _, wake = scheduled
            wake.set()
            return
        wake = asyncio.Event()
        self._tasks[payout_id] = (asyncio.create_task(self._poll(payout_id, wake)), wake)

    async def resume(self, batches: BatchRepository) -> None:
        resumed_batches = set()
        for payout in await run_in_threadpool(self._payouts.list):
            batch_id = payout.batch_id
            if batch_id is None:
                if not stops_polling(payout.state) and await run_in_threadpool(
                    batches.get, payout.id
                ):
                    self.schedule(payout.id)
            elif batch_id not in resumed_batches:
                resumed_batches.add(batch_id)
                current = await run_in_threadpool(self._execute.current, batch_id)
                if current is not None and not stops_polling(current.state):
                    self.schedule(current.id)

    async def close(self) -> None:
        self._stopping.set()
        tasks = []
        for task, wake in self._tasks.values():
            wake.set()
            tasks.append(task)
        await asyncio.gather(*tasks)

    async def _poll(self, payout_id: str, wake: asyncio.Event) -> None:
        delay = self._interval
        reported_outage = False
        try:
            while not self._stopping.is_set():
                wake.clear()
                try:
                    payout = await run_in_threadpool(self._execute.run, payout_id)
                    if payout is None or stops_polling(payout.state):
                        if wake.is_set():
                            continue
                        return
                    if payout.id != payout_id:
                        self.schedule(payout.id)
                        return
                    delay = self._interval
                    reported_outage = False
                except VaultBusy:
                    delay = self._interval
                except Exception as error:  # noqa: BLE001 - supervise unexpected provider failures
                    _LOG.warning("Payout polling failed (%s). Retrying.", type(error).__name__)
                    delay = min(delay * 2, 30 * 60)
                    if not reported_outage and (
                        isinstance(error, (httpx.TransportError, ConnectionError, TimeoutError))
                        or isinstance(error, (GaianError, FystackError))
                        and error.code in {"TIMEOUT", "TRANSPORT_ERROR"}
                    ):
                        payout = await run_in_threadpool(self._payouts.get, payout_id)
                        if payout is not None and not stops_polling(payout.state):
                            event = current_event(payout, self._clock.now())
                            await run_in_threadpool(
                                self._events.publish,
                                payout_id,
                                replace(
                                    event,
                                    failure_reason="Provider connection interrupted. Retrying the payout.",
                                ),
                            )
                            reported_outage = True

                try:
                    await asyncio.wait_for(wake.wait(), timeout=delay)
                except TimeoutError:
                    pass
        finally:
            del self._tasks[payout_id]


class _OptionalFxOracle:
    def __init__(self, oracle: FxOracle) -> None:
        self._oracle = oracle

    def usd_per_unit(self, currency: str) -> OracleRate | None:
        try:
            return self._oracle.usd_per_unit(currency)
        except (ReflectorRpcError, SdkError, ValueError):
            return None


def _configure_gaian(settings: Settings, clients: ExitStack) -> GaianOffRampGateway | None:
    try:
        gaian = _require_settings(settings, "GAIAN_API_KEY", "GAIAN_SECRET")
    except CliConfigurationError:
        return None
    client = clients.enter_context(GaianClient(gaian["GAIAN_API_KEY"], gaian["GAIAN_SECRET"]))
    return GaianOffRampGateway(
        client, user_id=settings.gaian_user_id, vault_address=settings.vault_public
    )


class _HttpFystackCustodyGateway(FystackCustodyGateway):
    def request_withdrawal(
        self, amount: Decimal, destination: str, idempotency_key: str
    ) -> WithdrawalRef:
        # Keep the caller's key in SQLite. Fystack requires a UUID on its wire.
        provider_key = str(
            uuid5(NAMESPACE_URL, f"urn:countersign:fystack-withdrawal:{idempotency_key}")
        )
        return super().request_withdrawal(amount, destination, provider_key)


def _configure_poller(
    settings: Settings,
    clients: ExitStack,
    payouts: PayoutRepository,
    offramp: OffRampGateway | None,
    clock: Clock,
    events: EventPublisher,
) -> PayoutPoller | None:
    if offramp is None:
        return None
    try:
        config = _require_settings(settings, "GAIAN_USER_ID", *_CUSTODY_SETTINGS, *_RAIL_SETTINGS)
        rail, ledger = _build_stellar_rail(clients, config, clock)
    except CliConfigurationError as error:
        _LOG.info("Payout execution unavailable. %s", error)
        return None

    client = clients.enter_context(
        FystackClient(config["FYSTACK_API_KEY"], config["FYSTACK_API_SECRET"])
    )
    custody = _HttpFystackCustodyGateway(
        client, wallet_id=config["FYSTACK_WALLET_ID"], vault_address=rail.vault_address
    )
    return PayoutPoller(
        payouts,
        ExecutePayout(payouts, custody, offramp, ledger, events, clock, rail),
        events,
        clock,
    )


def _build_replay_services(
    recording: ReplayRecording, db_path: Path, speedup: float
) -> ApiServices:
    invoices = SQLiteInvoiceRepository(db_path)
    batches = SQLiteBatchRepository(db_path)
    payouts = SQLitePayoutRepository(db_path)
    # SQLite lists the newest insert first. Preserve the curated demo order.
    for demo in reversed(recording.invoices):
        require_equal("demo invoice insert", True, invoices.add(demo.invoice))

    evidence = recording.evidence
    final = evidence.final
    invoice = recording.matching_invoice
    assert final.quote is not None and final.rail is not None
    batch = Batch(
        id="batch-match",
        invoice_ids=(invoice.id,),
        required_approvals=invoice.vop.required_approvals,
        quotes=(final.quote,),
        ceiling_usdc=final.approved_ceiling,
    )
    require_equal("demo batch insert", True, batches.add(batch))
    for name, at in evidence.approvals:
        batch = ApproveBatch(batches, ReplayClock(at))(batch.id, name)
    require_equal("demo batch approvals", tuple(evidence.approvals), batch.approvals)

    clock = ReplayClock(recording.recorded_at)
    events = ReplayEventJournal(evidence, speedup)
    # The CLI payout ID is the QR hash. The HTTP demo has a separate batch ID.
    payouts.save(
        Payout(
            id=final.id,
            idempotency_key=final.idempotency_key,
            qr=invoice.qr,
            fiat_amount=invoice.fiat_amount,
            fiat_currency=invoice.fiat_currency,
            approved_ceiling=batch.ceiling_usdc,
            recipient=invoice.vop.bank_details,
        )
    )
    replayed = ExecutePayout(
        payouts,
        ReplayCustodyGateway(recording, clock),
        ReplayOffRampGateway(recording, clock),
        ReplayLedgerGateway(recording, clock),
        events,
        clock,
        final.rail,
    ).run(final.id)
    require_equal("final replay payout", final, replace(replayed, revision=final.revision))
    events.check_complete()

    recorded_payout_ids = {batch.id: final.id}
    return ApiServices(
        invoices=invoices,
        batches=batches,
        payouts=payouts,
        events=events,
        clock=clock,
        approve_batch=ApproveBatch(batches, clock),
        start_payout=StartPayout(batches, invoices, payouts),
        build_passport=BuildPaymentPassport(ReplayFxOracle(recording.reflector)),
        read_payouts=ReadPayouts(invoices, batches, payouts, recorded_payout_ids),
        supplier_registry=JsonSupplierRegistry(
            Path(__file__).resolve().parents[2] / "demo/registry.json"
        ),
        invoice_annotations={
            demo.invoice.id: [InjectedText.model_validate(row) for row in demo.injected_text]
            for demo in recording.invoices
        },
        batch_payout_ids=recorded_payout_ids,
        gaian_rates={final.id: evidence.gaian_rate},
    )


def _build_snapshot_services(
    snapshot: ReplaySnapshot, source: Path, db_path: Path, speedup: float
) -> ApiServices:
    copyfile(source, db_path)
    invoices = SQLiteInvoiceRepository(db_path)
    batches = SQLiteBatchRepository(db_path)
    payouts = SQLitePayoutRepository(db_path)
    clock = ReplayClock(snapshot.recorded_at)
    return ApiServices(
        invoices=invoices,
        batches=batches,
        payouts=payouts,
        events=SnapshotEventJournal(SqlitePayoutEventStore(db_path), speedup),
        clock=clock,
        approve_batch=ApproveBatch(batches, clock),
        start_payout=StartPayout(batches, invoices, payouts),
        build_passport=BuildPaymentPassport(ReplayFxOracle(snapshot.reflector)),
        read_payouts=ReadPayouts(invoices, batches, payouts),
        supplier_registry=JsonSupplierRegistry(
            Path(__file__).resolve().parents[2] / "demo/registry.json"
        ),
    )


def build_app(
    settings: Settings | None = None,
    *,
    web_dist: Path | None = None,
    landing_dir: Path | None = None,
) -> FastAPI:
    from countersign.adapters.http.routes import PayoutDecisionJournal
    from countersign.application.cancel_payout import CancelPayout
    from countersign.application.reapprove_payout import ReapprovePayout

    settings = settings if settings is not None else Settings()
    _configure_logging(settings)
    recording: ReplayRecording | ReplaySnapshot | None = None
    snapshot_path = settings.replay_snapshot
    if settings.countersign_mode == "replay":
        if snapshot_path is not None:
            recording = ReplaySnapshot.load(snapshot_path)
        else:
            bundled = Path(__file__).resolve().parents[2] / _REPLAY_RECORDING
            recording = ReplayRecording.load(bundled if bundled.is_file() else _REPLAY_RECORDING)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        with ExitStack() as clients:
            if recording is not None:
                directory = clients.enter_context(TemporaryDirectory(prefix="countersign-replay-"))
                db_path = Path(directory) / "replay.sqlite3"
                if isinstance(recording, ReplaySnapshot):
                    assert snapshot_path is not None
                    app.state.api_services = await run_in_threadpool(
                        _build_snapshot_services,
                        recording,
                        snapshot_path.with_suffix(".sqlite3"),
                        db_path,
                        settings.replay_speedup,
                    )
                else:
                    app.state.api_services = await run_in_threadpool(
                        _build_replay_services, recording, db_path, settings.replay_speedup
                    )
                try:
                    yield
                finally:
                    del app.state.api_services
                return

            invoices = SQLiteInvoiceRepository(settings.db_path)
            batches = SQLiteBatchRepository(settings.db_path)
            payouts = SQLitePayoutRepository(settings.db_path)
            events = PayoutDecisionJournal(store=SqlitePayoutEventStore(settings.db_path))
            clock = _SystemClock()

            offramp = _configure_gaian(settings, clients)
            poller = _configure_poller(settings, clients, payouts, offramp, clock, events)
            reflector_client = clients.enter_context(httpx.Client(timeout=5.0, trust_env=False))
            fx = _OptionalFxOracle(
                ReflectorFxOracle(
                    settings.reflector_rpc_url, _REFLECTOR_FX_CONTRACT, reflector_client
                )
            )
            try:
                registry = JsonSupplierRegistry(settings.registry_path)
            except ValueError:
                if offramp is not None:
                    raise
                registry = None

            ingest = None
            if offramp is not None and registry is not None:
                ingest = IngestInvoice(
                    PdfImageQrDecoder(),
                    build_invoice_field_extractor(settings),
                    VerifyPayee(offramp, registry),
                    text_reader=PdfInvoiceTextReader(),
                )
            create_batch = None
            if offramp is not None and settings.gaian_user_id and settings.vault_public:
                create_batch = CreateBatch(
                    invoices, batches, offramp, clock, max_batch_usdc=settings.max_batch_usdc
                )

            app.state.api_services = ApiServices(
                invoices=invoices,
                batches=batches,
                payouts=payouts,
                events=events,
                clock=clock,
                approve_batch=ApproveBatch(batches, clock),
                start_payout=StartPayout(
                    batches, invoices, payouts, max_batch_usdc=settings.max_batch_usdc
                ),
                build_passport=BuildPaymentPassport(fx),
                read_payouts=ReadPayouts(invoices, batches, payouts),
                supplier_registry=registry,
                ingest_invoice=ingest,
                create_batch=create_batch,
                schedule_payout=poller.schedule if poller else None,
                reapprove_payout=ReapprovePayout(
                    payouts, batches, clock, max_batch_usdc=settings.max_batch_usdc
                ),
                cancel_payout=CancelPayout(payouts, clock),
            )
            app.state.webhook_services = None
            if poller is not None and (
                settings.gaian_webhook_secret or settings.fystack_webhook_public_key
            ):
                loop = asyncio.get_running_loop()
                schedule = poller.schedule

                def schedule_from_worker(payout_id: str) -> None:
                    loop.call_soon_threadsafe(schedule, payout_id)

                event_store = SQLiteProviderEventStore(settings.db_path)
                app.state.webhook_services = WebhookServices(
                    ApplyProviderEvent(payouts, event_store, schedule_from_worker),
                    clock,
                    settings.gaian_webhook_secret,
                    settings.fystack_webhook_public_key,
                )
            try:
                if poller is not None:
                    await poller.resume(batches)
                yield
            finally:
                if poller is not None:
                    await poller.close()
                del app.state.webhook_services
                del app.state.api_services

    app = create_contract_app(
        lifespan=lifespan,
        meta=ApiMeta(
            mode=settings.countersign_mode,
            network=recording.network
            if isinstance(recording, ReplaySnapshot)
            else settings.stellar_network,
            recorded_at=recording.recorded_at if recording else None,
            recording=recording.name if recording else None,
        ),
    )
    if tokens := settings.operator_tokens:
        app.state.operator_tokens = OperatorTokens(tokens.get_secret_value())
    app.state.write_rate_limiter = WriteRateLimiter(
        settings.write_rate_per_minute, settings.write_rate_per_ip_per_minute
    )
    app.include_router(health_router)
    app.include_router(webhook_router)
    mount_web_app(app, web_dist if web_dist is not None else WEB_DIST)
    mount_landing(app, landing_dir if landing_dir is not None else LANDING_DIR)
    return app
