# Architecture

The backend layers run from `domain` through `application` and `adapters` to `entrypoints`. Dependencies point inward (`entrypoints` → `adapters` → `application` → `domain`).

| Layer | Responsibility |
|---|---|
| [Domain](../src/countersign/domain/payout.py) | Invoice and VietQR data, payee verification, approval and ceiling rules, payout state, XDR guard rules and passport data. Uses Python and RapidFuzz for name scoring. |
| [Application](../src/countersign/application/ports.py) | Use cases coordinate domain logic and depend on typed ports for external capabilities. |
| [Adapters](../src/countersign/adapters/http/routes.py) | Gaian, Fystack, Stellar Horizon, Reflector, invoice decoding and extraction, SQLite, FastAPI routes, webhooks, SSE and replay. The Stellar SDK decodes XDR before the domain checks its fields. |
| [Entry points](../src/countersign/entrypoints/app.py) | The FastAPI factory and CLI load settings and get their services from [the composition root](../src/countersign/bootstrap.py). |

[Import Linter](../.importlinter) checks layer direction and groups `bootstrap.py` with `entrypoints`. Its infrastructure contract forbids `domain` and `application` from importing `fastapi`, `pydantic`, `pydantic_settings`, `sqlite3`, `httpx`, `stellar_sdk`, `anthropic`, `cv2`, `pypdfium2` and `numpy`. Run `uv run lint-imports` from the repository root.

## Application ports

[The application ports](../src/countersign/application/ports.py) are `typing.Protocol` interfaces. The composition root supplies the live adapters, while replay and tests use recorded data or substitutes.

| Port | Live implementation | Replay or test implementation |
|---|---|---|
| `PayeeLookup` | `GaianOffRampGateway` calls `parseQr` | `ReplayOffRampGateway` serves recorded results |
| `SupplierRegistry` | `JsonSupplierRegistry` | `_RecordedRegistry` in recording-based replay |
| `QrDecoder` | `PdfImageQrDecoder` | Mock in [invoice intake tests](../tests/application/test_ingest_invoice.py) |
| `InvoiceFieldExtractor` | `ClaudeFieldExtractor` or `ManualFieldExtractor` | Mock in [invoice intake tests](../tests/application/test_ingest_invoice.py) |
| `InvoiceTextReader` | `PdfInvoiceTextReader` | Mock in [invoice intake tests](../tests/application/test_ingest_invoice.py) |
| `FxOracle` | `ReflectorFxOracle` | `ReplayFxOracle` with recorded responses |
| `CustodyGateway` | `FystackCustodyGateway` | `ReplayCustodyGateway` |
| `OffRampGateway` | `GaianOffRampGateway` | `ReplayOffRampGateway` |
| `LedgerGateway` | `StellarLedgerGateway` | `ReplayLedgerGateway` |
| `PayoutRepository` | `SQLitePayoutRepository` | `MemoryPayoutRepository` in [repository tests](../tests/application/test_payout_repository.py) |
| `InvoiceRepository`, `BatchRepository` | `SQLiteInvoiceRepository`, `SQLiteBatchRepository` | Mocks in [batch execution tests](../tests/application/test_execute_batch.py) |
| `ProviderEventStore` | `SQLiteProviderEventStore`, also exercised in [webhook tests](../tests/adapters/test_webhooks.py) | Snapshot replay reads the recorded effect of provider events from SQLite |
| `EventPublisher` | `PayoutDecisionJournal` for HTTP/SSE, `_ConsoleEvents` for the CLI | `ReplayEventJournal` or the `Events` list in [execution tests](../tests/application/test_payout_execution.py) |
| `Clock` | `_SystemClock` | `ReplayClock` or `FixedClock` in [execution tests](../tests/application/test_payout_execution.py) |

## Payout flow

```mermaid
flowchart TD
    invoice["Invoice PDF or image"] --> qr["Decode VietQR"]
    qr --> lookup["Gaian parseQr returns account holder"]
    lookup --> vop{"Verification of Payee"}
    vop -->|Blocked| stop["Keep invoice out of the batch"]
    vop -->|Payable| batch["Approve batch with operator quorum and USDC ceiling"]
    batch --> treasury["Fystack approves treasury withdrawal to the vault"]
    treasury --> quote{"Fresh Gaian quote within approved ceiling?"}
    quote -->|Above ceiling| reapprove["Pause for reapproval"]
    quote -->|Bank names another holder| holder["Stop before any order; return the USDC"]
    quote -->|Within ceiling| order["Gaian order with memo and unsigned XDR"]
    order --> guard{"XDR guard passes?"}
    guard -->|Rejected| refuse["Stop before signing"]
    guard -->|Passed| sign["Vault signs"]
    sign --> horizon["Horizon submission and confirmation"]
    horizon --> verify["Gaian verifies the transaction hash"]
    verify --> complete["Gaian order reports completion"]
    complete --> passport["Payment passport with rates and evidence"]
    complete --> remainder["Return unused USDC to the treasury"]
    remainder -.->|Adds return hash| passport
```

[Payout execution](../src/countersign/application/execute_payout.py) saves state between provider steps. [Passport construction](../src/countersign/application/build_passport.py) uses the completed payout. If a remainder was sent, the HTTP response includes its transaction hash.

## Frontend

React components render the state passed to them. Feature hooks such as [useApproveBatch](../web/src/features/approve/hooks/useApproveBatch.ts) and [usePayoutTimeline](../web/src/features/payout/hooks/usePayoutTimeline.ts) manage approval actions and payout updates. [DataProvider](../web/src/data/DataProvider.tsx) selects the HTTP or fixture client. Only the data layer calls `fetch` and `EventSource`. [Oxlint boundary rules](../web/.oxlintrc.json) enforce this and prevent UI components from importing the data layer directly.

## Replay

With `COUNTERSIGN_MODE=replay` and `REPLAY_SNAPSHOT` set, the app loads the [recorded run metadata](../demo/replay/testnet-run-2026-12-11.json) and copies the [paired SQLite snapshot](../demo/replay/testnet-run-2026-12-11.sqlite3) into a temporary directory. The read-only HTTP API serves the recorded invoices, approvals, payout timeline and passports. It supplies recorded FX responses, replays persisted events over SSE and rejects writes with HTTP 403. [Snapshot loading and events](../src/countersign/adapters/replay/snapshot.py) · [HTTP routes](../src/countersign/adapters/http/routes.py)
