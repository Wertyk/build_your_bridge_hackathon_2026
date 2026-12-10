"""Decide whether a verified provider event should wake a payout."""

import logging
from collections.abc import Callable
from enum import StrEnum
from typing import Literal

from countersign.application.ports import PayoutRepository, ProviderEventStore
from countersign.domain.payout import PayoutState

_LOG = logging.getLogger(__name__)
Provider = Literal["gaian", "fystack"]


class ProviderEventResult(StrEnum):
    ACCEPTED = "accepted"
    DUPLICATE = "duplicate"
    IGNORED = "ignored"


class ApplyProviderEvent:
    def __init__(
        self, payouts: PayoutRepository, events: ProviderEventStore, schedule: Callable[[str], None]
    ) -> None:
        self._payouts = payouts
        self._events = events
        self._schedule = schedule

    def run(
        self, provider: Provider, event_type: str, resource_id: str, key: str
    ) -> ProviderEventResult:
        if provider == "gaian":
            payout = self._payouts.find_by_order_id(resource_id)
            waiting = {PayoutState.SUBMITTED, PayoutState.GAIAN_VERIFIED}
        else:
            payout = self._payouts.find_by_withdrawal_id(resource_id)
            waiting = {PayoutState.WITHDRAWAL_REQUESTED}

        # Claim only after a successful lookup. Scheduled and ignored events both deduplicate.
        if not self._events.add_if_new(key):
            decision = "duplicate"
            result = ProviderEventResult.DUPLICATE
        elif payout is None:
            decision = "unknown payout"
            result = ProviderEventResult.IGNORED
        elif payout.state not in waiting:
            decision = "out of order"
            result = ProviderEventResult.IGNORED
        else:
            self._schedule(payout.id)
            decision = "accepted"
            result = ProviderEventResult.ACCEPTED

        _LOG.info(
            "provider=%s event=%s payout=%s decision=%s",
            provider,
            event_type,
            payout.id if payout is not None else None,
            decision,
        )
        return result
