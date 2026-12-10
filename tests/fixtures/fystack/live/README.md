# Recorded Fystack sandbox responses (2026-12-10)

Recorded by Claude in the live spike (TASK-6) against `https://api.enterprise-sandbox.fystack.io/api/v1`, network
`STELLAR_TESTNET`, asset USD Coin (Stellar testnet) `e1f2a3b4-c5d6-4e7f-8a9b-0c1d2e3f4a5b`. Each file holds the `data`
object as `FystackClient` returns it. User names and the API key fingerprint are redacted.

- `wallets.json` — `GET /workspaces/{id}/wallets`: the MPC treasury `0ee555d8-…`, role `proposer`.
- `deposit-address.json` — `GET /wallets/{id}/deposit-address?asset_id=…`: treasury `GBE7V65P…SSBK`.
- `withdrawal-request.json` — `POST /wallets/{id}/request-withdrawal` (5 USDC to the payout vault): **nested**
  `{auto_approved, approval_bypassed_by_policy, withdrawal: {...}}`, status `PENDING_APPROVAL`.
- `withdrawal-status.json` — `GET /wallets/{id}/withdrawals/{id}` after approval: **flat** withdrawal object,
  `SUCCESS`, `transaction.tx_hash` `88753ad3…`, `transaction.status` `confirmed`.
- The idempotency key must be a UUID: otherwise 400 `{"message":"Idempotency key must be a valid UUID","code":2408}`.
- The proposer key cannot create wallets: `POST /wallets` → 403.

Do not edit by hand: these are records, not examples.
