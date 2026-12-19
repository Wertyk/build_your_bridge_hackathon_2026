"""Resolve the UI's invoice, approval, payout and passport requests."""

from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from email import policy
from email.parser import BytesParser
from typing import Annotated, Protocol
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from countersign.adapters.gaian import GaianError
from countersign.application.approve_batch import ApproveBatch
from countersign.application.build_passport import BuildPaymentPassport
from countersign.application.cancel_payout import CancelPayout
from countersign.application.create_batch import CreateBatch
from countersign.application.ingest_invoice import IngestInvoice
from countersign.application.ports import (
    BatchRepository,
    Clock,
    InvoiceRepository,
    PayoutConflict,
    PayoutRepository,
    SupplierRegistry,
)
from countersign.application.read_payouts import PAYOUT_HISTORY_PREFIX, ReadPayouts
from countersign.application.reapprove_payout import ReapprovePayout
from countersign.application.start_payout import StartPayout
from countersign.domain.batch import (
    Batch,
    BatchConflict,
    BatchLimitExceeded,
    BatchNotFound,
    InvoiceRecord,
)
from countersign.domain.invoice import ExtractedFields, FieldValue
from countersign.domain.payout import (
    TERMINAL_OUTCOMES,
    InvalidTransition,
    Payout,
    PayoutEvent,
    PayoutState,
    amount,
)
from countersign.domain.qr import QrFormatError
from countersign.domain.vop import BankDetails, verify_payee

from . import dto, mapping
from .auth import OPERATOR_UNAUTHORIZED, OperatorRoute, operator_router, require_operator
from .passport_csv import export_passports_csv
from .sse import PayoutEventJournal, PayoutStreamResponse, current_event

router = APIRouter(prefix="/api", route_class=OperatorRoute)
router.include_router(operator_router)
READ_ONLY_DETAIL = (
    "This is a read-only replay of a recorded testnet run. "
    "Live actions need an operator in live mode."
)
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024
_INVOICE_TYPES = {"application/pdf", "image/png", "image/jpeg"}
_UPLOAD_SCHEMA = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {
                        "file": {"type": "string", "format": "binary"},
                        "supplierName": {"type": "string"},
                        "invoiceNumber": {"type": "string"},
                    },
                },
                "encoding": {"file": {"contentType": "application/pdf, image/png, image/jpeg"}},
            }
        },
    }
}
_WRITE_ERRORS = {
    401: OPERATOR_UNAUTHORIZED,
    403: {"model": dto.ErrorResponse, "description": READ_ONLY_DETAIL},
    429: {
        "model": dto.ErrorResponse,
        "description": "The operator or IP has reached the write request limit.",
        "headers": {"Retry-After": {"schema": {"type": "integer", "minimum": 1}}},
    },
}
_UNAVAILABLE = {503: {"model": dto.ErrorResponse, "description": "Provider settings are missing."}}
_PROVIDER_ERROR = {502: {"model": dto.ErrorResponse, "description": "The provider request failed."}}
_CEILING_ERROR = {
    422: {
        "description": "The request is invalid or the batch ceiling exceeds the USDC limit.",
        "content": {
            "application/json": {
                "schema": {
                    "oneOf": [
                        {"$ref": "#/components/schemas/HTTPValidationError"},
                        {"$ref": "#/components/schemas/ErrorResponse"},
                    ]
                }
            }
        },
    }
}
_BATCH_ERRORS = {
    404: {"model": dto.ErrorResponse, "description": "The batch or invoice is unknown."},
    409: {"model": dto.ErrorResponse, "description": "The batch cannot start a payout."},
}


_DECISION_ERRORS = {
    **_WRITE_ERRORS,
    **_UNAVAILABLE,
    404: {"model": dto.ErrorResponse, "description": "Payout not found."},
    409: {"model": dto.ErrorResponse, "description": "Payout is not awaiting this decision."},
}


class PayoutEventStream(Protocol):
    def stream(self, payout_id: str, snapshot: PayoutEvent) -> AsyncIterator[str]: ...


class PayoutDecisionJournal(PayoutEventJournal):
    """Record decisions in the same journal as execution events."""

    def resume(self, payout_id: str, decision: PayoutEvent) -> None:
        self.publish(payout_id, decision)


@dataclass(frozen=True)
class ApiServices:
    invoices: InvoiceRepository
    batches: BatchRepository
    payouts: PayoutRepository
    events: PayoutEventStream
    clock: Clock
    approve_batch: ApproveBatch
    start_payout: StartPayout
    build_passport: BuildPaymentPassport
    read_payouts: ReadPayouts
    supplier_registry: SupplierRegistry | None = None
    ingest_invoice: IngestInvoice | None = None
    create_batch: CreateBatch | None = None
    schedule_payout: Callable[[str], None] | None = None
    reapprove_payout: ReapprovePayout | None = None
    cancel_payout: CancelPayout | None = None
    stellar_source: str = "Horizon testnet"
    gaian_source: str = "Gaian sandbox order status"
    invoice_annotations: Mapping[str, Sequence[dto.InjectedText]] = field(default_factory=dict)
    batch_payout_ids: Mapping[str, str] = field(default_factory=dict)
    gaian_rates: Mapping[str, Decimal] = field(default_factory=dict)


def _services(request: Request) -> ApiServices:
    services = getattr(request.app.state, "api_services", None)
    if services is None:
        raise HTTPException(503, "Countersign services are unavailable")
    return services


Services = Annotated[ApiServices, Depends(_services)]
Operator = Annotated[str, Depends(require_operator)]


@router.get("/meta", response_model=dto.ApiMeta)
def get_meta(request: Request) -> dto.ApiMeta:
    return request.app.state.api_meta


@router.get("/suppliers", response_model=list[dto.SupplierName], responses=_UNAVAILABLE)
def list_suppliers(services: Services) -> list[dto.SupplierName]:
    """List only display names from the supplier registry."""
    if services.supplier_registry is None:
        raise HTTPException(503, "Supplier registry is unavailable")
    return mapping.map_supplier_names(services.supplier_registry.list_suppliers())


def _invoice_dto(
    invoice: InvoiceRecord,
    services: ApiServices,
    link: tuple[str | None, Payout | None] = (None, None),
) -> dto.Invoice:
    batch_id, payout = link
    annotations = [dto.InjectedText(page=span.page, text=span.text) for span in invoice.annotations]
    annotations.extend(services.invoice_annotations.get(invoice.id, ()))
    unique_annotations = {(span.page, span.text): span for span in annotations}
    payment_hash = None
    warning = invoice.vop.duplicate_warning
    if warning is not None and warning.invoice_id.startswith(PAYOUT_HISTORY_PREFIX):
        payout_id = warning.invoice_id.removeprefix(PAYOUT_HISTORY_PREFIX)
        payment_hash = services.read_payouts.confirmed_payment_tx_hash(payout_id)
    return mapping.map_invoice(
        invoice_id=invoice.id,
        invoice_hash=invoice.invoice_hash,
        invoice_number=invoice.invoice_number,
        supplier_name=invoice.supplier_name,
        currency=invoice.fiat_currency,
        amount=invoice.fiat_amount,
        received_at=invoice.received_at,
        vop=invoice.vop,
        injected_text=list(unique_annotations.values()),
        batch_id=batch_id,
        transfer=payout,
        earlier_payment_tx_hash=payment_hash,
    )


@router.get("/invoices", response_model=list[dto.Invoice])
def list_invoices(services: Services) -> list[dto.Invoice]:
    links = services.read_payouts.invoice_links()
    return [
        _invoice_dto(invoice, services, links.get(invoice.id, (None, None)))
        for invoice in services.invoices.list()
    ]


@router.get(
    "/invoices/{id}",
    response_model=dto.Invoice,
    responses={404: {"model": dto.ErrorResponse, "description": "Invoice not found."}},
)
def get_invoice(id: str, services: Services) -> dto.Invoice:
    invoice = services.invoices.get(id)
    if invoice is None:
        raise HTTPException(404, "Invoice not found")
    link = services.read_payouts.invoice_links().get(id, (None, None))
    return _invoice_dto(invoice, services, link)


async def _read_upload(request: Request) -> tuple[bytes, str, ExtractedFields | None]:
    content_type = request.headers.get("content-type", "")
    if (
        "\r" in content_type
        or "\n" in content_type
        or not content_type.lower().startswith("multipart/form-data")
    ):
        raise HTTPException(400, "Upload one PDF, PNG or JPEG as multipart/form-data")

    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > _MAX_UPLOAD_BYTES:
            raise HTTPException(413, "The invoice upload exceeds 10 MiB")
        data.extend(chunk)

    headers = f"Content-Type: {content_type}\r\n\r\n".encode("latin-1")
    return await run_in_threadpool(_decode_upload, headers + data)


def _decode_upload(body: bytes) -> tuple[bytes, str, ExtractedFields | None]:
    message = BytesParser(policy=policy.default).parsebytes(body)
    if message.defects or not message.is_multipart():
        raise HTTPException(400, "Invalid multipart invoice upload")

    fields: dict[str, FieldValue] = {}
    document = None
    media_type = ""
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if (
            part.defects
            or part.is_multipart()
            or part.get_content_disposition() != "form-data"
            or part.get("content-transfer-encoding") is not None
        ):
            raise HTTPException(400, "Invalid multipart invoice field")

        if name == "file" and document is None and part.get_filename():
            media_type = part.get_content_type()
            if media_type not in _INVOICE_TYPES:
                raise HTTPException(400, "Upload an invoice as PDF, PNG or JPEG")
            document = part.get_payload(decode=True)
        elif name in {"supplierName", "invoiceNumber"} and name not in fields:
            try:
                value = part.get_payload(decode=True).decode("utf-8").strip()
            except UnicodeDecodeError:
                raise HTTPException(400, "Invoice form fields must be UTF-8") from None
            fields[name] = FieldValue(value, "manual")
        else:
            raise HTTPException(400, "Unexpected or repeated invoice form field")

    if document is None:
        raise HTTPException(400, "The invoice file is required")
    manual = (
        ExtractedFields(
            supplier_name=fields.get("supplierName"), invoice_number=fields.get("invoiceNumber")
        )
        if fields
        else None
    )
    return document, media_type, manual


def _store_invoice(
    services: ApiServices, document: bytes, media_type: str, manual: ExtractedFields | None
) -> dto.Invoice:
    assert services.ingest_invoice is not None
    try:
        ingested = services.ingest_invoice(
            document,
            media_type,
            manual_fields=manual
            if manual and manual.supplier_name and manual.supplier_name.value
            else None,
            seen_invoices=services.invoices.seen_keys(),
        )
        qr = ingested.qr
        assert qr.bank_bin and qr.account_number and qr.amount is not None
        fiat_amount = amount(qr.amount)
        if fiat_amount == 0:
            raise ValueError("The VietQR payment amount must be positive")
    except (GaianError, httpx.HTTPError):
        raise HTTPException(502, "The provider could not verify the invoice QR") from None
    except ValueError as error:
        detail = str(error)
        if isinstance(error, QrFormatError):
            detail = f"This QR code is not a VietQR payment code ({detail})."
        raise HTTPException(400, detail) from None

    supplier = ingested.fields.supplier_name
    number = (manual.invoice_number if manual else None) or ingested.fields.invoice_number
    vop = ingested.vop or verify_payee(
        invoice_name="",
        bank_name=None,
        bank_details=BankDetails(qr.bank_bin, qr.account_number),
        suppliers=(),
        invoice_hash=ingested.invoice_hash,
    )
    invoice = InvoiceRecord(
        id=str(uuid4()),
        invoice_hash=ingested.invoice_hash,
        invoice_number=number.value if number and number.value else qr.purpose or "",
        supplier_name=supplier.value.strip() if supplier else "",
        qr=qr.raw,
        fiat_amount=fiat_amount,
        fiat_currency="VND",
        received_at=services.clock.now(),
        vop=vop,
        annotations=ingested.annotations,
    )
    return _invoice_dto(services.invoices.add_checked(invoice), services)


@router.post(
    "/invoices",
    status_code=201,
    response_model=dto.Invoice,
    openapi_extra=_UPLOAD_SCHEMA,
    responses={
        **_WRITE_ERRORS,
        **_UNAVAILABLE,
        **_PROVIDER_ERROR,
        400: {
            "model": dto.ErrorResponse,
            "description": "Invalid invoice or QR. A single VietQR in VND is required.",
        },
        413: {"model": dto.ErrorResponse, "description": "The invoice upload exceeds 10 MiB."},
    },
)
async def upload_invoice(request: Request, operator: Operator, services: Services) -> dto.Invoice:
    if services.ingest_invoice is None:
        raise HTTPException(503, "Configure Gaian credentials to verify invoice QR codes")
    document, media_type, manual = await _read_upload(request)
    return await run_in_threadpool(_store_invoice, services, document, media_type, manual)


def _batch_status(batch: Batch, attempts: dict[int, Payout]) -> dto.BatchStatus:
    if not attempts:
        return dto.BatchStatus.APPROVED if batch.approved else dto.BatchStatus.AWAITING_APPROVAL
    if any(payout.state == PayoutState.NEEDS_REAPPROVAL for payout in attempts.values()):
        # A payout held for an operator decision is neither paid nor failed yet.
        return dto.BatchStatus.NEEDS_DECISION
    if len(batch.invoice_ids) == 1:
        payout = attempts[1]
        outcome = payout.outcome or payout.state
        if outcome == PayoutState.COMPLETED:
            return dto.BatchStatus.PAID
        if outcome == PayoutState.CANCELLED:
            return dto.BatchStatus.CANCELLED
        if outcome in TERMINAL_OUTCOMES:
            return dto.BatchStatus.FAILED
    elif all(payout.state == PayoutState.REMAINDER_RETURNED for payout in attempts.values()):
        outcomes = [payout.outcome for payout in attempts.values()]
        successes = outcomes.count(PayoutState.COMPLETED)
        if successes == len(batch.invoice_ids):
            return dto.BatchStatus.PAID
        if successes:
            return dto.BatchStatus.PARTIALLY_PAID
        if all(outcome == PayoutState.CANCELLED for outcome in outcomes):
            return dto.BatchStatus.CANCELLED
        return dto.BatchStatus.FAILED
    return dto.BatchStatus.PAYING


def _batch_dto(batch: Batch, services: ApiServices) -> dto.Batch:
    attempts = services.read_payouts.batch_attempts(batch)
    rows = [
        mapping.map_batch_row(invoice_id, attempts.get(position))
        for position, invoice_id in enumerate(batch.invoice_ids, start=1)
    ]
    replay_batch = batch.id in services.batch_payout_ids
    return dto.Batch(
        id=batch.id,
        invoice_ids=list(batch.invoice_ids),
        ceiling_usdc=format(batch.ceiling_usdc, "f"),
        approvals=[
            dto.Approval(
                approver=name,
                at=at,
                source="fystack" if replay_batch else "countersign",
                kind="custody" if replay_batch else "batch",
                ceiling_usdc=None if replay_batch else format(batch.ceiling_usdc, "f"),
            )
            for name, at in batch.approvals
        ],
        required_approvals=batch.required_approvals,
        status=_batch_status(batch, attempts),
        quote=mapping.map_quote(batch.quote),
        payout_id=rows[0].payout_id,
        rows=rows,
    )


@router.get("/batches", response_model=list[dto.Batch])
def list_batches(services: Services) -> list[dto.Batch]:
    """List batches in creation order, newest first."""
    return [_batch_dto(batch, services) for batch in services.batches.list()]


@router.post(
    "/batches",
    status_code=201,
    response_model=dto.Batch,
    responses={
        **_WRITE_ERRORS,
        **_UNAVAILABLE,
        **_PROVIDER_ERROR,
        404: {"model": dto.ErrorResponse, "description": "At least one invoice ID is unknown."},
        409: {
            "model": dto.ErrorResponse,
            "description": "At least one invoice is blocked or already has a payable batch.",
        },
        **_CEILING_ERROR,
    },
)
def create_batch(batch: dto.BatchCreate, operator: Operator, services: Services) -> dto.Batch:
    if services.create_batch is None:
        raise HTTPException(
            503, "Configure Gaian credentials, user ID and the vault to quote a batch"
        )
    try:
        created = services.create_batch(tuple(batch.invoice_ids))
    except BatchNotFound as error:
        raise HTTPException(404, str(error)) from None
    except BatchConflict as error:
        raise HTTPException(409, str(error)) from None
    except BatchLimitExceeded as error:
        raise HTTPException(422, str(error)) from None
    except (GaianError, httpx.HTTPError, ValueError):
        raise HTTPException(502, "The provider could not quote the selected invoices") from None
    return _batch_dto(created, services)


@router.get("/batches/{id}", response_model=dto.Batch, responses={404: _BATCH_ERRORS[404]})
def get_batch(id: str, services: Services) -> dto.Batch:
    batch = services.batches.get(id)
    if batch is None:
        raise HTTPException(404, "Batch not found")
    return _batch_dto(batch, services)


@router.post(
    "/batches/{id}/approve",
    response_model=dto.Batch,
    responses={**_WRITE_ERRORS, 404: _BATCH_ERRORS[404]},
)
def approve_batch(id: str, operator: Operator, services: Services) -> dto.Batch:
    try:
        batch = services.approve_batch(id, operator)
    except BatchNotFound as error:
        raise HTTPException(404, str(error)) from None
    return _batch_dto(batch, services)


@router.post(
    "/batches/{id}/payout",
    response_model=dto.PayoutStarted,
    responses={**_WRITE_ERRORS, **_UNAVAILABLE, **_BATCH_ERRORS, **_CEILING_ERROR},
)
async def start_payout(
    id: str,
    idempotency_key: Annotated[str, Header(alias="X-Idempotency-Key", min_length=1, pattern=r"\S")],
    operator: Operator,
    services: Services,
) -> dto.PayoutStarted:
    if services.schedule_payout is None:
        raise HTTPException(503, "Configure Gaian, Fystack and Stellar to start a payout")
    try:
        payout = await run_in_threadpool(services.start_payout, id, idempotency_key)
    except BatchNotFound as error:
        raise HTTPException(404, str(error)) from None
    except BatchConflict as error:
        raise HTTPException(409, str(error)) from None
    except BatchLimitExceeded as error:
        raise HTTPException(422, str(error)) from None
    services.schedule_payout(payout.id)
    return mapping.map_payout(payout)


async def _decide_payout(
    id: str,
    decision: dto.DecisionQuote,
    operator: str,
    services: ApiServices,
    action: ReapprovePayout | CancelPayout | None,
) -> dto.PayoutDecision:
    if action is None or services.schedule_payout is None:
        raise HTTPException(503, "Configure Gaian, Fystack and Stellar to resume a payout")
    try:
        payout = await run_in_threadpool(action, id, operator, decision.round, decision.quote_id)
    except KeyError:
        raise HTTPException(404, "Payout not found") from None
    except InvalidTransition as error:
        raise HTTPException(409, str(error)) from None
    except BatchLimitExceeded as error:
        raise HTTPException(422, str(error)) from None
    except PayoutConflict:
        raise HTTPException(409, "The payout changed while recording the decision") from None

    if payout.state != PayoutState.NEEDS_REAPPROVAL:
        if isinstance(services.events, PayoutDecisionJournal):
            event = current_event(payout, services.clock.now())
            votes = sum(vote.round == payout.reapproval_round for vote in payout.reapprovals)
            message = (
                f"Payout cancelled by {operator}; returning vault funds to treasury"
                if payout.state == PayoutState.CANCELLED
                else f"New price approved by {votes} operators"
            )
            await run_in_threadpool(
                services.events.resume, id, replace(event, failure_reason=message)
            )
        services.schedule_payout(id)
    return mapping.map_payout_decision(payout)


@router.post(
    "/payouts/{id}/decision",
    response_model=dto.PayoutDecision,
    responses={**_DECISION_ERRORS, **_CEILING_ERROR},
)
async def decide_payout(
    id: str, decision: dto.PayoutDecisionRequest, operator: Operator, services: Services
) -> dto.PayoutDecision:
    action = services.reapprove_payout if decision.action == "approve" else services.cancel_payout
    return await _decide_payout(id, decision, operator, services, action)


@router.post(
    "/payouts/{id}/reapprove",
    response_model=dto.PayoutDecision,
    responses={**_DECISION_ERRORS, **_CEILING_ERROR},
)
async def reapprove_payout(
    id: str, decision: dto.DecisionQuote, operator: Operator, services: Services
) -> dto.PayoutDecision:
    """Record a distinct operator's vote. A quorum resumes execution with a new quote."""
    return await _decide_payout(id, decision, operator, services, services.reapprove_payout)


@router.post("/payouts/{id}/cancel", response_model=dto.PayoutDecision, responses=_DECISION_ERRORS)
async def cancel_payout(
    id: str, decision: dto.DecisionQuote, operator: Operator, services: Services
) -> dto.PayoutDecision:
    """Cancel the payout and schedule return of the vault balance to treasury."""
    return await _decide_payout(id, decision, operator, services, services.cancel_payout)


@router.get(
    "/payouts/{id}",
    response_model=dto.PayoutSummary,
    responses={404: {"model": dto.ErrorResponse, "description": "Payout not found."}},
)
def get_payout(id: str, services: Services) -> dto.PayoutSummary:
    context = services.read_payouts.get(id)
    if context is None:
        raise HTTPException(404, "Payout not found")
    return mapping.map_payout_summary(context)


@router.get(
    "/payouts/{id}/events",
    response_class=PayoutStreamResponse,
    responses={
        200: {
            "model": dto.PayoutEvent,
            "content": {"text/event-stream": {"schema": {"type": "object"}}},
            "description": (
                "A stream of default SSE messages with one JSON PayoutEvent per data field. "
                "The stream ends at `needs_reapproval` or `remainder_returned` with a named "
                "`end` event and data `{}`. Reconnect after reapproval quorum or cancellation "
                "to receive the decision (`vault_funded` or `cancelled`) and subsequent steps."
            ),
            "headers": {"Cache-Control": {"schema": {"type": "string", "example": "no-cache"}}},
        },
        404: {
            "description": "Payout not found.",
            "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/ErrorResponse"}}
            },
        },
    },
)
def payout_events(id: str, services: Services) -> PayoutStreamResponse:
    read_at = services.clock.now()
    payout = services.payouts.get(id)
    if payout is None:
        raise HTTPException(404, "Payout not found")
    return PayoutStreamResponse(
        services.events.stream(payout.id, current_event(payout, read_at)),
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _read_passport(id: str, services: ApiServices) -> dto.Passport:
    context = services.read_payouts.get_paid(id)
    if context is None:
        raise HTTPException(404, "Completed payout passport not found")

    payout, invoice = context.payout, context.invoice
    passport = services.build_passport(
        payout,
        invoice_hash=invoice.invoice_hash,
        invoice_number=invoice.invoice_number,
        supplier_name=invoice.supplier_name,
        vop=invoice.vop,
        approvals=context.batch_approvals,
        batch_ceiling=context.batch.ceiling_usdc,
        stellar_source=services.stellar_source,
        gaian_source=services.gaian_source,
        gaian_rate=services.gaian_rates.get(payout.id),
    )
    return mapping.map_payment_passport(passport, context.returned_remainder)


_PASSPORT_NOT_FOUND = {
    404: {"model": dto.ErrorResponse, "description": "Completed payout passport not found."}
}


@router.get("/passports", response_model=list[dto.PassportSummary])
def list_passports(services: Services) -> list[dto.PassportSummary]:
    return [mapping.map_passport_summary(row) for row in services.read_payouts.list_paid()]


@router.get("/passports/{id}", response_model=dto.Passport, responses=_PASSPORT_NOT_FOUND)
def get_passport(id: str, services: Services) -> dto.Passport:
    return _read_passport(id, services)


@router.get(
    "/passports/{id}/csv",
    response_class=Response,
    responses={
        **_PASSPORT_NOT_FOUND,
        200: {
            "content": {"text/csv": {"schema": {"type": "string"}}},
            "headers": {"Content-Disposition": {"schema": {"type": "string"}}},
        },
    },
)
def get_passport_csv(id: str, services: Services) -> Response:
    passport = _read_passport(id, services)
    return Response(
        export_passports_csv([passport]),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="passport-{passport.payout_id}.csv"'
        },
    )
