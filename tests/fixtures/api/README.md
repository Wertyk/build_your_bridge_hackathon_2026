# Demo API fixtures

## Invoices

`invoices.json` contains three `Invoice` responses. Each uses one saved Gaian sandbox `parseQr` lookup from 2026-12-10. The fixture IDs below identify the source lookup for each response. [Gaian recording](../gaian/live/demo-parseqr.json) · [Capture notes](../gaian/live/README.md)

| Fixture ID | Invoice number | `invoices` key in the recording | VoP result |
| --- | --- | --- | --- |
| `match` | `INV-2026-0412` | `match` | `MATCH`, one approval |
| `new_payee` | `INV-2026-0418` | `new_payee` | `NEW_PAYEE`, two approvals, similarity 100 |
| `details_changed` | `INV-2026-0421` | `details_changed` | `DETAILS_CHANGED`, blocked |

The live Gaian sandbox lookups returned the same holder name, `TRAN MINH QUANG`, for all three synthetic accounts. That name appears in `vop.bankName`.

| API fields | Source |
| --- | --- |
| `vop.bankName` | Recorded Gaian `beneficiaryName`. |
| `qr.bankBin` | Public six-digit BIN from the QR and the recorded Gaian response. `VerifyPayee` checks that the two sources agree. |
| `qr.account` | Account from the recorded Gaian response, checked against the QR and masked by the HTTP mapping. |
| `vop.registeredAccounts` | Accounts for the matching supplier name in the synthetic demo registry, in registry order. Each entry shows the public BIN and a masked account. |
| `amount`, `currency` | Countersign parses the saved `qrString`. The HTTP mapping formats the amount as a string with seven fractional digits. |
| `vop.outcome`, `vop.requiredApprovals`, `vop.blocked`, `vop.similarity`, `vop.nameDiff` | Computed by `VerifyPayee` from the recorded lookup, the synthetic invoice name, and the synthetic registry. |
| `invoiceHash` | Computed from the recorded QR as SHA-256 of its UTF-8 bytes, using the same input as the CLI. |
| `id`, `invoiceNumber`, `supplierName`, `vop.invoiceName`, `receivedAt`, `injectedText` | Synthetic demo metadata. The builder checks that each `invoiceNumber` equals the QR purpose. The HTTP DTO marks the injected text `ignored: true`. |

The builder also reads two synthetic demo inputs. [Invoice metadata](../../../demo/invoices.json) · [Supplier registry](../../../demo/registry.json)

## Batch, payout events, and passport

TASK-15 ran the `match` invoice through the CLI against Fystack and Gaian sandboxes and Stellar testnet on 2026-12-10. The builder reads the saved CLI transcript, final SQLite snapshot, and provider responses. It cross-checks the invoice, order, transactions, amounts, and memo before generating the fixtures. [Capture notes](live/README.md) · [CLI transcript](live/e2e-cli-transcript.txt) · [Payout snapshot](live/e2e-payout-record.json) · [Fystack response](../fystack/live/e2e-withdrawal-status.json) · [Gaian response](../gaian/live/e2e-order-status.json) · [Horizon transactions](../stellar/live/e2e-transactions.json)

`batch-awaiting-approval.json` reconstructs the demo screen before Fystack approval. The approval time is `updated_at` on the `APPROVED` row of the saved Fystack response. The reconstruction uses the same ceiling and the later recorded payout quote from the final SQLite snapshot.

| Fixture | Recorded fields | Derived fields and demo labels |
| --- | --- | --- |
| `batch.json` | `ceilingUsdc`, `quote`, and `payoutId` come from the SQLite snapshot. Approval time comes from the Fystack response. | `requiredApprovals` comes from the Match VoP result, and `invoiceIds` links to that invoice. `batch-match` and `paid` label the completed batch in the demo. `Treasury approver (Fystack)` represents the redacted approver. |
| `batches.json` | Contains the `batch.json` snapshot. | Wraps the batch in the list returned by `GET /api/batches`. |
| `batch-awaiting-approval.json` | The same `ceilingUsdc` and `quote` as `batch.json`. | The same batch ID, invoice IDs, and required approvals, with `status` set to `awaiting_approval`, an empty `approvals` list, and a null `payoutId`. |
| `payout-events.json` | `payoutId` comes from SQLite. Step order, both status fields, `orderId`, and the payment hash come from the CLI event lines. The return hash comes from the recorded remainder transaction. The successful payout has no error message. | `at` is assigned from the recorded facts in the table below. The builder recomputes all ten `xdrChecks` on the signed vault-to-Gaian XDR, using the order terms and recorded vault policy. |
| `passport.json` | The SQLite snapshot supplies the payout ID, order ID, fiat amount and currency, and seven-place USDC settlement amount. Gaian status confirms the order and fiat fields and supplies `fx.gaianRate`. The two transaction hashes agree across the snapshot and Horizon. | `invoiceHash` is SHA-256 of the QR, and `vop` comes from the Match invoice verification. `approvals` are shared with the batch. The fixture labels the status sources, assembles `referenceLine` from the saved hashes, order, amounts, and outcome, and uses `fx.source: "none"` with null Reflector rate, spread, and timestamp for VND. |

Gaian's status response displays `95.844798` USDC. The recorded order supplies the exact settlement string `95.8447980`. The builder checks the status amount at six decimal places and preserves seven places for the API.

The CLI event lines provide sequence and status. The demo timeline keeps the `gaian_verified` event at `processing` and omits the preceding `gaian_verified` event still at `awaiting_deposit`. On `remainder_returned`, `txHash` is `1900b4eb…`, the vault-to-treasury return recorded in Horizon and in the final CLI summary.

The recordings lack exact timestamps for the internal steps. Each event uses the nearest recorded fact below. Horizon's `created_at` is the ledger close time.

| Step | Source of `at` |
| --- | --- |
| `withdrawal_requested` | SQLite `withdrawal_started_at` |
| `vault_funded` | Horizon `treasury_to_vault.created_at` |
| `quoted`, `ordered` | Gaian order `createdAt` |
| `xdr_verified`, `signed`, both `submitted` events | Horizon `vault_to_gaian.created_at` |
| `gaian_verified` at `processing`, `completed` | Gaian order `updatedAt` |
| `remainder_returned` | Horizon `remainder.created_at` |

Regenerate all six JSON files from `countersign/` with `uv run --no-sync --offline python scripts/build_api_fixtures.py`. Pass `--output-dir` to generate them in a separate directory, or `--output` to write the invoice fixture alone. Tests validate the responses against their DTOs, compare them with the recordings, and compare the regenerated JSON byte for byte.
