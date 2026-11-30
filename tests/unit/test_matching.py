from dataclasses import replace

from app.domain.kit import Item, KitStatus, KitView
from app.domain.matching import is_mutual_match, match_sort_key, needs_swap

BOOTS_TOLERANCE = 1
CLOTHING_TOLERANCE = 0


def make_kit(
    *,
    kit_id: int = 1,
    user_id: int = 1,
    actual: int = 3,
    received: int | None = 5,
    status: KitStatus = KitStatus.open,
    item: Item = Item.jungle_boots,
    camp_id: int = 10,
    cohort_id: int = 20,
) -> KitView:
    return KitView(
        kit_id=kit_id,
        user_id=user_id,
        camp_id=camp_id,
        cohort_id=cohort_id,
        item=item,
        actual_size=actual,
        received_size=received,
        status=status,
    )


MINE = make_kit(kit_id=1, user_id=1, actual=3, received=5)
EXACT = make_kit(kit_id=2, user_id=2, actual=5, received=3)


# --- needs_swap ---


def test_needs_swap_false_when_received_equals_actual() -> None:
    assert needs_swap(make_kit(actual=4, received=4)) is False


def test_needs_swap_true_when_received_differs() -> None:
    assert needs_swap(make_kit(actual=4, received=5)) is True


def test_needs_swap_false_when_nothing_received_yet() -> None:
    assert needs_swap(make_kit(actual=4, received=None)) is False


# --- is_mutual_match ---


def test_exact_match() -> None:
    assert is_mutual_match(MINE, EXACT, BOOTS_TOLERANCE) is True
    assert is_mutual_match(EXACT, MINE, BOOTS_TOLERANCE) is True


def test_tolerance_plus_one_is_a_match() -> None:
    theirs = replace(EXACT, actual_size=6, received_size=4)
    assert is_mutual_match(MINE, theirs, BOOTS_TOLERANCE) is True


def test_tolerance_minus_one_is_a_match() -> None:
    theirs = replace(EXACT, actual_size=4, received_size=2)
    assert is_mutual_match(MINE, theirs, BOOTS_TOLERANCE) is True


def test_tolerance_plus_two_is_not_a_match() -> None:
    theirs = replace(EXACT, actual_size=7)
    assert is_mutual_match(MINE, theirs, BOOTS_TOLERANCE) is False


def test_tolerance_minus_two_is_not_a_match() -> None:
    theirs = replace(EXACT, received_size=1)
    assert is_mutual_match(MINE, theirs, BOOTS_TOLERANCE) is False


def test_zero_tolerance_rejects_off_by_one() -> None:
    mine = replace(MINE, item=Item.khaki_jacket)
    theirs = replace(EXACT, item=Item.khaki_jacket, received_size=4)
    assert is_mutual_match(mine, theirs, CLOTHING_TOLERANCE) is False


def test_one_sided_fit_is_not_a_match() -> None:
    # Their received size fits me, but my received size does not fit them.
    theirs = replace(EXACT, actual_size=8)
    assert is_mutual_match(MINE, theirs, BOOTS_TOLERANCE) is False


def test_different_camp_is_not_a_match() -> None:
    assert is_mutual_match(MINE, replace(EXACT, camp_id=99), BOOTS_TOLERANCE) is False


def test_different_cohort_is_not_a_match() -> None:
    assert is_mutual_match(MINE, replace(EXACT, cohort_id=99), BOOTS_TOLERANCE) is False


def test_different_item_is_not_a_match() -> None:
    assert is_mutual_match(MINE, replace(EXACT, item=Item.canvas_shoes), BOOTS_TOLERANCE) is False


def test_their_fits_kit_is_excluded() -> None:
    assert is_mutual_match(MINE, replace(EXACT, status=KitStatus.fits), BOOTS_TOLERANCE) is False


def test_their_swapped_kit_is_excluded() -> None:
    theirs = replace(EXACT, status=KitStatus.swapped)
    assert is_mutual_match(MINE, theirs, BOOTS_TOLERANCE) is False


def test_their_pending_kit_is_excluded() -> None:
    theirs = replace(EXACT, status=KitStatus.pending)
    assert is_mutual_match(MINE, theirs, BOOTS_TOLERANCE) is False


def test_my_swapped_kit_gets_no_matches() -> None:
    mine = replace(MINE, status=KitStatus.swapped)
    assert is_mutual_match(mine, EXACT, BOOTS_TOLERANCE) is False


def test_self_is_excluded() -> None:
    # Even a different kit row belonging to the same user never matches.
    theirs = replace(EXACT, user_id=MINE.user_id)
    assert is_mutual_match(MINE, theirs, BOOTS_TOLERANCE) is False


def test_missing_received_size_is_not_a_match() -> None:
    theirs = replace(EXACT, received_size=None)
    assert is_mutual_match(MINE, theirs, BOOTS_TOLERANCE) is False


# --- ordering ---


def test_exact_matches_sort_before_tolerance_matches() -> None:
    near = replace(EXACT, kit_id=2, actual_size=6, received_size=4)
    exact = replace(EXACT, kit_id=3)
    ordered = sorted([near, exact], key=lambda theirs: match_sort_key(MINE, theirs))
    assert [k.kit_id for k in ordered] == [3, 2]


def test_ties_sort_by_earliest_kit() -> None:
    later = replace(EXACT, kit_id=9)
    earlier = replace(EXACT, kit_id=4)
    ordered = sorted([later, earlier], key=lambda theirs: match_sort_key(MINE, theirs))
    assert [k.kit_id for k in ordered] == [4, 9]
