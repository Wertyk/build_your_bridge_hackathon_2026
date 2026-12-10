# Recorded Reflector FX responses (2026-12-10)

`simulate.json` — Soroban RPC `simulateTransaction` against the Reflector FX oracle on **Stellar mainnet**
(`CBKGPWGKSKZF52CFHMTRR23TBWTPMRDIYZ4O2P5VS65BMHYH4DXMCJZC`, RPC `https://mainnet.sorobanrpc.com`), recorded by Claude.
Read-only: simulation spends nothing and needs no funded account (the source is a fixed unfunded public key).

- `calls.decimals` → 14; `calls.base` → `Other("USD")`: prices are USD per unit of the currency, scaled by 10^14.
- `calls.lastprice-<CUR>` → `{price, timestamp}` (Unix seconds) for PHP, BRL, ARS, PEN, COP; `None` (`Option::None`) for
  VND, THB, IDR — the oracle has no rate for them.
- Each call keeps the exact JSON-RPC `request` (with the transaction XDR) and `response`.

Do not edit by hand.
