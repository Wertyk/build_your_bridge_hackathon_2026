# Recorded Stellar testnet transactions (TASK-15, 2026-12-10)

`e2e-transactions.json` — Horizon testnet `GET /transactions/{hash}` and `/operations` for the live payout:
`treasury_to_vault` (Fystack MPC treasury → payout vault, 100 USDC), `vault_to_gaian` (vault → Gaian deposit,
95.8447980 USDC, memo text = Gaian order memo), `remainder` (vault → treasury, 4.1552020 USDC, memo `vault remainder`).
`created_at` is the ledger close time. Do not edit by hand.
