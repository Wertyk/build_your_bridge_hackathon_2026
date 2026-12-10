"""Load a read-only supplier registry from JSON."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from countersign.domain.vop import Supplier


class _RegistryFile(BaseModel):
    model_config = ConfigDict(strict=True)

    suppliers: tuple[Supplier, ...]


class JsonSupplierRegistry:
    def __init__(self, path: str | Path) -> None:
        try:
            self._suppliers = _RegistryFile.model_validate_json(Path(path).read_bytes()).suppliers
        except (OSError, ValidationError):
            raise ValueError(
                "REGISTRY_PATH must point to a readable supplier registry JSON file"
            ) from None

    def list_suppliers(self) -> tuple[Supplier, ...]:
        return self._suppliers
