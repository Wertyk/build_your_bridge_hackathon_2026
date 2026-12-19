from dataclasses import replace
from hashlib import sha256
from threading import RLock

from countersign.application.ports import (
    PaymentIdentityConflict,
    PayoutConflict,
    PayoutDuplicate,
    VaultBusy,
)
from countersign.domain.payout import RETRYABLE_OUTCOMES, Payout, StellarStatus
from countersign.domain.qr import QrError, parse_qr
from countersign.domain.vop.engine import SeenInvoice, find_duplicate, payment_keys


class MemoryPayoutRepository:
    def __init__(self):
        self.items: dict[str, Payout] = {}
        self.lock = RLock()
        self.requests = {}

    def get(self, payout_id):
        return self.items.get(payout_id)

    def get_by_idempotency_key(self, idempotency_key):
        return next((p for p in self.items.values() if p.idempotency_key == idempotency_key), None)

    def find_by_withdrawal_id(self, withdrawal_id):
        payouts = [
            p
            for p in self.items.values()
            if p.withdrawal_ref and p.withdrawal_ref.id == withdrawal_id
        ]
        return payouts[0] if len(payouts) == 1 else None

    def find_by_order_id(self, order_id):
        payouts = [p for p in self.items.values() if p.order and p.order.id == order_id]
        return payouts[0] if len(payouts) == 1 else None

    def list(self):
        return list(self.items.values())

    def list_for_batch(self, batch_id):
        with self.lock:
            return [payout for payout in self.items.values() if payout.batch_id == batch_id]

    def get_batch_request(self, batch_id, key):
        with self.lock:
            return self.requests.get((batch_id, key))

    def enqueue_batch(self, batch_id, key, previous, attempts, response_id):
        with self.lock:
            if (batch_id, key) in self.requests or self.list_for_batch(batch_id) != previous:
                return False
            inserted = []
            try:
                for attempt in attempts:
                    inserted.append(self.save(attempt).id)
            except PayoutConflict:
                for payout_id in inserted:
                    del self.items[payout_id]
                raise
            self.requests[batch_id, key] = response_id
            return True

    def add_standalone(self, payout):
        if payout.revision or payout.batch_id is not None:
            raise ValueError("Expected a new standalone payout")
        qr = parse_qr(payout.qr)
        keys = payment_keys(qr)
        with self.lock:
            history = []
            for existing in self.items.values():
                try:
                    prior = payment_keys(parse_qr(existing.qr))
                except QrError:
                    continue
                released = existing.outcome in RETRYABLE_OUTCOMES and (
                    existing.payment is None
                    or existing.stellar_status in {StellarStatus.FAILED, StellarStatus.EXPIRED}
                )
                if keys is not None and keys == prior and (not released or existing.active_vault):
                    raise PaymentIdentityConflict(existing.id)
                if not released and existing.batch_id is None:
                    history.append(SeenInvoice(existing.id, "", prior))
            duplicate, _ = find_duplicate(
                invoice_hash=sha256(qr.raw.encode()).hexdigest(), keys=keys, seen_invoices=history
            )
            if duplicate is not None:
                raise PayoutDuplicate(duplicate)
            return self.save(payout)

    def save(self, payout):
        with self.lock:
            current = self.get(payout.id)
            if payout.revision != (current.revision if current else 0):
                raise PayoutConflict(payout.id)
            existing = self.get_by_idempotency_key(payout.idempotency_key)
            if existing and existing.id != payout.id:
                raise PayoutConflict(payout.id)
            if current and current.idempotency_key != payout.idempotency_key:
                raise PayoutConflict(payout.id)
            if payout.active_vault and any(
                other.id != payout.id and other.active_vault == payout.active_vault
                for other in self.items.values()
            ):
                raise VaultBusy(payout.active_vault)
            saved = replace(payout, revision=payout.revision + 1)
            self.items[payout.id] = saved
            return saved
