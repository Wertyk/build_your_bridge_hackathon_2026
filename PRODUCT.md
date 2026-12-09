# Product

<!-- impeccable:product-schema 1 -->

> Filled from the hackathon brief and the team's research on 2026-12-09, as the participant instructed
> ("fill PRODUCT.md from the brief"); no separate interview. Sources are noted in brackets:
> [brief] = Build Your Bridge track text on Stellar Passport, [research] = docs/source research report,
> [participant] = the participant's answers on 2026-12-09, [live] = our own testnet/sandbox runs.

## Platform

web

## Stack

Backend: Python 3.12, FastAPI, SQLite. Frontend: React + Tailwind v4 + shadcn/ui (Vite). Landing: standalone
HTML/CSS. Hosted on Fly.io. [participant]

## Product in one sentence

Countersign checks that the bank account behind a supplier's payment QR really belongs to that supplier before
a stablecoin treasury pays it out in local currency.

## Users

- **Primary:** the treasurer of a small company that holds USDC and pays suppliers and contractors in Vietnam
  and the Philippines (and other Gaian markets: BR, AR, PE, TH, ID, CO). Job: approve and send supplier payouts
  without paying a fraudster. [research]
- **Second approver:** a colleague who co-signs a batch when the payee is new or the name only partly matches.
  [research]
- **Bookkeeper:** reads the payment passport and exports CSV. [research]
- **Judges** of the hackathon evaluate the product through a public read-only demo. [brief]

## Product Purpose

Business Email Compromise cost $3 billion in 2025 (FBI IC3) [research]. A fraudster sends an invoice from a known
supplier with a QR code that points to the fraudster's account. In the euro area, Verification of Payee is
mandatory since 9 October 2025 [research]; stablecoin-to-bank payouts have no such check. Countersign adds it:
the bank's own account-holder name (returned by Gaian `parseQr`) is compared with the supplier registry before any
money moves. Success: a payout reaches the right supplier, and a swapped account is blocked before funds leave
the treasury.

## Positioning

The check uses the name the **bank** reports for the account, not the name written on the invoice, and runs
before custody releases funds. Custody approval (Fystack MPC quorum) can only send to a single payout vault, and
the vault signs a Gaian transaction only after every field of the XDR matches the order.

## Operating Context

- Treasury: USDC in a Fystack MPC wallet on Stellar; withdrawals need a quorum. [research]
- Payout: Gaian v2 pays a local bank QR (VietQR, QR Ph) from USDC on Stellar (`chainId 148`); orders are matched
  by MEMO_TEXT; a quote lives 120 s. [research]
- Fair-rate check: Reflector FX oracle on Stellar for PHP, BRL, ARS, PEN, COP; no oracle for VND, THB, IDR. [research]
- Work happens at a desk on a laptop or desktop. [participant]

## Demo Scenario (for judges, 5 steps)

1. **Inbox:** three supplier invoices with QR codes arrive; each shows its verification outcome
   (Match, New payee, Details changed).
2. **Main step:** the invoice whose QR was swapped is blocked — the bank says the account belongs to someone
   else, and text injected into the PDF is shown as ignored.
3. **Approve the batch:** Fystack quorum, the 120 s quote countdown and the USDC ceiling.
4. **Payout timeline:** treasury → vault, XDR guard checks, Horizon, Gaian verify → completed, with separate
   Stellar and Gaian statuses.
5. **Payment passport:** transaction hashes linked to stellar.expert, approvers, the Gaian order, the rate
   against Reflector, CSV export.

## Capabilities and Constraints

- Outcomes: Match, Close, No match, New payee, Details changed, Duplicate invoice. Match needs one approval;
  Close and New payee need two; No match, Details changed and Duplicate are blocked.
- Payment address and amount come only from QR bytes, the Gaian response and policy — never from invoice text
  or an LLM.
- Runs on Stellar testnet and partner sandboxes during the hackathon; what is real and what is replayed is shown
  on screen. [brief, live]
- Undecided: whether Gaian sandbox completes orders on Stellar testnet end to end (go/no-go on 11.12).

## Brand Commitments

- Name: Countersign. Own brand; sponsor brands (Fystack, Gaian) are not used as the base. [participant]
- Voice: businesslike — a treasury tool, trust over spectacle. [participant]
- Visual reference named by the participant: Ramp Bill Pay. [participant]
- Primary language: English (judges from LatAm, Türkiye, APAC); short Spanish README. [research]

## Evidence on Hand

- Fystack sandbox lists `STELLAR_TESTNET` (chain 1002) and Circle testnet USDC. [live, reports/live/m0-spike.md]
- Payout vault on Stellar testnet with a USDC trustline. [live, reports/live/m0-spike.md]
- No customers, testimonials, pilots, metrics or press exist. Do not invent them.

## Product Principles

1. The bank's word beats the invoice's word.
2. Money moves only after every check passes; a blocked payout explains why in one line.
3. Every claim on screen links to its source: a transaction, an API response or a cited fact.
4. Real versus replayed is always visible.
5. Two people for anything unusual; one click for the routine.
