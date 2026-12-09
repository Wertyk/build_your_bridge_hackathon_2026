"""Secrets supplied through the process environment."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_ignore_empty=True)

    gaian_api_key: SecretStr | None = None
    gaian_secret: SecretStr | None = None
    fystack_api_key: SecretStr | None = None
    fystack_api_secret: SecretStr | None = None
    vault_secret: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    operator_token: SecretStr | None = None
