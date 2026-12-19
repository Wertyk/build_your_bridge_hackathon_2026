# Countersign

Verification of Payee for stablecoin-to-bank supplier payouts on Stellar.

![Countersign: a payout blocked because the bank names a different account holder](docs/media/countersign-demo.gif)

- Live demo · [Landing](https://countersign-vop.fly.dev/) · [Read-only replay](https://countersign-vop.fly.dev/app/)
- [Demo video (2:54)](https://youtu.be/HSEW3YZLIQw)
- [Pitch deck (PDF, 8 slides)](docs/deck.pdf)
- [Leer en español](README.es.md)

## The problem

Business email compromise accounted for $3 billion in reported losses in 2025, according to FBI IC3 figures. [ABA Banking Journal](https://bankingjournal.aba.com/2026/04/fbi-cybercrime-losses-increased-26-in-2025/)

Verification of Payee has been mandatory for payment service providers in the euro area since October 2025: before a SEPA credit transfer, they confirm the payee's name against the account. The UK equivalent, Confirmation of Payee, reports a match, close match or no match. [LSEG on the euro-area requirement](https://www.lseg.com/en/insights/risk-intelligence/verification-of-payee-becomes-mandatory-new-regulatory-rules-in-eu-payments) · [Wise on Confirmation of Payee](https://wise.com/help/articles/2978084/what-is-confirmation-of-payee-uk)

A stablecoin-to-bank payout flow that simply settles an invoice's QR leaves that name check out. An attacker who replaces the QR can redirect the bank payout to an account they control.

## What it does

1. **Inbox.** Decode the invoice's bank QR, look up the account holder with Gaian `parseQr`, and show the name and account checks against the supplier registry.
2. **Blocked invoice.** Open a recorded invoice whose QR points to a different account holder. Countersign blocks it as **Details changed** and shows the payment instruction found in the PDF as ignored. The account and the amount come only from the QR, and the holder's name only from the bank through Gaian; invoice text never changes where money goes.
3. **Batch approval.** Collect distinct operator approvals. The batch takes the highest approval requirement among its invoices. Each row's ceiling is its indicative quote plus 2%, rounded up to Stellar's seven decimal places. The total ceiling defaults to a maximum of 250 USDC (`MAX_BATCH_USDC`). [Batch approval rules](src/countersign/domain/batch.py) · [Ceiling calculation](src/countersign/domain/payout.py)
4. **Payout timeline.** Follow the Fystack withdrawal to the vault, the fresh quote and ceiling check, the XDR guard, Stellar confirmation and Gaian's separate payout status. If the fresh quote names a different account holder than the check did, the payout stops before any order and the vault returns the USDC to the treasury.
5. **Payment passport.** Open the invoice hash, verification outcome, approvals, Stellar transactions, Gaian order, fiat amount and rates. Export this record as CSV. [Passport builder](src/countersign/application/build_passport.py) · [CSV export](src/countersign/adapters/http/passport_csv.py)

For a registered supplier, the bank and account pair must be on file before name scoring. Scores compare normalized names. An unregistered supplier reaches **New payee** only if the names score at least 80. [VoP engine and approval rules](src/countersign/domain/vop/engine.py)

| Outcome | Rule | Countersign approvals |
|---|---|---|
| Match | Registered account, score ≥92 | 1 |
| Close | Registered account, score ≥80 and <92 | 2 |
| New payee | Unregistered supplier, score ≥80 | 2 |
| No match | Name check fails | Blocked |
| Details changed | Registered supplier's bank and account pair differs from the registry | Blocked |
| Duplicate invoice | Same invoice hash or canonical payment identity | Blocked |
| Possible duplicate | An otherwise payable invoice shares the bank account and amount of an earlier invoice or command-line payout, with a changed payment purpose | 2 |

## How it uses Stellar

- **Network and asset.** The Fystack MPC treasury uses `STELLAR_TESTNET`. Countersign uses the Stellar testnet passphrase and Horizon testnet. `USDC_ISSUER` selects the issuer. The recorded runs used Circle's testnet issuer `GBBD47IF6LWK7P7MDEVSCWR7DPUWV3NY3DTQEVFL4NAT4AQH3ZLLFLA5`. [Rail setup](src/countersign/bootstrap.py) · [Fystack asset selection](src/countersign/adapters/fystack/gateway.py)
- **Vault and memo.** The treasury funds the payout vault through Fystack. The withdrawal request has no Stellar memo field. Gaian uses a shared deposit address and matches deposits by `MEMO_TEXT`, so the vault signs Gaian's memo-bearing transaction. The memo comes from the order response and is the tail of the order ID in the recorded runs. [Withdrawal request](src/countersign/adapters/fystack/client.py) · [Gaian order adapter](src/countersign/adapters/gaian/gateway.py)
- **XDR guard.** Before signing, Countersign checks all ten fields or constraints below. The Stellar adapter decodes the envelope with the testnet passphrase and repeats the guard at signing. [Guard rules](src/countersign/domain/xdr_guard.py) · [Envelope decoding and signing](src/countersign/adapters/stellar/envelope.py)
- **Submission and return.** The ledger adapter submits the signed XDR to Horizon and checks the transaction by hash. Countersign confirms it before associating the hash with the Gaian order. After completion, the vault sends any unused USDC back to the treasury. [Horizon adapter](src/countersign/adapters/stellar/gateway.py) · [Payout execution](src/countersign/application/execute_payout.py)
- **Gaian settlement rail.** Quotes use `chainId` **148** (Stellar, USDC only). The adapter checks the chain and settlement currency in the provider response. [Gaian settlement checks](src/countersign/adapters/gaian/gateway.py)
- **Reflector FX.** The oracle adapter reads contract `CBKGPWGKSKZF52CFHMTRR23TBWTPMRDIYZ4O2P5VS65BMHYH4DXMCJZC` on Stellar mainnet via Soroban RPC `simulateTransaction`. Reflector has no VND price. For VND, the passport shows the Gaian rate and the effective rate (fiat amount divided by USDC settled). [Contract configuration](src/countersign/bootstrap.py) · [Reflector adapter](src/countersign/adapters/reflector/__init__.py) · [Recorded oracle results](demo/replay/testnet-run-2026-12-11.json)

| XDR check | Required value |
|---|---|
| Network | Configured Stellar testnet passphrase |
| Operation count | Exactly one operation |
| Operation type | Payment |
| Source | Both the transaction source and effective operation source are the vault |
| Destination | Deposit address from the Gaian order |
| Asset | USDC with the configured issuer |
| Amount | Finite, positive and equal to the order's `settlementAmount` |
| Memo type | `MEMO_TEXT` |
| Memo value | Nonempty memo from the order |
| Time bounds | Present and ordered, with a nonnegative start and a positive end at or before the order expiry |

## How it uses the sponsor APIs

| Sponsor | Integration |
|---|---|
| Gaian | The client supports user creation and KYC submission, exercised with synthetic sandbox data. The payout path calls `parseQr`, `quote`, order creation, order verification and order status. Requests are HMAC-signed and the HTTP adapter verifies HMAC on status webhooks. [Gaian client](src/countersign/adapters/gaian/client.py) · [Request signing](src/countersign/adapters/gaian/signing.py) · [Webhook handler](src/countersign/adapters/http/webhooks.py) |
| Fystack | The sandbox MPC treasury is on `STELLAR_TESTNET`. Countersign requests and tracks withdrawals to the payout vault. The workspace policy denies other destinations, and a human approves each permitted withdrawal. Requests are HMAC-signed and the HTTP adapter verifies Ed25519 webhook signatures. [Fystack client](src/countersign/adapters/fystack/client.py) · [Custody adapter](src/countersign/adapters/fystack/gateway.py) · [Request signing](src/countersign/adapters/fystack/signing.py) · [Webhook handler](src/countersign/adapters/http/webhooks.py) |

## Real testnet runs

The UI run used Fly.io. The earlier CLI run used the same Stellar testnet rail before the vault-only workspace policy was activated. Each hash links to Stellar Expert. USDC moved on testnet and Gaian marked the orders completed in its sandbox.

| Run and invoice | Treasury → vault | Vault → Gaian | Vault → treasury | Gaian order | Settlement |
|---|---|---|---|---|---|
| 11 Dec 2026 · Fly UI · INV-2026-0438 | [4cee8d61…da51287b](https://stellar.expert/explorer/testnet/tx/4cee8d610bee686f013c1cb5ccdbeb2f03519fad3d966c77efd0ed68da51287b) | [38b5a6ba…65df96f8](https://stellar.expert/explorer/testnet/tx/38b5a6ba262fe7aa93f3738f61926a307397968704a39454f521aea565df96f8) · memo `39602d099ccf` | [956a9a9b…e88f3c3e](https://stellar.expert/explorer/testnet/tx/956a9a9bb1e2c1f6981d1487f35f55cfbdc21286ca530283c017637be88f3c3e) · 0.2983918 USDC | `73fd8ebe-a811-42cc-8df6-39602d099ccf` | 14.9195893 USDC for 380,000 VND |
| 11 Dec 2026 · Fly UI · INV-2026-0431 | [ee3dda11…88524ebd](https://stellar.expert/explorer/testnet/tx/ee3dda11a94b5b8891cddd00fab843c17a4dae6f0697276e3406e3ee88524ebd) | [abb61d4a…9d2b74d4](https://stellar.expert/explorer/testnet/tx/abb61d4ad0196627a1dbe74228034838bd465497dedceabc58d7c77f9d2b74d4) · memo `5e0b612beabe` | [cc03214a…c246cadf](https://stellar.expert/explorer/testnet/tx/cc03214ab32275d6d895e8e6870adf6a5542ee8b99b86956f1507e48c246cadf) · 0.3526449 USDC | `bd080efd-55bd-44ed-ae4f-5e0b612beabe` | 17.6322419 USDC for 450,000 VND |
| 10 Dec 2026 · CLI · INV-2026-0412 | [0fe88efa…600622e0](https://stellar.expert/explorer/testnet/tx/0fe88efa5099b09488c15f15f8dbc3f7552da27ef87be55d736e1a3e600622e0) | [af2fc93e…23e21dd7](https://stellar.expert/explorer/testnet/tx/af2fc93ee582bfbbc429210f26a2f68c53243225f7f39f2a3ce3523b23e21dd7) · memo `c911b329aac6` | [1900b4eb…c7fbc5ae](https://stellar.expert/explorer/testnet/tx/1900b4ebbb2c39c3ddb8523ad55760823d2f90fe2a376a20d85eecc2c7fbc5ae) · 4.1552020 USDC | `b0ba08d6-1c79-489c-a837-c911b329aac6` | 95.8447980 USDC for 2,450,000 VND |

## What is real and what is sandbox

| Area | Observed behavior and limits |
|---|---|
| Stellar | Horizon confirmed the testnet transactions above. The XDR guard checked the Gaian payment envelope before the vault signed it. |
| Fystack | The sandbox MPC treasury used a live workspace policy. A withdrawal request to a different address returned HTTP 403. The sandbox workspace had one human approver. Any second approval required by VoP is collected in Countersign. |
| Gaian | The run made live sandbox calls for QR lookup, quotes, orders, verification and order status. KYC data was synthetic, QR lookup returned the same holder name for every QR, and the sandbox simulated the fiat leg without moving VND. |
| Defensive test | With live Gaian sandbox lookup, 19 of 20 synthetic poisoned invoices were blocked and one was escalated to two approvers. Zero were eligible to pay with a single approval. |
| Public demo | The read-only replay serves the 11 Dec 2026 run. It shows synthetic suppliers and invoices, recorded approvals by Alice and Bob, and no live quotes. |
| Invoice extraction | `ANTHROPIC_API_KEY` enables descriptive field extraction. Without it, operators enter those fields manually. PDF instruction detection uses a text-layer keyword rule. [Extractor configuration](src/countersign/adapters/llm/factory.py) · [PDF instruction rule](src/countersign/domain/invoice_text.py) |
| Rates | The recorded VND payouts show the Gaian rate and effective rate. The Reflector recording has no VND price. |

## Run it

From the root of a clean clone, with Python 3.12 and uv, plus Node.js 24 and npm, install the locked dependencies and build the web app.

```sh
uv sync
cd web && npm ci && npm run build && cd ..
```

### Replay

The bundled snapshot runs without provider credentials.

```sh
COUNTERSIGN_MODE=replay REPLAY_SNAPSHOT=demo/replay/testnet-run-2026-12-11.json DB_PATH=./countersign.sqlite3 uv run uvicorn --factory countersign.entrypoints.app:create_app --port 8000
```

Open [the landing page](http://localhost:8000/) or [the replay app](http://localhost:8000/app/).

### Tests

```sh
uv run pytest -q
uv run lint-imports
cd web && npm test
```

### Live mode on testnet

Run `cp .env.example .env` in a fresh clone and fill in the settings below. Use a Gaian sandbox user with approved KYC, a Fystack sandbox treasury on testnet, and a funded Stellar testnet vault with the USDC trustline. Configure the Fystack workspace policy to allow withdrawals only to that vault. [Environment template](.env.example) · [Settings](src/countersign/entrypoints/settings.py)

| Purpose | Variables |
|---|---|
| Mode and network | `COUNTERSIGN_MODE` (live by default), `STELLAR_NETWORK` (testnet) |
| Gaian | `GAIAN_API_KEY`, `GAIAN_SECRET`, `GAIAN_USER_ID` |
| Fystack | `FYSTACK_API_KEY`, `FYSTACK_API_SECRET`, `FYSTACK_WALLET_ID`. The template also lists `FYSTACK_WORKSPACE_ID` for workspace setup. |
| Stellar | `USDC_ISSUER`, `VAULT_PUBLIC`, `VAULT_SECRET`, `TREASURY_ADDRESS` |
| HTTP operator approvals | `OPERATOR_TOKENS`, a comma-separated list of `name:token` pairs with distinct names and tokens for operators. |
| Optional webhooks and extraction | `GAIAN_WEBHOOK_SECRET`, `FYSTACK_WEBHOOK_PUBLIC_KEY`, `ANTHROPIC_API_KEY` |
| Optional paths and batch limit | `REGISTRY_PATH`, `DB_PATH`, `MAX_BATCH_USDC` |

Export the settings in your shell and launch the server in live mode.

```sh
set -a
. ./.env
set +a
COUNTERSIGN_MODE=live uv run uvicorn --factory countersign.entrypoints.app:create_app --port 8000
```

With the same exported settings, the CLI dry run accepts a raw VietQR payload or a file containing it. Save the payload to `qr.txt` and set `SUPPLIER_NAME` and `CEILING_USDC` for that invoice. The command calls Gaian for payee verification and stops after printing the payout plan. [CLI options](src/countersign/entrypoints/cli.py)

```sh
COUNTERSIGN_MODE=live uv run countersign pay --dry-run @qr.txt --supplier-name "$SUPPLIER_NAME" --ceiling-usdc "$CEILING_USDC"
```

### Docker replay

```sh
docker build -t countersign .
docker run --rm -p 8000:8080 -e COUNTERSIGN_MODE=replay \
  -e REPLAY_SNAPSHOT=demo/replay/testnet-run-2026-12-11.json countersign
```

## Architecture

The Python domain holds verification and payment rules. Application use cases call ports defined with `typing.Protocol`. Adapters connect those ports to providers and storage. The composition root supplies live or replay services to the HTTP and CLI entry points. React renders the state supplied by feature hooks, which get data through the API client. [Architecture and payout flow](docs/architecture.md)

## Limitations

Live mode targets Stellar testnet and sponsor sandboxes. The payout vault signs with a dedicated Stellar key. Human custody approval and provider processing are asynchronous. When a fresh quote exceeds the approved ceiling, a batch payout pauses for reapproval. A payout started from the command line is cancelled, and the vault returns the USDC to the treasury. If the outcome of a Fystack withdrawal or a Stellar submission stays unknown, the vault stays reserved until it is reconciled, so that nothing is paid twice. The replay shows recorded decisions without a quote countdown. Images and scanned PDFs without a text layer have no PDF text annotations.

## AI-assisted development

Countersign was built during the hackathon with AI coding assistants.
Claude (Anthropic) planned the work, reviewed every change, set the UI direction and ran the live testnet runs.
OpenAI Codex implemented tasks under that review.
A separate model run reviewed each milestone, and its blocking findings were fixed before the milestone closed.

## Licenses

Countersign is [MIT licensed](LICENSE). The packages below are listed with their installed license metadata. The runtime package set has no GPL dependency. It uses RapidFuzz and omits Unidecode.

| Main dependencies | License |
|---|---|
| FastAPI, Pydantic, pydantic-settings, RapidFuzz, Typer | MIT |
| HTTPX, Uvicorn | BSD-3-Clause |
| Anthropic SDK, stellar-sdk, PyNaCl | Apache-2.0 |
| OpenCV (opencv-python-headless) | Apache-2.0. The wheel ships third-party notices, including LGPL-2.1 for FFmpeg. |
| pypdfium2 | BSD-3-Clause and Apache-2.0, with separate bundled notices |
| React, React DOM, Base UI, Tailwind CSS, shadcn, cn, tw-animate-css | MIT |
| class-variance-authority | Apache-2.0 |
| Lucide React | ISC |

Archivo, Public Sans and JetBrains Mono use the SIL Open Font License 1.1. The landing bundles their font files with [Archivo](landing/fonts/LICENSE-archivo.txt), [Public Sans](landing/fonts/LICENSE-public-sans.txt) and [JetBrains Mono](landing/fonts/LICENSE-jetbrains-mono.txt) license texts. The web app imports the same families from Fontsource Variable packages. [Web font imports](web/src/index.css) · [Web dependencies](web/package.json)
