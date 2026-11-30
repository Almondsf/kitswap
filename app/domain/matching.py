"""Swap matching rules. Pure functions over KitView; callers pass SIZE_TOLERANCE[item]."""

from app.domain.kit import KitStatus, KitView


def needs_swap(kit: KitView) -> bool:
    """True when the received size is known and differs from the user's actual size."""
    if kit.received_size is None:
        return False
    return kit.received_size != kit.actual_size


def _same_pool(mine: KitView, theirs: KitView) -> bool:
    """Same camp, same cohort, same item, and a different person."""
    if mine.user_id == theirs.user_id:
        return False
    if mine.camp_id != theirs.camp_id:
        return False
    if mine.cohort_id != theirs.cohort_id:
        return False
    return mine.item == theirs.item


def _within(size_a: int, size_b: int, tolerance: int) -> bool:
    return abs(size_a - size_b) <= tolerance


def is_mutual_match(mine: KitView, theirs: KitView, tolerance: int) -> bool:
    """Their received size fits me AND my received size fits them, within tolerance."""
    if not _same_pool(mine, theirs):
        return False
    if mine.status != KitStatus.open or theirs.status != KitStatus.open:
        return False
    if mine.received_size is None or theirs.received_size is None:
        return False
    theirs_fits_me = _within(theirs.received_size, mine.actual_size, tolerance)
    mine_fits_them = _within(mine.received_size, theirs.actual_size, tolerance)
    return theirs_fits_me and mine_fits_them


def match_distance(mine: KitView, theirs: KitView) -> int:
    """Total size mismatch of a swap; 0 means an exact match on both sides."""
    if mine.received_size is None or theirs.received_size is None:
        raise ValueError("match_distance needs received sizes on both kits")
    gap_for_me = abs(theirs.received_size - mine.actual_size)
    gap_for_them = abs(mine.received_size - theirs.actual_size)
    return gap_for_me + gap_for_them


def match_sort_key(mine: KitView, theirs: KitView) -> tuple[int, int]:
    """Exact matches first; ties go to the earliest kit row (lowest id)."""
    return (match_distance(mine, theirs), theirs.kit_id)
