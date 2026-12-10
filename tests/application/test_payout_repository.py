from dataclasses import replace
from threading import Lock

from countersign.application.ports import PayoutConflict, VaultBusy
from countersign.domain.payout import Payout


class MemoryPayoutRepository:
    def __init__(self):
        self.items: dict[str, Payout] = {}
        self.lock = Lock()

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
