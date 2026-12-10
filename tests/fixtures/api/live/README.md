# Live run records (TASK-15, 2026-12-10)

`countersign pay` on Stellar testnet with Gaian sandbox and Fystack sandbox; report: `reports/live/m1-e2e.md` in
the working repository. Nothing here was replayed.

- `e2e-payout-record.json` — the payout row the CLI stored in SQLite after the last run (`state` `remainder_returned`,
  `outcome` `completed`): quote, order, signed payment and remainder XDR with their hashes, withdrawal reference.
  The repository keeps only the final state, not an event log.
- `e2e-cli-transcript.txt` — CLI output: the swapped-account invoice blocked at VoP (exit 1), then three runs of the
  Match invoice (request withdrawal → after Fystack approval → after Gaian settlement).

Related records: `../../gaian/live/e2e-order-status.json` (order `completed`, `createdAt`/`updatedAt`),
`../../fystack/live/e2e-withdrawal-status.json` (withdrawal `SUCCESS`, approval time; user names redacted),
`../../stellar/live/e2e-transactions.json` (Horizon: ledger, close time, memo and operations of all three transactions).
Do not edit by hand.
