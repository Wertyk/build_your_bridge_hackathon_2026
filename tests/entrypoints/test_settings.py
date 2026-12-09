import pytest

from countersign.entrypoints.settings import Settings

SECRET_NAMES = (
    "GAIAN_API_KEY",
    "GAIAN_SECRET",
    "FYSTACK_API_KEY",
    "FYSTACK_API_SECRET",
    "VAULT_SECRET",
    "ANTHROPIC_API_KEY",
    "OPERATOR_TOKEN",
)


def test_settings_read_all_secrets_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in SECRET_NAMES:
        monkeypatch.setenv(name, f"test-value-for-{name.lower()}")

    settings = Settings()

    for name in SECRET_NAMES:
        field = name.lower()
        assert getattr(settings, field).get_secret_value() == f"test-value-for-{field}"


def test_settings_allow_empty_or_missing_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in SECRET_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPERATOR_TOKEN", "")

    settings = Settings()

    assert all(getattr(settings, name.lower()) is None for name in SECRET_NAMES)
