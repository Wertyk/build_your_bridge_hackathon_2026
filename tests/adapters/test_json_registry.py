import json
from pathlib import Path

import pytest

from countersign.adapters.registry.json_registry import JsonSupplierRegistry
from countersign.domain.vop import BankDetails, Supplier


def test_registry_preserves_account_as_string(tmp_path):
    file = tmp_path / "suppliers.json"
    file.write_text(
        json.dumps(
            {
                "suppliers": [
                    {
                        "name": "Maviren Portafeli",
                        "accounts": [
                            {"bank_bin": "970407", "account_number": "00123456"},
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    assert JsonSupplierRegistry(file).list_suppliers() == (
        Supplier("Maviren Portafeli", (BankDetails("970407", "00123456"),)),
    )


def test_invalid_registry_does_not_expose_values(tmp_path):
    file = tmp_path / "suppliers.json"
    file.write_text('{"suppliers": [{"name": "private-synthetic-value", "accounts": [123]}]}')

    with pytest.raises(ValueError) as error:
        JsonSupplierRegistry(file)
    assert "private-synthetic-value" not in str(error.value)


def test_demo_registry_contains_three_synthetic_suppliers():
    path = Path(__file__).parents[2] / "demo" / "registry.json"
    assert json.loads(path.read_text(encoding="utf-8"))["synthetic"] is True
    assert len(JsonSupplierRegistry(path).list_suppliers()) == 3
