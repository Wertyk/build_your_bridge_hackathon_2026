"""Runtime configuration supplied through the process environment."""

from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from countersign.domain.batch import DEFAULT_MAX_BATCH_USDC


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_ignore_empty=True, hide_input_in_errors=True)

    countersign_mode: Literal["live", "replay"] = "live"
    replay_snapshot: Path | None = None
    replay_speedup: float = Field(default=8, gt=0, allow_inf_nan=False)
    gaian_api_key: SecretStr | None = None
    gaian_secret: SecretStr | None = None
    gaian_webhook_secret: SecretStr | None = None
    gaian_user_id: str | None = None
    fystack_api_key: SecretStr | None = None
    fystack_api_secret: SecretStr | None = None
    fystack_webhook_public_key: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    fystack_workspace_id: str | None = None
    fystack_wallet_id: str | None = None
    stellar_network: Literal["testnet"] = "testnet"
    usdc_issuer: str | None = None
    vault_public: str | None = None
    treasury_address: str | None = None
    registry_path: Path = Path("demo/registry.json")
    db_path: Path = Path("countersign.sqlite3")
    vault_secret: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    operator_token: SecretStr | None = None
    operator_tokens: SecretStr | None = None
    max_batch_usdc: Decimal = Field(default=DEFAULT_MAX_BATCH_USDC, gt=0, allow_inf_nan=False)
    write_rate_per_minute: int = Field(default=30, gt=0)
    write_rate_per_ip_per_minute: int = Field(default=60, gt=0)
    reflector_rpc_url: str = "https://mainnet.sorobanrpc.com"
