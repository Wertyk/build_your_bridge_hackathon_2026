"""Compose the application's infrastructure and entry point dependencies."""

from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fastapi import FastAPI
from pydantic import SecretStr, ValidationError
from stellar_sdk import Network
from stellar_sdk.exceptions import SdkError

from countersign.adapters.fystack import FystackClient
from countersign.adapters.fystack.gateway import FystackCustodyGateway
from countersign.adapters.gaian import GaianClient
from countersign.adapters.gaian.gateway import GaianOffRampGateway
from countersign.adapters.http.health import router as health_router
from countersign.adapters.http.static import WEB_DIST, mount_web_app
from countersign.adapters.registry.json_registry import JsonSupplierRegistry
from countersign.adapters.sqlite.payout_repository import SQLitePayoutRepository
from countersign.adapters.stellar import StellarClient
from countersign.adapters.stellar.gateway import StellarLedgerGateway
from countersign.application.execute_payout import ExecutePayout
from countersign.application.ports import (
    Clock,
    CustodyGateway,
    EventPublisher,
    LedgerGateway,
    OffRampGateway,
    PayoutConflict,
    PayoutRepository,
)
from countersign.application.verify_payee import VerifyPayee
from countersign.domain.payout import Payout, PayoutRail
from countersign.domain.qr import ParsedQr
from countersign.domain.vop import VopResult
from countersign.entrypoints.settings import Settings

_HORIZON_TESTNET = "https://horizon-testnet.stellar.org"


class CliConfigurationError(ValueError):
    """A configuration error whose message is safe for the terminal."""


@dataclass(frozen=True)
class CliServices:
    verify_payee: Callable[[str, str], tuple[ParsedQr, VopResult]]
    run_payout: Callable[[Payout, EventPublisher], Payout]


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


def build_cli_services(settings: Settings | None = None) -> CliServices:
    if settings is None:
        try:
            settings = Settings()
        except ValidationError as error:
            fields = ", ".join(str(issue["loc"][0]).upper() for issue in error.errors())
            raise CliConfigurationError(f"Invalid CLI settings: {fields}.") from None

    gaian = _require_settings(settings, "GAIAN_API_KEY", "GAIAN_SECRET")
    try:
        registry = JsonSupplierRegistry(settings.registry_path)
    except ValueError as error:
        raise CliConfigurationError(str(error)) from None

    def verify(qr: str, supplier: str) -> tuple[ParsedQr, VopResult]:
        with GaianClient(gaian["GAIAN_API_KEY"], gaian["GAIAN_SECRET"]) as client:
            lookup = GaianOffRampGateway(client, user_id=settings.gaian_user_id)
            return VerifyPayee(lookup, registry)(qr, supplier)

    def run_payout(payout: Payout, events: EventPublisher) -> Payout:
        return _run_configured_payout(settings, gaian, payout, events)

    return CliServices(verify, run_payout)


def _run_configured_payout(
    settings: Settings, gaian: dict[str, str], payout: Payout, events: EventPublisher
) -> Payout:
    config = _require_settings(
        settings,
        "GAIAN_USER_ID",
        "FYSTACK_API_KEY",
        "FYSTACK_API_SECRET",
        "FYSTACK_WALLET_ID",
        "USDC_ISSUER",
        "VAULT_PUBLIC",
        "VAULT_SECRET",
        "TREASURY_ADDRESS",
    )
    clock = _SystemClock()
    with ExitStack() as clients:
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
                httpx.Client(
                    base_url=_HORIZON_TESTNET,
                    timeout=10.0,
                    trust_env=False,
                )
            )
            ledger = StellarLedgerGateway(stellar, horizon, rail, config["VAULT_SECRET"], clock)
        except (SdkError, ValueError):
            raise CliConfigurationError(
                "Invalid Stellar rail. Check USDC_ISSUER, VAULT_PUBLIC, VAULT_SECRET and TREASURY_ADDRESS."
            ) from None

        gaian_client = clients.enter_context(
            GaianClient(gaian["GAIAN_API_KEY"], gaian["GAIAN_SECRET"])
        )
        fystack_client = clients.enter_context(
            FystackClient(config["FYSTACK_API_KEY"], config["FYSTACK_API_SECRET"])
        )
        offramp = GaianOffRampGateway(
            gaian_client, user_id=config["GAIAN_USER_ID"], vault_address=rail.vault_address
        )
        custody = FystackCustodyGateway(
            fystack_client, wallet_id=config["FYSTACK_WALLET_ID"], vault_address=rail.vault_address
        )
        repository = SQLitePayoutRepository(settings.db_path)
        return build_payout_runner(repository, custody, offramp, ledger, clock, rail)(
            payout, events
        )


def build_payout_runner(
    repository: PayoutRepository,
    custody: CustodyGateway,
    offramp: OffRampGateway,
    ledger: LedgerGateway,
    clock: Clock,
    rail: PayoutRail,
) -> Callable[[Payout, EventPublisher], Payout]:
    def run_payout(payout: Payout, events: EventPublisher) -> Payout:
        try:
            repository.save(payout)
        except PayoutConflict:
            saved = repository.get(payout.id)
            if saved is None or (
                saved.idempotency_key,
                saved.qr,
                saved.fiat_amount,
                saved.fiat_currency,
                saved.approved_ceiling,
            ) != (
                payout.idempotency_key,
                payout.qr,
                payout.fiat_amount,
                payout.fiat_currency,
                payout.approved_ceiling,
            ):
                raise

        return ExecutePayout(repository, custody, offramp, ledger, events, clock, rail).run(
            payout.id
        )

    return run_payout


def build_app(*, web_dist: Path = WEB_DIST) -> FastAPI:
    app = FastAPI(title="Countersign")
    app.include_router(health_router)
    mount_web_app(app, web_dist)
    return app
