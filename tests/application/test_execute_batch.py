from unittest.mock import Mock

import pytest
from test_payout_execution import NOW, RAIL, RECIPIENT, D, FixedClock, Gateways
from test_payout_repository import MemoryPayoutRepository

from countersign.application.approve_batch import ApproveBatch
from countersign.application.cancel_payout import CancelPayout
from countersign.application.execute_batch import ExecuteBatch, latest_attempts
from countersign.application.execute_payout import ExecutePayout
from countersign.application.ports import BatchRepository, EventPublisher, InvoiceRepository
from countersign.application.reapprove_payout import ReapprovePayout
from countersign.application.start_payout import StartPayout
from countersign.domain.batch import Batch, BatchConflict, BatchLimitExceeded, InvoiceRecord
from countersign.domain.payout import GaianStatus, OrderRejected, OrderStatus, PayoutState, Quote
from countersign.domain.vop import Supplier, verify_payee


class BatchGateways(Gateways):
    def __init__(self, clock, payouts):
        super().__init__(clock)
        self.payouts = payouts
        self.started = []
        self.reject_position = None

    def request_withdrawal(self, amount, destination, idempotency_key):
        assert self.balance == 0
        active = [p for p in self.payouts.list() if p.active_vault]
        assert len(active) == 1
        assert active[0].idempotency_key == idempotency_key
        self.started.append(active[0])
        self.balance = amount
        self.orders.clear()
        self.transactions.clear()
        self.status = OrderStatus(GaianStatus.AWAITING_DEPOSIT)
        return super().request_withdrawal(amount, destination, idempotency_key)

    def place_order(self, quote_id, payer_address, idempotency_key):
        if self.started[-1].position == self.reject_position:
            raise OrderRejected("rejected")
        return super().place_order(quote_id, payer_address, idempotency_key)


@pytest.fixture
def batch_run():
    clock = FixedClock()
    payouts = MemoryPayoutRepository()
    gateways = BatchGateways(clock, payouts)
    invoice = verify_payee(
        invoice_name="Supplier",
        bank_name="Supplier",
        bank_details=RECIPIENT,
        suppliers=(Supplier("Supplier", (RECIPIENT,)),),
        invoice_hash="hash",
    )
    invoice_ids = ("third-invoice", "first-invoice", "second-invoice")
    invoices = Mock(spec=InvoiceRepository)
    invoices.get.side_effect = lambda id: InvoiceRecord(
        id, f"hash-{id}", id, "Supplier", "qr", D(150), "VND", NOW, invoice
    )
    quotes = tuple(Quote(id, D("10.0000001"), D(150), "VND", NOW) for id in invoice_ids)
    batches = Mock(spec=BatchRepository)
    batches.get.return_value = Batch.for_approval("batch", invoice_ids, 1, quotes)

    def update(previous, updated):
        assert previous == batches.get.return_value
        batches.get.return_value = updated
        return True

    batches.update.side_effect = update
    start = StartPayout(batches, invoices, payouts)
    with pytest.raises(BatchConflict, match="needs approval"):
        start("batch", "initial")
    approved = ApproveBatch(batches, clock)("batch", "operator")
    first = start("batch", "initial")
    execute = ExecutePayout(
        payouts, gateways, gateways, gateways, Mock(spec=EventPublisher), clock, RAIL
    )
    return ExecuteBatch(payouts, execute), payouts, gateways, approved, first, start


def test_three_rows_release_the_vault_in_order_and_requote_on_expiry(batch_run):
    execute, payouts, gateways, batch, first, _ = batch_run
    queue = payouts.list_for_batch(batch.id)
    assert [row.id for row in queue] == ["batch-1-1", "batch-2-1", "batch-3-1"]
    assert all(row.approved_ceiling == D("10.2000002") for row in queue)
    assert sum(row.approved_ceiling for row in queue) == batch.ceiling_usdc == D("30.6000006")

    assert execute.run(queue[2].id) == first
    assert gateways.started == []
    second = execute.run(first.id)
    assert second == queue[1]
    assert payouts.get(first.id).state == PayoutState.REMAINDER_RETURNED
    gateways.expire_on_order = True
    third = execute.run(second.id)
    assert third == queue[2]
    assert payouts.get(second.id).quote is gateways.quotes[-1]
    assert [quote.id for quote in gateways.quotes] == ["0", "1", "2"]
    assert execute.run(third.id) is None
    assert [row.position for row in gateways.started] == [1, 2, 3]
    assert all(row.outcome == PayoutState.COMPLETED for row in payouts.list_for_batch(batch.id))


def test_failed_row_refunds_before_retry_and_does_not_overtake_a_queued_row(batch_run):
    execute, payouts, gateways, batch, first, start = batch_run
    gateways.reject_position = 2
    second = execute.run(first.id)
    third = execute.run(second.id)
    failed = payouts.get(second.id)
    assert (failed.state, failed.outcome) == (PayoutState.REMAINDER_RETURNED, PayoutState.FAILED)
    assert gateways.balance == 0
    retry = start(batch.id, "retry")
    assert retry.id == "batch-2-2"
    assert start(batch.id, "initial").id == first.id
    assert execute.run(retry.id) == third

    gateways.reject_position = None
    assert execute.run(third.id) == retry
    assert execute.run(retry.id) is None
    assert [row.id for row in gateways.started] == [first.id, second.id, third.id, retry.id]
    assert all(
        row.outcome == PayoutState.COMPLETED
        for row in latest_attempts(payouts.list_for_batch(batch.id)).values()
    )


@pytest.mark.parametrize("balance", [D(0), D("10.2000002")])
def test_a_row_on_hold_blocks_the_queue_until_cancellation_refunds_the_vault(batch_run, balance):
    execute, payouts, gateways, batch, first, _ = batch_run
    second = execute.run(first.id)
    gateways.price = D(11)
    held = execute.run(second.id)
    assert held.state == PayoutState.NEEDS_REAPPROVAL
    third_id = f"{batch.id}-3-1"
    assert execute.run(third_id) == held
    assert len(gateways.started) == 2
    assert payouts.get(third_id).active_vault is None

    cancelled = CancelPayout(payouts, gateways.clock)(
        held.id, "operator", held.reapproval_round, held.quote.id
    )
    assert cancelled.state == PayoutState.CANCELLED
    assert execute.run(third_id) == cancelled
    gateways.balance = balance
    third = execute.run(cancelled.id)
    assert third.id == third_id
    released = payouts.get(cancelled.id)
    assert released.outcome == PayoutState.CANCELLED
    assert released.state == PayoutState.REMAINDER_RETURNED
    assert bool(released.remainder) == bool(balance)
    assert gateways.balance == 0

    gateways.price = D(8)
    assert execute.run(third.id) is None
    assert [row.position for row in gateways.started] == [1, 2, 3]


def test_row_reapproval_keeps_other_rows_inside_the_batch_ceiling(batch_run):
    execute, payouts, gateways, batch, first, _ = batch_run
    gateways.price = D(11)
    held = execute.run(first.id)
    assert held.state == PayoutState.NEEDS_REAPPROVAL

    batches = Mock(spec=BatchRepository)
    batches.get.return_value = batch
    reapprove = ReapprovePayout(payouts, batches, gateways.clock, max_batch_usdc=D(31))
    with pytest.raises(BatchLimitExceeded, match="31 USDC"):
        reapprove(held.id, "operator", held.reapproval_round, held.quote.id)

    assert payouts.get(held.id) == held
    assert len(gateways.started) == 1
