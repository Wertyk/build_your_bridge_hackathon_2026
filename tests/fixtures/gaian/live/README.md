# Recorded Gaian sandbox responses (2026-12-10)

Recorded by Claude in the live spike (TASK-6) against `https://sandbox.gaian.network`, Stellar testnet
(`chainId 148`). Narrative and transaction links: `reports/live/m0-spike.md` in the working repository.

- `parseqr-sample.json` — full envelope `{success, requestId, data}` of `POST /api/v2/parseQr`.
- All other files hold the `data` object only, as `GaianClient` returns it.
- `create-user.json` (`POST /users` → `userId`), `get-user.json` (`GET /users/{id}` → `id`, synthetic KYC fields),
  `submit-kyc.json`, `markets.json` — synthetic payer (documentation example data,
  nationality SG). A VN national gets 403 `ERR_COUNTRY_BLOCKED` for VN payouts.
- `quote-148.json` → `order-148.json` → `verify-order.json` → `order-status.json` — one order paid by the
  payout vault. Stellar tx `f10a4a96e60d758e0c594b0b63693b98cd60231f180e0e9216b1c3815820629a`.
- Note: `verify-order.json` has `statusLabel "verified"`; `order-status.json` has 6-decimal
  `settlementAmount "2.131370"` while the order has `"2.1313699"`.
- `demo-parseqr.json` — `parseQr` (`data` only) for the three demo invoice QRs (`match`, `new_payee`,
  `details_changed`), each with the exact `qrString` sent. Generated VietQRs with synthetic sandbox accounts.
  **The sandbox resolves every account to the same holder, `TRAN MINH QUANG`**: the lookup is a real API call,
  the name is sandbox data. Demo supplier names are chosen around it.
- `limits.json` — `GET /limits/user` for the payer: 4 payments per 60 s, about 4,000 USD per transaction.

No keys, signatures or personal data. Do not edit by hand: these are records, not examples.
