from scripts.evaluate_image_recognition import (
    choose_calibration_candidate,
    evaluate_at_threshold,
    summarize,
)


def test_evaluation_distinguishes_false_accept_reject_and_wrong_equipment():
    scored_samples = [
        {
            "id": "unknown-accepted",
            "split": "holdout",
            "expected_equipment_id": None,
            "raw_predictions": [
                {"equipment_id": "dumbbell", "name": "啞鈴", "score": 0.7},
                {"equipment_id": None, "name": "其他／不在示範範圍", "score": 0.1},
            ],
            "max_equipment_similarity": 0.4,
        },
        {
            "id": "equipment-rejected",
            "split": "holdout",
            "expected_equipment_id": "leg_press",
            "raw_predictions": [
                {"equipment_id": "leg_press", "name": "腿推機", "score": 0.7},
                {"equipment_id": None, "name": "其他／不在示範範圍", "score": 0.1},
            ],
            "max_equipment_similarity": 0.2,
        },
        {
            "id": "wrong-equipment",
            "split": "holdout",
            "expected_equipment_id": "leg_press",
            "raw_predictions": [
                {"equipment_id": "dumbbell", "name": "啞鈴", "score": 0.7},
                {"equipment_id": None, "name": "其他／不在示範範圍", "score": 0.1},
            ],
            "max_equipment_similarity": 0.4,
        },
    ]

    records = evaluate_at_threshold(scored_samples, threshold=0.29)
    summary = summarize(records)

    assert summary == {
        "equipment_samples": 2,
        "correct_candidate_included": 0,
        "false_rejections": 1,
        "wrong_equipment_predictions": 1,
        "other_samples": 1,
        "false_accepts": 1,
    }


def test_calibration_threshold_chooses_largest_margin_when_errors_match():
    summary = {
        "equipment_samples": 1,
        "correct_candidate_included": 1,
        "false_rejections": 0,
        "wrong_equipment_predictions": 0,
        "other_samples": 1,
        "false_accepts": 0,
    }
    sweep = [
        {"threshold": 0.25, "summary": summary},
        {"threshold": 0.28, "summary": summary},
    ]
    calibration_samples = [
        {"max_equipment_similarity": 0.20},
        {"max_equipment_similarity": 0.36},
    ]

    candidate = choose_calibration_candidate(sweep, calibration_samples)

    assert candidate["threshold"] == 0.28


def test_calibration_threshold_prefers_zero_false_accepts():
    sweep = [
        {
            "threshold": 0.25,
            "summary": {
                "false_accepts": 1,
                "correct_candidate_included": 2,
                "false_rejections": 0,
                "wrong_equipment_predictions": 0,
            },
        },
        {
            "threshold": 0.28,
            "summary": {
                "false_accepts": 0,
                "correct_candidate_included": 1,
                "false_rejections": 0,
                "wrong_equipment_predictions": 0,
            },
        },
    ]

    candidate = choose_calibration_candidate(
        sweep,
        [{"max_equipment_similarity": 0.20}],
    )

    assert candidate["threshold"] == 0.28
