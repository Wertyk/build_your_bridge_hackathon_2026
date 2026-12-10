"""Export the UI contract from the same routes used by the runtime application."""

from fastapi import FastAPI
from starlette.types import Lifespan

from .auth import OperatorTokens
from .routes import router


def create_contract_app(*, lifespan: Lifespan[FastAPI] | None = None) -> FastAPI:
    app = FastAPI(title="Countersign", lifespan=lifespan)
    app.state.operator_tokens = OperatorTokens()
    app.include_router(router)
    return app
