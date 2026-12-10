"""Regenerate the checked-in OpenAPI contract."""

import json
from pathlib import Path

from countersign.adapters.http.api_contract import create_contract_app


def main() -> None:
    destination = Path(__file__).resolve().parents[1] / "openapi.json"
    schema = json.dumps(
        create_contract_app().openapi(), ensure_ascii=False, indent=2, sort_keys=True
    )
    destination.write_text(schema + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
