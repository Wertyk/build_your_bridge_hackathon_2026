---
marp: true
theme: countersign
size: 16:9
lang: en
title: Countersign
---

<!-- _class: cover -->

<h1>Countersign</h1>
<p class="lead">Verification of Payee for stablecoin-to-bank supplier payouts on Stellar</p>
<figure class="capture capture--cover">
  <img src="./deck/cover-inbox.png" alt="The inbox of the recorded run: a new payee and a matched supplier, both paid, each with the bank's name check.">
</figure>

---

<h1>The problem</h1>
<div class="columns problem-evidence">
  <div>
    <h2>$3 billion</h2>
    <p>Reported losses from business email compromise in 2025.</p>
  </div>
  <div>
    <h2>October 2025</h2>
    <p>Verification of Payee became mandatory for euro-area payment providers.</p>
  </div>
</div>
<p class="problem-gap">A stablecoin-to-bank flow that settles the QR alone skips this check.</p>
<footer class="sources">
  <a href="https://bankingjournal.aba.com/2026/04/fbi-cybercrime-losses-increased-26-in-2025/">FBI IC3 via ABA Banking Journal</a>
  <a href="https://www.lseg.com/en/insights/risk-intelligence/verification-of-payee-becomes-mandatory-new-regulatory-rules-in-eu-payments">LSEG on euro-area Verification of Payee</a>
</footer>

---

<!-- _class: signature -->

<div>
  <h1>The bank disagrees,<br>so the money does not move</h1>
  <p class="meta">Read-only replay <code>INV-2026-0441</code></p>
  <ul class="decision-facts">
    <li>The bank names <strong>TRAN MINH QUANG</strong> as the QR account holder.</li>
    <li>The QR account is missing from that supplier’s record.</li>
    <li>Countersign ignores the PDF instructions.</li>
  </ul>
</div>
<figure class="capture capture--replay">
  <img src="./deck/blocked-verdict.png" alt="The recorded verdict for INV-2026-0441: Blocked, the bank names TRAN MINH QUANG, the QR account is not on file, and the text found in the PDF is marked Ignored.">
</figure>

---

<h1>The payment path</h1>
<ol class="payment-flow">
  <li>Invoice QR</li>
  <li>Gaian <code>parseQr</code><small>Payee check</small></li>
  <li>Quorum<small>USDC ceiling</small></li>
  <li>Fystack<small>MPC treasury</small></li>
  <li>Payout vault<small>Vault-only policy</small></li>
  <li>Fresh quote<small>XDR guard<br>10 checks</small></li>
  <li>Gaian deposit<small><code>MEMO_TEXT</code></small></li>
  <li>Horizon<small>Confirmed</small></li>
  <li>Passport</li>
</ol>
<p class="return-line">Unused USDC returns from vault to treasury.</p>

---

<h1>Stellar and the sponsors</h1>
<div class="columns integration-details">
  <div>
    <h2>Stellar</h2>
    <ul class="integration-list">
      <li>Testnet via Horizon</li>
      <li>USDC from Circle’s testnet issuer</li>
      <li><code>MEMO_TEXT</code> and XDR guard</li>
      <li>Reflector FX where available</li>
    </ul>
  </div>
  <div>
    <h2>Gaian</h2>
    <p><code>parseQr</code>, quote (<code>chainId 148</code>), order, verify, status</p>
    <h2>Fystack</h2>
    <p>MPC treasury on <code>STELLAR_TESTNET</code><br>Vault-only policy and human approval</p>
  </div>
</div>

---

<!-- _class: proof -->

<h1>Proof on testnet</h1>
<p class="meta">11 Dec 2026 <code>INV-2026-0438</code></p>
<div class="proof-details">
  <dl class="ledger">
    <dt>Treasury to vault</dt>
    <dd><a href="https://stellar.expert/explorer/testnet/tx/4cee8d610bee686f013c1cb5ccdbeb2f03519fad3d966c77efd0ed68da51287b"><code>4cee8d61…da51287b</code></a></dd>
    <dt>Vault to Gaian</dt>
    <dd><a href="https://stellar.expert/explorer/testnet/tx/38b5a6ba262fe7aa93f3738f61926a307397968704a39454f521aea565df96f8"><code>38b5a6ba…65df96f8</code></a></dd>
    <dt>Remainder return</dt>
    <dd><a href="https://stellar.expert/explorer/testnet/tx/956a9a9bb1e2c1f6981d1487f35f55cfbdc21286ca530283c017637be88f3c3e"><code>956a9a9b…e88f3c3e</code></a></dd>
    <dt>Memo</dt>
    <dd><code>39602d099ccf</code></dd>
    <dt>Gaian order</dt>
    <dd><code>73fd8ebe-a811-42cc-8df6-39602d099ccf</code></dd>
  </dl>
  <figure>
    <div class="capture capture--passport">
      <img src="./deck/payment-passport.png" alt="Payment passport for INV-2026-0438 showing the recorded Gaian sandbox payout status, payee verification and approvals.">
    </div>
    <figcaption class="meta">Recorded Gaian sandbox status</figcaption>
  </figure>
</div>
<div class="red-team">
  <p><strong>20</strong> poisoned invoices</p>
  <p><strong>19</strong> blocked</p>
  <p><strong>1</strong> sent to two approvers</p>
  <p><strong>0</strong> eligible with one approval</p>
</div>

---

<h1>Live integrations and sandbox limits</h1>
<dl class="sandbox">
  <dt>Stellar</dt>
  <dd>Real USDC transfers on testnet.</dd>
  <dt>Gaian</dt>
  <dd>Live sandbox calls. QR lookup returns one fixed holder name. The sandbox simulates fiat payout.</dd>
  <dt>Fystack</dt>
  <dd>Live sandbox calls. One Fystack approver. Countersign collects the second approval when required.</dd>
  <dt>Public demo</dt>
  <dd>Read-only replay.</dd>
</dl>

---

<h1>Try it</h1>
<div class="columns closing-details">
  <div class="demo-links">
    <a class="action" href="https://countersign-vop.fly.dev/">Open the read-only demo</a>
    <p class="meta">countersign-vop.fly.dev</p>
    <p><a href="https://github.com/Wertyk/build_your_bridge_hackathon_2026">GitHub repository</a><br>MIT licensed</p>
  </div>
  <div>
    <h2>Next steps</h2>
    <ul class="next-steps">
      <li>Add a second approver in Fystack.</li>
      <li>Explore payout corridors with a Reflector rate (PHP, BRL, ARS, PEN, COP).</li>
    </ul>
  </div>
</div>
