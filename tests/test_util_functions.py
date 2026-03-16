from app.lib.utils import get_pagination_range


def test_get_pagination_range_first_page_defaults():
    start_index, stop_index = get_pagination_range(page=1, limit=12)

    assert start_index == 0
    assert stop_index == 11


def test_get_pagination_range_later_page():
    start_index, stop_index = get_pagination_range(page=3, limit=6)

    assert start_index == 12
    assert stop_index == 17
