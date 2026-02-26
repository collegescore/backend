from app.models.college_model import CollegeModel
from app.schemas.college_schema import FilterCollegesRequest

MOCK_DATA = [
    {
        "name": "Stanford",
        "state": "CA",
        "safety_overall": 4.5,
        "dcc": True,
        "a11y_overall": 5.0,
    },
    {
        "name": "NY Unsafe",
        "state": "NY",
        "safety_overall": 2.0,
        "dcc": False,
        "a11y_overall": 4.0,
    },
    {
        "name": "Berkeley",
        "state": "CA",
        "safety_overall": 3.5,
        "dcc": False,
        "a11y_overall": 3.0,
    },
]


def test_filter_by_state():
    criteria = FilterCollegesRequest(state="CA")
    # Call the logic directly on the array
    results = CollegeModel.apply_filter_logic(MOCK_DATA, criteria)

    assert len(results) == 2
    assert results[0]["name"] == "Stanford"


def test_filter_by_dcc():
    criteria = FilterCollegesRequest(has_cultural_center=True)
    results = CollegeModel.apply_filter_logic(MOCK_DATA, criteria)

    assert len(results) == 1
    assert results[0]["name"] == "Stanford"


def test_safety_threshold():
    criteria = FilterCollegesRequest(min_safety=4.0)
    results = CollegeModel.apply_filter_logic(MOCK_DATA, criteria)

    assert len(results) == 1
    assert results[0]["name"] == "Stanford"
