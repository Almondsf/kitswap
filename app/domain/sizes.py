"""Per-item size labels and matching tolerance.

Sizes are stored as integer ordinals: the index into SIZE_LABELS[item].

WARNING: ordinals are stored data. Replace the placeholder labels below with the real
NYSC labels BEFORE the first real signup. After that, labels may only be appended to
the end of a tuple, never reordered or removed, or existing rows change meaning.
"""

from app.domain.kit import Item

# TODO(confirm real NYSC labels): placeholders until the owner confirms the real sizes.
_CLOTHING_LABELS: tuple[str, ...] = ("S", "M", "L", "XL", "XXL", "XXXL")
# TODO(confirm real NYSC labels): EU shoe sizes 38-47 as placeholders.
_FOOTWEAR_LABELS: tuple[str, ...] = tuple(str(eu_size) for eu_size in range(38, 48))

SIZE_LABELS: dict[Item, tuple[str, ...]] = {
    Item.khaki_trousers: _CLOTHING_LABELS,
    Item.khaki_jacket: _CLOTHING_LABELS,
    Item.crested_vest: _CLOTHING_LABELS,
    Item.jungle_boots: _FOOTWEAR_LABELS,
    Item.canvas_shoes: _FOOTWEAR_LABELS,
}

ITEM_NAMES: dict[Item, str] = {
    Item.khaki_trousers: "Khaki trousers",
    Item.khaki_jacket: "Khaki jacket",
    Item.crested_vest: "Crested vest",
    Item.jungle_boots: "Jungle boots",
    Item.canvas_shoes: "Canvas shoes",
}

# How many ordinal steps apart two sizes may be and still count as a fit.
SIZE_TOLERANCE: dict[Item, int] = {
    Item.khaki_trousers: 0,
    Item.khaki_jacket: 0,
    Item.crested_vest: 0,
    Item.jungle_boots: 1,
    Item.canvas_shoes: 1,
}


def is_valid_size(item: Item, ordinal: int) -> bool:
    return 0 <= ordinal < len(SIZE_LABELS[item])


def size_label(item: Item, ordinal: int) -> str:
    if not is_valid_size(item, ordinal):
        raise ValueError(f"invalid size ordinal {ordinal} for {item}")
    return SIZE_LABELS[item][ordinal]
