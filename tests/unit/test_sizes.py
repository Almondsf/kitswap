import pytest

from app.domain.kit import Item
from app.domain.sizes import SIZE_LABELS, SIZE_TOLERANCE, is_valid_size, size_label


@pytest.mark.parametrize("item", list(Item))
def test_every_item_has_labels_and_tolerance(item: Item) -> None:
    assert len(SIZE_LABELS[item]) > 1
    assert item in SIZE_TOLERANCE


def test_tolerance_is_one_for_footwear_and_zero_for_clothing() -> None:
    assert SIZE_TOLERANCE[Item.jungle_boots] == 1
    assert SIZE_TOLERANCE[Item.canvas_shoes] == 1
    assert SIZE_TOLERANCE[Item.khaki_trousers] == 0
    assert SIZE_TOLERANCE[Item.khaki_jacket] == 0
    assert SIZE_TOLERANCE[Item.crested_vest] == 0


def test_size_label_maps_ordinal_to_label() -> None:
    assert size_label(Item.khaki_jacket, 0) == SIZE_LABELS[Item.khaki_jacket][0]


@pytest.mark.parametrize("ordinal", [-1, 999])
def test_out_of_range_ordinals_are_invalid(ordinal: int) -> None:
    assert is_valid_size(Item.jungle_boots, ordinal) is False
    with pytest.raises(ValueError):
        size_label(Item.jungle_boots, ordinal)


def test_real_nysc_labels() -> None:
    assert SIZE_LABELS[Item.khaki_jacket] == ("Small", "Medium", "Large", "X-Large", "XX-Large")
    assert SIZE_LABELS[Item.jungle_boots][0] == "35"
    assert SIZE_LABELS[Item.jungle_boots][-1] == "48"
    assert len(SIZE_LABELS[Item.canvas_shoes]) == 14
