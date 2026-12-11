import io
import logging

import pytest
from uvicorn.logging import AccessFormatter

from countersign.bootstrap import build_app, build_cli_services
from countersign.entrypoints.settings import Settings


@pytest.mark.parametrize("build", [build_app, build_cli_services])
def test_log_handlers_mask_credentials_seeds_and_full_account_numbers(build):
    prefix = build.__name__
    operator_a = f"{prefix}-operator-alice"
    operator_b = f"{prefix}-operator-bob"
    secret_fields = (
        "gaian_api_key",
        "gaian_secret",
        "gaian_webhook_secret",
        "fystack_api_key",
        "fystack_api_secret",
        "vault_secret",
        "operator_token",
        "anthropic_api_key",
    )
    settings = Settings(
        operator_tokens=f"Alice:{operator_a}, Bob: {operator_b}",
        **{field: f"{prefix}-{field}-sample" for field in secret_fields},
    )
    build(settings)
    seed = "S" + "B" * 55
    credentials = [
        value.get_secret_value()
        for value in vars(settings).values()
        if hasattr(value, "get_secret_value")
    ] + [operator_a, operator_b, "unknown-bearer", seed]
    account = "123456789012"
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    root = logging.getLogger()
    provider = logging.getLogger("test.provider")
    root.addHandler(handler)
    try:
        root.warning("account %s, credentials %s", account, credentials[:-2])
        try:
            raise RuntimeError(f"auth Bearer unknown-bearer and seed {seed}")
        except RuntimeError:
            provider.exception("provider diagnostics for %s", account)
    finally:
        root.removeHandler(handler)

    written = output.getvalue()
    assert all(value not in written for value in [*credentials, account])
    assert "account ********9012" in written
    assert "RuntimeError: auth Bearer" in written


def test_redaction_preserves_the_uvicorn_access_formatter(monkeypatch):
    build_app(Settings())
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(AccessFormatter("%(request_line)s %(status_code)s", use_colors=False))
    logger = logging.getLogger("uvicorn.access")
    monkeypatch.setattr(logger, "handlers", [handler])
    monkeypatch.setattr(logger, "level", logging.INFO)
    monkeypatch.setattr(logger, "propagate", False)
    logger.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1", "GET", "/api/1234567890", "1.1", 200)
    assert output.getvalue() == "GET /api/******7890 HTTP/1.1 200 OK\n"
