from collections.abc import Iterable

from monitor.receipts import DeliveryReceipt
from score.parts import validate_label


def group_by_listening_seat(seats: Iterable[str], receipts: Iterable[DeliveryReceipt]) -> dict:
    groups = {seat: [] for seat in seats}
    for receipt in receipts:
        if receipt.seat not in groups:
            raise RuntimeError('delivery belongs to a seat outside the rehearsal')
        groups[receipt.seat].append(receipt)
    return groups


def select_report_seat(members: dict[str, list[dict]], seat: object) -> dict[str, list[dict]]:
    if seat is None:
        return members
    name = validate_label(seat, 'seat')
    if name not in members:
        raise KeyError(f'seat not found in closeout: {name}')
    return {name: members[name]}
