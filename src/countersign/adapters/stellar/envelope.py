"""Decode, validate and sign a Stellar transaction with the SDK."""

from base64 import b64decode
from dataclasses import dataclass
from decimal import Context, Decimal, localcontext

from stellar_sdk import Keypair, TransactionEnvelope
from stellar_sdk import xdr as stellar_xdr
from stellar_sdk.exceptions import SdkError
from stellar_sdk.operation import Operation, Payment

from countersign.domain.xdr_guard import (
    ExpectedPayment,
    GuardResult,
    ParsedOperation,
    ParsedPayment,
    TimeBounds,
    check_payment,
)

# SDK conversion between units and stroops uses the active Decimal context.
_XDR_AMOUNT_CONTEXT = Context(prec=28)


class InvalidXdrError(ValueError):
    """The input cannot be used as an unsigned payment envelope."""


class XdrRejected(ValueError):
    """The payment failed the domain guard."""

    def __init__(self, result: GuardResult) -> None:
        self.result = result
        failed = ", ".join(check.name for check in result.checks if not check.ok)
        super().__init__(f"XDR payment rejected: {failed}")


@dataclass(frozen=True)
class SignedPayment:
    xdr: str
    tx_hash: str
    result: GuardResult


def _decode_envelope(xdr_b64: str, passphrase: str) -> TransactionEnvelope:
    try:
        raw = b64decode(xdr_b64, validate=True)
        xdr_object = stellar_xdr.TransactionEnvelope.from_xdr_bytes(raw)
        with localcontext(_XDR_AMOUNT_CONTEXT):
            envelope = TransactionEnvelope.from_xdr_object(xdr_object, passphrase)
            round_trip = envelope.to_xdr_object().to_xdr_bytes()
    except (ValueError, EOFError, SdkError) as error:
        raise InvalidXdrError("Invalid Stellar transaction XDR") from error
    if raw != round_trip:
        raise InvalidXdrError("Stellar transaction XDR changes on decoding")
    return envelope


def _parse_operation(operation: Operation) -> ParsedOperation:
    source = operation.source.universal_account_id if operation.source is not None else None
    if isinstance(operation, Payment):
        return ParsedOperation(
            kind="payment",
            source=source,
            destination=operation.destination.universal_account_id,
            asset_code=operation.asset.code,
            asset_issuer=operation.asset.issuer,
            amount=Decimal(operation.amount),
        )
    return ParsedOperation(kind=type(operation).__name__, source=source)


def _memo_value(memo: stellar_xdr.Memo) -> str | int | None:
    if memo.text is not None:
        try:
            return memo.text.decode("utf-8")
        except UnicodeDecodeError:
            return None
    if memo.id is not None:
        return memo.id.uint64
    if memo.hash is not None:
        return memo.hash.hash.hex()
    if memo.ret_hash is not None:
        return memo.ret_hash.hash.hex()
    return None


def _parse_envelope(envelope: TransactionEnvelope) -> ParsedPayment:
    tx = envelope.transaction
    memo = tx.memo.to_xdr_object()
    bounds = tx.preconditions.time_bounds if tx.preconditions else None
    return ParsedPayment(
        network_passphrase=envelope.network_passphrase,
        source=tx.source.universal_account_id,
        operations=tuple(_parse_operation(operation) for operation in tx.operations),
        memo_type=memo.type.name,
        memo=_memo_value(memo),
        timebounds=TimeBounds(bounds.min_time, bounds.max_time) if bounds else None,
    )


def parse_xdr(xdr_b64: str, passphrase: str) -> ParsedPayment:
    """Unsigned XDR carries no network ID. Use the supplied trusted signing context."""
    return _parse_envelope(_decode_envelope(xdr_b64, passphrase))


def _sign_if_valid(
    xdr_b64: str,
    expected: ExpectedPayment,
    keypair_secret: str,
    *,
    passphrase: str,
) -> SignedPayment:
    envelope = _decode_envelope(xdr_b64, passphrase)
    if envelope.signatures:
        raise InvalidXdrError("Expected an unsigned Stellar transaction XDR")

    result = check_payment(expected, _parse_envelope(envelope))
    if not result.ok:
        raise XdrRejected(result)

    keypair = Keypair.from_secret(keypair_secret)
    if keypair.public_key != envelope.transaction.source.account_id:
        raise ValueError("Signing key does not match the vault public key")
    with localcontext(_XDR_AMOUNT_CONTEXT):
        envelope.sign(keypair)
        return SignedPayment(xdr=envelope.to_xdr(), tx_hash=envelope.hash_hex(), result=result)
