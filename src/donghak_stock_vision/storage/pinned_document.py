"""Read private immutable JSON documents bound to an independent pin."""

from pathlib import Path
from typing import Any

from donghak_stock_vision.backtest.data import FrozenJSON
from donghak_stock_vision.backtest.validation import require


def pinned_document(path: Path, pin: str, maximum: int) -> dict[str, Any]:
    require(
        path.is_absolute()
        and path.resolve() == path
        and path.is_file()
        and path.stat().st_mode & 0o077 == 0
        and path.stat().st_nlink == 1
        and 0 < path.stat().st_size <= maximum,
        "r15_private_document_bound",
    )
    doc = FrozenJSON(path.read_text())
    require(doc.identifier == pin, "r15_document_pin")
    return doc.to_dict()
