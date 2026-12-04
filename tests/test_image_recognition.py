import pytest

from image_recognition import MIN_EQUIPMENT_SIMILARITY, select_candidate


@pytest.fixture
def candidate_predictions():
    return [
        {"equipment_id": "dumbbell", "name": "啞鈴", "score": 0.12},
        {"equipment_id": "leg_press", "name": "腿推機", "score": 0.68},
        {"equipment_id": "lat_pulldown", "name": "滑輪下拉機", "score": 0.11},
        {"equipment_id": None, "name": "其他／不在示範範圍", "score": 0.09},
    ]


def test_select_candidate_returns_only_clear_top_match(candidate_predictions):
    predictions = select_candidate(
        candidate_predictions,
        max_equipment_similarity=MIN_EQUIPMENT_SIMILARITY,
    )

    assert len(predictions) == 1
    assert predictions[0]["equipment_id"] == "leg_press"


def test_select_candidate_accepts_threshold_override(candidate_predictions):
    predictions = select_candidate(
        candidate_predictions,
        max_equipment_similarity=0.26,
        min_equipment_similarity=0.25,
    )

    assert predictions[0]["equipment_id"] == "leg_press"


def test_select_candidate_rejects_low_equipment_similarity_even_when_device_ranks_first(
    candidate_predictions,
):
    predictions = select_candidate(
        candidate_predictions,
        max_equipment_similarity=0.2667,
    )

    assert len(predictions) == 1
    assert predictions[0]["equipment_id"] is None


@pytest.mark.parametrize(
    "scores",
    [
        [0.44, 0.4, 0.08, 0.08],
        [0.56, 0.5, 0.04, 0.04],
    ],
)
def test_select_candidate_returns_two_closest_options_when_uncertain(
    candidate_predictions, scores
):
    for prediction, score in zip(candidate_predictions, scores):
        prediction["score"] = score

    predictions = select_candidate(
        candidate_predictions,
        max_equipment_similarity=MIN_EQUIPMENT_SIMILARITY,
    )

    assert len(predictions) == 2
    assert predictions == sorted(
        candidate_predictions,
        key=lambda prediction: prediction["score"],
        reverse=True,
    )[:2]


def test_select_candidate_returns_only_other_when_it_is_a_clear_match(
    candidate_predictions,
):
    for prediction, score in zip(
        candidate_predictions, [0.253, 0.01, 0.005, 0.732]
    ):
        prediction["score"] = score

    predictions = select_candidate(
        candidate_predictions,
        max_equipment_similarity=MIN_EQUIPMENT_SIMILARITY,
    )

    assert len(predictions) == 1
    assert predictions[0]["equipment_id"] is None
