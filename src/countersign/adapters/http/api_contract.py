"""HTTP contract for the UI, used independently of the runtime application."""

from typing import Annotated

from fastapi import APIRouter, FastAPI, Header, HTTPException, Response, status

from .dto import Batch, BatchCreate, Invoice, Passport, PayoutEvent, PayoutStarted

router = APIRouter(prefix="/api")


class PayoutStreamResponse(Response):
    media_type = "text/event-stream"


@router.get("/invoices", response_model=list[Invoice])
async def list_invoices() -> list[Invoice]:
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED)


@router.get("/invoices/{id}", response_model=Invoice)
async def get_invoice(id: str) -> Invoice:
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED)


@router.post(
    "/batches",
    status_code=status.HTTP_201_CREATED,
    response_model=Batch,
    responses={
        404: {"description": "At least one invoice ID is unknown."},
        409: {"description": "At least one invoice is blocked by payee verification."},
    },
)
async def create_batch(batch: BatchCreate) -> Batch:
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED)


@router.get("/batches/{id}", response_model=Batch)
async def get_batch(id: str) -> Batch:
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED)


@router.post("/batches/{id}/approve", response_model=Batch)
async def approve_batch(id: str) -> Batch:
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED)


@router.post("/batches/{id}/payout", response_model=PayoutStarted)
async def start_payout(
    id: str,
    idempotency_key: Annotated[str, Header(alias="X-Idempotency-Key", min_length=1)],
) -> PayoutStarted:
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED)


@router.get(
    "/payouts/{id}/events",
    response_class=PayoutStreamResponse,
    responses={
        200: {
            "model": PayoutEvent,
            "content": {"text/event-stream": {"schema": {"type": "object"}}},
            "description": "A stream of default SSE messages with one JSON PayoutEvent per data field.",
        }
    },
)
async def payout_events(id: str) -> PayoutStreamResponse:
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED)


@router.get("/passports/{id}", response_model=Passport)
async def get_passport(id: str) -> Passport:
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED)


@router.get(
    "/passports/{id}/csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
async def get_passport_csv(id: str) -> Response:
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED)


def create_contract_app() -> FastAPI:
    app = FastAPI(title="Countersign")
    app.include_router(router)
    return app
