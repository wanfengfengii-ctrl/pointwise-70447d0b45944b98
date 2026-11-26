from sqlite3 import Connection

from monitor.receipts import find_receipt


def resolve_receipt_origin(connection: Connection, session_id: str, seat: str,
                           frame: int, receipt_id: int) -> dict:
    receipt = find_receipt(connection, session_id, seat, frame)
    if receipt is None or receipt.receipt_id != receipt_id:
        raise RuntimeError('closeout reference does not match the original receipt')
    return receipt.as_result()
