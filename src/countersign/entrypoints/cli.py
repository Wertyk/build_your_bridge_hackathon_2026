"""Verification and payout commands for a configured Countersign runtime."""

from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated
from uuid import NAMESPACE_URL, uuid4, uuid5

import typer

from countersign.application.ports import PayoutConflict, VaultBusy
from countersign.bootstrap import CliConfigurationError, CliServices, build_cli_services
from countersign.domain.payout import GaianStatus, Payout, PayoutEvent, PayoutState, StellarStatus
from countersign.domain.payout import amount as normalize_amount
from countersign.domain.qr import ParsedQr
from countersign.domain.vop import VopOutcome, VopResult

app = typer.Typer(name="countersign", no_args_is_help=True, pretty_exceptions_show_locals=False)

_PLAN = (
    PayoutState.WITHDRAWAL_REQUESTED,
    PayoutState.VAULT_FUNDED,
    PayoutState.QUOTED,
    PayoutState.ORDERED,
    PayoutState.XDR_VERIFIED,
    PayoutState.SIGNED,
    PayoutState.SUBMITTED,
    PayoutState.GAIAN_VERIFIED,
    PayoutState.REMAINDER_RETURNED,
)
_UNSUCCESSFUL = {PayoutState.NEEDS_REAPPROVAL, PayoutState.FAILED, PayoutState.EXPIRED}
_EVENT_HASH_NAMES = {
    PayoutState.VAULT_FUNDED: "fundingTxHash",
    PayoutState.REMAINDER_RETURNED: "remainderTxHash",
}


def _read_qr(qr: str) -> str:
    if qr.startswith("000201"):
        return qr.strip()
    explicit_file = qr.startswith("@")
    path = Path(qr[1:] if explicit_file else qr)
    try:
        if explicit_file or path.is_file():
            return path.read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeError):
        typer.echo("Could not read the QR file as UTF-8.", err=True)
        raise typer.Exit(2) from None
    return qr.strip()


def _services(ctx: typer.Context) -> CliServices:
    if ctx.obj is not None:
        return ctx.obj
    try:
        return build_cli_services()
    except CliConfigurationError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(error.exit_code) from None


def _verification(services: CliServices, qr: str, supplier_name: str) -> tuple[ParsedQr, VopResult]:
    try:
        parsed, result = services.verify_payee(qr, supplier_name)
    except Exception:  # noqa: BLE001 - Provider errors may contain credentials.
        typer.echo("Payee verification failed. Check the QR and verification service.", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"VoP={result.outcome} requiredApprovals={result.required_approvals}")
    return parsed, result


def _require_verified_payee(result: VopResult) -> None:
    if result.blocked:
        typer.echo("VoP blocked this payout.", err=True)
        raise typer.Exit(1)


def _status(step: PayoutState, stellar: StellarStatus, gaian: GaianStatus) -> str:
    return f"step={step} Stellar={stellar} Gaian={gaian}"


class _ConsoleEvents:
    def publish(self, payout_id: str, event: PayoutEvent) -> None:
        line = _status(event.step, event.stellar_status, event.gaian_status)
        if event.tx_hash:
            line += f" {_EVENT_HASH_NAMES.get(event.step, 'paymentTxHash')}={event.tx_hash}"
        if event.order_id:
            line += f" orderId={event.order_id}"
        typer.echo(line)


def _print_result(payout: Payout) -> None:
    fields = ["result", _status(payout.state, payout.stellar_status, payout.gaian_status)]
    references = (
        ("outcome", payout.outcome),
        ("withdrawalTxHash", payout.withdrawal_tx_hash),
        ("paymentTxHash", payout.payment.tx_hash if payout.payment else None),
        ("remainderTxHash", payout.remainder.tx_hash if payout.remainder else None),
        ("orderId", payout.order.id if payout.order else None),
    )
    fields.extend(f"{name}={value}" for name, value in references if value is not None)
    typer.echo(" ".join(fields))


@app.command()
def verify(
    ctx: typer.Context,
    qr: Annotated[str, typer.Argument(help="QR payload, file path, or @file.")],
    supplier_name: Annotated[str, typer.Option(help="Supplier name in the registry.")],
) -> None:
    """Check the bank's beneficiary against the supplier registry."""
    _, result = _verification(_services(ctx), _read_qr(qr), supplier_name)
    _require_verified_payee(result)


def _new_payout(qr: str, parsed: ParsedQr, result: VopResult, ceiling: Decimal) -> Payout:
    if result.required_approvals > 1:
        typer.echo(f"This payout requires {result.required_approvals} approvals.", err=True)
        raise typer.Exit(1)
    if parsed.amount is None or parsed.currency_alpha is None:
        typer.echo("A payment QR with a supported currency and an amount is required.", err=True)
        raise typer.Exit(2)

    payout_id = uuid4().hex
    key = str(uuid5(NAMESPACE_URL, f"urn:countersign:payout:{payout_id}"))
    return Payout(
        id=payout_id,
        idempotency_key=key,
        qr=qr,
        fiat_amount=parsed.amount,
        fiat_currency=parsed.currency_alpha,
        approved_ceiling=ceiling,
        recipient=result.bank_details,
        verified_name=result.bank_name,
    )


def _select_payout(services: CliServices, payload: str, supplier: str, ceiling: Decimal) -> Payout:
    find_payout = services.find_payout
    if find_payout is not None and (saved := find_payout(payload)) is not None:
        return saved

    parsed, result = _verification(services, payload, supplier)
    # HTTP may have saved the payout while the bank lookup was in progress.
    if (
        find_payout is not None
        and result.outcome == VopOutcome.DUPLICATE_INVOICE
        and (saved := find_payout(payload)) is not None
    ):
        return saved
    _require_verified_payee(result)
    return _new_payout(payload, parsed, result, ceiling)


@app.command()
def pay(
    ctx: typer.Context,
    qr: Annotated[str, typer.Argument(help="QR payload, file path, or @file.")],
    supplier_name: Annotated[str, typer.Option(help="Supplier name in the registry.")],
    ceiling_usdc: Annotated[str, typer.Option(help="Maximum approved amount in USDC.")],
    dry_run: Annotated[
        bool, typer.Option(help="Verify the payee and show the payment plan.")
    ] = False,
) -> None:
    """Verify a supplier and advance the payout as far as provider statuses permit."""
    try:
        ceiling = normalize_amount(Decimal(ceiling_usdc))
        if not ceiling:
            raise ValueError
    except (InvalidOperation, ValueError):
        typer.echo("--ceiling-usdc must be a positive USDC amount with up to 7 decimals.", err=True)
        raise typer.Exit(2) from None

    services = _services(ctx)
    payload = _read_qr(qr)
    if dry_run:
        _, result = _verification(services, payload, supplier_name)
        _require_verified_payee(result)
        typer.echo("dry-run payment plan")
        for step in _PLAN:
            typer.echo(_status(step, StellarStatus.NONE, GaianStatus.NONE))
        return

    try:
        payout = _select_payout(services, payload, supplier_name, ceiling)
        if payout.approved_ceiling != ceiling:
            raise PayoutConflict(payout.id)
        if payout.revision:
            typer.echo(f"resuming payout {payout.id}")
        outcome = services.run_payout(payout, _ConsoleEvents())
    except typer.Exit:
        raise
    except CliConfigurationError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(error.exit_code) from None
    except PayoutConflict:
        typer.echo("Payout terms conflict with the saved payout for this QR.", err=True)
        raise typer.Exit(1) from None
    except VaultBusy:
        typer.echo("The payout vault is handling another payout.", err=True)
        raise typer.Exit(1) from None
    except Exception:  # noqa: BLE001 - Provider errors may contain credentials.
        typer.echo("Payout stopped. Reuse the same QR and ceiling to resume.", err=True)
        raise typer.Exit(1) from None

    if outcome.id != payout.id:
        typer.echo(f"resuming payout {outcome.id}")
    _print_result(outcome)
    if outcome.state in _UNSUCCESSFUL or outcome.outcome in _UNSUCCESSFUL:
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
