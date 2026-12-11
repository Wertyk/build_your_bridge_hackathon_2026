"""Bundle the recorded testnet payout and synthetic demo invoices for offline use."""

import argparse
import json
from decimal import DecimalException
from pathlib import Path

from stellar_sdk.exceptions import SdkError

from countersign.adapters.replay.fx import recorded_fx_results
from countersign.adapters.replay.recording import ReplayRecording

PROJECT = Path(__file__).resolve().parents[1]
OUTPUT = Path("demo/replay/testnet-run-2026-12-10.json")


def build_recording(project: Path) -> dict:
    fixtures = project / "tests/fixtures"

    def read(path: Path) -> dict:
        return json.loads(path.read_bytes())

    withdrawal = read(fixtures / "fystack/live/e2e-withdrawal-status.json")
    # Keep only the withdrawal and approvals evidence used by the demo.
    withdrawal_data = {
        key: withdrawal[key]
        for key in ("id", "status", "amount", "recipient_address", "approval_threshold")
    }
    withdrawal_data["transaction"] = {
        key: withdrawal["transaction"][key]
        for key in ("status", "tx_hash", "amount", "from_address", "to_address")
    }
    withdrawal_data["withdrawal_approvals"] = [
        {key: row[key] for key in ("status", "withdrawal_id", "updated_at")}
        for row in withdrawal["withdrawal_approvals"]
    ]
    return {
        "invoices": read(project / "demo/invoices.json"),
        "registry": read(project / "demo/registry.json"),
        "payees": read(fixtures / "gaian/live/demo-parseqr.json"),
        "payout": read(fixtures / "api/live/e2e-payout-record.json"),
        "transcript": (fixtures / "api/live/e2e-cli-transcript.txt").read_text(encoding="utf-8"),
        "gaian_status": read(fixtures / "gaian/live/e2e-order-status.json"),
        "withdrawal": withdrawal_data,
        "horizon": read(fixtures / "stellar/live/e2e-transactions.json"),
        "reflector": recorded_fx_results(read(fixtures / "reflector/live/simulate.json")),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=PROJECT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output or args.project / OUTPUT
    try:
        data = build_recording(args.project)
        recording = ReplayRecording.from_data(output.stem, data)
        paid_at = recording.evidence.final.paid_at
        assert paid_at is not None
        data["payout"]["paid_at"] = paid_at.isoformat()
    except (
        OSError,
        EOFError,
        KeyError,
        TypeError,
        ValueError,
        DecimalException,
        SdkError,
    ) as error:
        parser.exit(1, f"Cannot build replay recording: {error}\n")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
