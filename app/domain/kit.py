"""Kit vocabulary shared by every layer.

The enums live here (not in models/) so domain code never imports the database layer;
models import from domain, never the other way round.
"""

from dataclasses import dataclass
from enum import StrEnum


class Item(StrEnum):
    khaki_trousers = "khaki_trousers"
    khaki_jacket = "khaki_jacket"
    crested_vest = "crested_vest"
    jungle_boots = "jungle_boots"
    canvas_shoes = "canvas_shoes"


class KitStatus(StrEnum):
    pending = "pending"
    fits = "fits"
    open = "open"
    swapped = "swapped"


@dataclass(frozen=True)
class KitView:
    """A kit row as matching sees it. Services build these from Kit + User rows."""

    kit_id: int
    user_id: int
    camp_id: int
    cohort_id: int
    item: Item
    actual_size: int
    received_size: int | None
    status: KitStatus
