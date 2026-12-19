"""Translate domain data into public HTTP responses."""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from urllib.parse import quote, urljoin

from countersign.application.read_payouts import (
    PAYOUT_HISTORY_PREFIX,
    PayoutContext,
    ReturnedRemainder,
)
from countersign.domain import payout, xdr_guard
from countersign.domain import vop as domain_vop
from countersign.domain.passport import PassportApproval, PaymentPassport

from . import dto


def _money(value: Decimal) -> str:
    return format(payout.amount(value), "f")


def _map_qr_details(details: domain_vop.BankDetails) -> dto.QrDetails:
    account = details.account_number
    return dto.QrDetails(
        bank_bin=details.bank_bin,
        account=f"•••• {account[-4:]}" if len(account) > 4 else "••••",
    )


def map_supplier_names(suppliers: Sequence[domain_vop.Supplier]) -> list[dto.SupplierName]:
    names = {supplier.name for supplier in suppliers}
    return [dto.SupplierName(name=name) for name in sorted(names, key=lambda n: (n.casefold(), n))]


def map_vop(result: domain_vop.VopResult) -> dto.VopResult:
    return dto.VopResult(
        outcome=dto.VopOutcome[result.outcome.name],
        required_approvals=result.required_approvals,
        blocked=result.blocked,
        similarity=result.similarity,
        invoice_name=result.invoice_name,
        bank_name=result.bank_name,
        bank_name_supplier=result.bank_name_supplier,
        bank_name_supplier_account_on_file=result.bank_name_supplier_account_on_file,
        registered_accounts=[_map_qr_details(details) for details in result.registered_accounts],
        name_diff=dto.NameDiff(
            invoice=[
                dto.DiffSegment(kind=segment.kind, text=segment.text)
                for segment in result.name_diff.invoice
            ],
            bank=[
                dto.DiffSegment(kind=segment.kind, text=segment.text)
                for segment in result.name_diff.bank
            ],
        ),
    )


def _invoice_status(
    vop: domain_vop.VopResult, batch_id: str | None, transfer: payout.Payout | None
) -> dto.InvoiceStatus:
    if vop.blocked:
        return dto.InvoiceStatus.BLOCKED
    if transfer is None:
        return dto.InvoiceStatus.IN_BATCH if batch_id else dto.InvoiceStatus.OPEN
    match transfer.outcome or transfer.state:
        case payout.PayoutState.NEEDS_REAPPROVAL:
            return dto.InvoiceStatus.NEEDS_DECISION
        case payout.PayoutState.COMPLETED:
            return dto.InvoiceStatus.PAID
        case payout.PayoutState.CANCELLED:
            return dto.InvoiceStatus.CANCELLED
        case payout.PayoutState.FAILED | payout.PayoutState.EXPIRED:
            return dto.InvoiceStatus.FAILED
        case _:
            return dto.InvoiceStatus.PAYING


def map_invoice(
    *,
    invoice_id: str,
    invoice_hash: str,
    invoice_number: str,
    supplier_name: str,
    currency: str,
    amount: Decimal,
    received_at: datetime,
    vop: domain_vop.VopResult,
    injected_text: Sequence[dto.InjectedText] = (),
    batch_id: str | None = None,
    transfer: payout.Payout | None = None,
    earlier_payment_tx_hash: str | None = None,
) -> dto.Invoice:
    warning = vop.duplicate_warning
    duplicate_warning = None
    if warning is not None:
        if warning.invoice_id.startswith(PAYOUT_HISTORY_PREFIX):
            duplicate_warning = dto.DuplicateWarning(
                reason="Same bank account and amount as an earlier payout made from the command line.",
                invoice_url=None,
                payment_tx_hash=earlier_payment_tx_hash,
            )
        else:
            duplicate_warning = dto.DuplicateWarning(
                reason=warning.reason,
                invoice_url=f"/api/invoices/{warning.invoice_id}",
                payment_tx_hash=None,
            )
    return dto.Invoice(
        id=invoice_id,
        invoice_hash=invoice_hash,
        invoice_number=invoice_number,
        supplier_name=supplier_name,
        status=_invoice_status(vop, batch_id, transfer),
        batch_id=batch_id,
        payout_id=transfer.id if transfer is not None else None,
        currency=currency,
        amount=_money(amount),
        received_at=received_at,
        qr=_map_qr_details(vop.bank_details),
        vop=map_vop(vop),
        injected_text=list(injected_text),
        duplicate_warning=duplicate_warning,
    )


def map_quote(quote: payout.Quote) -> dto.Quote:
    return dto.Quote(
        id=quote.id,
        usdc_amount=_money(quote.usdc_amount),
        fiat_amount=_money(quote.fiat_amount),
        fiat_currency=quote.fiat_currency,
        expires_at=quote.expires_at,
    )


def map_payout(transfer: payout.Payout) -> dto.PayoutStarted:
    return dto.PayoutStarted(id=transfer.id)


def map_payout_summary(context: PayoutContext) -> dto.PayoutSummary:
    transfer, invoice = context.payout, context.invoice
    decision = None
    if review := context.decision:
        decision = dto.ReapprovalDetails(
            round=transfer.reapproval_round,
            quote_id=review.quote.id,
            reason=review.reason,
            quote_usdc=_money(review.quote.usdc_amount),
            quote_expires_at=review.quote.expires_at,
            ceiling_usdc=_money(transfer.approved_ceiling),
            ceiling_after_approval_usdc=_money(payout.approval_ceiling(review.quote.usdc_amount)),
            funded_usdc=_money(review.funded_usdc),
            required_approvals=review.required_approvals,
            approvals=[
                dto.DecisionVote(operator=vote.operator, at=vote.at) for vote in review.approvals
            ],
            holder_name=review.holder_name,
        )
    return dto.PayoutSummary(
        id=transfer.id,
        invoice_id=invoice.id,
        invoice_number=invoice.invoice_number,
        supplier_name=invoice.supplier_name,
        fiat_amount=_money(transfer.fiat_amount),
        fiat_currency=transfer.fiat_currency,
        approved_ceiling_usdc=_money(transfer.approved_ceiling),
        state=transfer.state,
        outcome=transfer.outcome,
        paid_at=transfer.paid_at,
        holder_name=transfer.account_holder(invoice.vop.bank_name),
        decision=decision,
    )


def map_passport_summary(context: PayoutContext) -> dto.PassportSummary:
    transfer, invoice = context.payout, context.invoice
    assert transfer.order is not None and transfer.payment is not None
    return dto.PassportSummary(
        payout_id=transfer.id,
        invoice_number=invoice.invoice_number,
        supplier_name=invoice.supplier_name,
        fiat_amount=_money(transfer.fiat_amount),
        fiat_currency=transfer.fiat_currency,
        usdc_amount=_money(transfer.order.settlement_amount),
        paid_at=transfer.paid_at,
        payment_tx_hash=transfer.payment.tx_hash,
    )


def map_batch_row(invoice_id: str, transfer: payout.Payout | None) -> dto.BatchRow:
    return dto.BatchRow(
        invoice_id=invoice_id,
        payout_id=transfer.id if transfer is not None else None,
        state=transfer.state if transfer is not None else None,
        outcome=transfer.outcome if transfer is not None else None,
    )


def map_payout_decision(transfer: payout.Payout) -> dto.PayoutDecision:
    return dto.PayoutDecision(
        id=transfer.id, state=transfer.state, ceiling_usdc=_money(transfer.approved_ceiling)
    )


def _check_value(value: object) -> dto.XdrCheckValue:
    if isinstance(value, Decimal):
        try:
            return _money(value)
        except ValueError:
            # The guard can reject negative, nonfinite or overprecise amounts.
            return format(value, "f")
    if isinstance(value, xdr_guard.TimeBounds):
        return dto.XdrTimeBounds(min_time=value.min_time, max_time=value.max_time)
    if isinstance(value, (str, int, tuple)) or value is None:
        return value
    raise TypeError(f"Unsupported XDR check value type: {type(value).__name__}")


def map_guard_result(result: xdr_guard.GuardResult) -> list[dto.XdrCheck]:
    return [
        dto.XdrCheck(
            name=check.name,
            ok=check.ok,
            expected=_check_value(check.expected),
            actual=_check_value(check.actual),
        )
        for check in result.checks
    ]


def map_payout_event(
    payout_id: str,
    event: payout.PayoutEvent,
    *,
    ledger_status: payout.LedgerStatus | None = None,
    guard_result: xdr_guard.GuardResult | None = None,
) -> dto.PayoutEvent:
    """Keep ledger status independent from payout and off-ramp outcomes."""
    stellar_status = (
        dto.StellarStatus.FAILED
        if ledger_status == payout.LedgerStatus.FAILED
        or event.stellar_status == payout.StellarStatus.EXPIRED
        else dto.StellarStatus(event.stellar_status.value)
    )
    if guard_result is None:
        guard_result = event.guard_result
    return dto.PayoutEvent(
        payout_id=payout_id,
        step=event.step,
        at=event.at,
        stellar_status=stellar_status,
        gaian_status=event.gaian_status,
        tx_hash=event.tx_hash,
        order_id=event.order_id,
        message=event.failure_reason,
        xdr_checks=map_guard_result(guard_result) if guard_result is not None else None,
    )


def map_passport(
    *,
    payout_id: str,
    invoice_hash: str,
    invoice_number: str,
    supplier_name: str,
    paid_at: datetime | None,
    vop: domain_vop.VopResult,
    approvals: Sequence[PassportApproval],
    treasury_to_vault_tx: str,
    vault_to_gaian_tx: str,
    order_id: str,
    fiat_amount: Decimal,
    fiat_currency: str,
    usdc_amount: Decimal,
    fx: dto.Fx,
    stellar_source: str,
    gaian_source: str,
    reference_line: str,
    holder_name: str | None = None,
    memo: str | None = None,
    treasury_to_vault_url: str | None = None,
    vault_to_gaian_url: str | None = None,
    remainder: ReturnedRemainder | None = None,
) -> dto.Passport:
    """Assemble a wire passport from its recorded fields."""
    return dto.Passport(
        payout_id=payout_id,
        invoice_hash=invoice_hash,
        invoice_number=invoice_number,
        supplier_name=supplier_name,
        paid_at=paid_at,
        holder_name=holder_name,
        vop=map_vop(vop),
        approvals=[
            dto.Approval(
                approver=approval.approver,
                at=approval.at,
                source=approval.source,
                kind=approval.kind,
                ceiling_usdc=_money(approval.ceiling_usdc)
                if approval.ceiling_usdc is not None
                else None,
            )
            for approval in approvals
        ],
        treasury_to_vault_tx=treasury_to_vault_tx,
        vault_to_gaian_tx=vault_to_gaian_tx,
        order_id=order_id,
        fiat_amount=_money(fiat_amount),
        fiat_currency=fiat_currency,
        usdc_amount=_money(usdc_amount),
        remainder_usdc=_money(remainder.usdc) if remainder is not None else None,
        remainder_tx=remainder.tx_hash if remainder is not None else None,
        remainder_url=(
            urljoin(vault_to_gaian_url, quote(remainder.tx_hash, safe=""))
            if vault_to_gaian_url and remainder is not None
            else None
        ),
        fx=fx,
        status_sources=dto.StatusSources(stellar=stellar_source, gaian=gaian_source),
        reference_line=reference_line,
        memo=memo,
        treasury_to_vault_url=treasury_to_vault_url,
        vault_to_gaian_url=vault_to_gaian_url,
    )


def map_payment_passport(
    passport: PaymentPassport, remainder: ReturnedRemainder | None = None
) -> dto.Passport:
    fx = passport.fx
    reference = [f"invoice {passport.invoice_number}", f"supplier {passport.supplier_name}"]
    if passport.paid_at is not None:
        reference.append(f"paid {passport.paid_at.isoformat().replace('+00:00', 'Z')}")
    reference.extend(
        (
            f"order {passport.order_id}",
            f"vault-tx {passport.vault_to_gaian_tx}",
            f"treasury-tx {passport.treasury_to_vault_tx}",
            f"{passport.fiat_amount.normalize():f} {passport.fiat_currency}",
            f"{passport.usdc_amount:f} USDC",
            "completed",
        )
    )
    return map_passport(
        payout_id=passport.payout_id,
        invoice_hash=passport.invoice_hash,
        invoice_number=passport.invoice_number,
        supplier_name=passport.supplier_name,
        paid_at=passport.paid_at,
        holder_name=passport.holder_name,
        vop=passport.vop,
        approvals=passport.approvals,
        treasury_to_vault_tx=passport.treasury_to_vault_tx,
        vault_to_gaian_tx=passport.vault_to_gaian_tx,
        order_id=passport.order_id,
        fiat_amount=passport.fiat_amount,
        fiat_currency=passport.fiat_currency,
        usdc_amount=passport.usdc_amount,
        fx=dto.Fx(
            source=fx.source,
            rate=format(fx.oracle_rate, "f") if fx.oracle_rate is not None else None,
            gaian_rate=format(fx.gaian_rate, "f") if fx.gaian_rate is not None else None,
            effective_rate=format(passport.effective_rate, "f"),
            spread_bps=float(fx.spread_bps) if fx.spread_bps is not None else None,
            at=fx.at,
        ),
        stellar_source=passport.stellar_source,
        gaian_source=passport.gaian_source,
        reference_line=" · ".join(reference),
        memo=passport.memo,
        treasury_to_vault_url=passport.treasury_to_vault_url,
        vault_to_gaian_url=passport.vault_to_gaian_url,
        remainder=remainder,
    )
