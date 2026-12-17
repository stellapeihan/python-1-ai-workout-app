import argparse
import json
from pathlib import Path
from typing import Any, Optional, TypedDict

from PIL import Image

from image_recognition import (
    MIN_EQUIPMENT_SIMILARITY,
    MODEL_ID,
    EquipmentPrediction,
    score_equipment_candidates,
    select_candidate,
)

ROOT_DIR = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT_DIR / "tests" / "data" / "image_recognition" / "manifest.json"


class DatasetSample(TypedDict):
    id: str
    path: str
    expected_equipment_id: Optional[str]
    split: str


class ScoredSample(TypedDict):
    id: str
    split: str
    expected_equipment_id: Optional[str]
    raw_predictions: list[EquipmentPrediction]
    max_equipment_similarity: float


class EvaluationRecord(TypedDict):
    id: str
    split: str
    expected_equipment_id: Optional[str]
    predicted_equipment_ids: list[Optional[str]]
    predictions: list[EquipmentPrediction]
    max_equipment_similarity: float
    outcome: str


def load_manifest() -> list[DatasetSample]:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    samples = manifest["samples"]
    for sample in samples:
        image_path = ROOT_DIR / sample["path"]
        if not image_path.is_file():
            raise FileNotFoundError(f"Dataset image is missing: {image_path}")
        if sample["split"] not in {"calibration", "holdout"}:
            raise ValueError(f"Unknown dataset split for {sample['id']}: {sample['split']}")
    return samples


def score_samples(samples: list[DatasetSample]) -> list[ScoredSample]:
    scored: list[ScoredSample] = []
    for sample in samples:
        image_path = ROOT_DIR / sample["path"]
        with Image.open(image_path) as source_image:
            image = source_image.convert("RGB")
            predictions, similarity = score_equipment_candidates(image)
        scored.append(
            {
                "id": sample["id"],
                "split": sample["split"],
                "expected_equipment_id": sample["expected_equipment_id"],
                "raw_predictions": predictions,
                "max_equipment_similarity": similarity,
            }
        )
    return scored


def evaluate_at_threshold(
    samples: list[ScoredSample],
    threshold: float,
) -> list[EvaluationRecord]:
    records: list[EvaluationRecord] = []
    for sample in samples:
        predictions = select_candidate(
            sample["raw_predictions"],
            max_equipment_similarity=sample["max_equipment_similarity"],
            min_equipment_similarity=threshold,
        )
        predicted_ids = [prediction["equipment_id"] for prediction in predictions]
        expected_id = sample["expected_equipment_id"]
        if expected_id is None:
            outcome = "false_accept" if any(item is not None for item in predicted_ids) else "rejected_other"
        elif expected_id in predicted_ids:
            outcome = "contains_expected_equipment"
        elif any(item is not None for item in predicted_ids):
            outcome = "wrong_equipment"
        else:
            outcome = "false_reject"
        records.append(
            {
                "id": sample["id"],
                "split": sample["split"],
                "expected_equipment_id": expected_id,
                "predicted_equipment_ids": predicted_ids,
                "predictions": predictions,
                "max_equipment_similarity": sample["max_equipment_similarity"],
                "outcome": outcome,
            }
        )
    return records


def summarize(records: list[EvaluationRecord]) -> dict[str, int]:
    equipment_records = [record for record in records if record["expected_equipment_id"]]
    other_records = [record for record in records if record["expected_equipment_id"] is None]
    return {
        "equipment_samples": len(equipment_records),
        "correct_candidate_included": sum(
            record["outcome"] == "contains_expected_equipment"
            for record in equipment_records
        ),
        "false_rejections": sum(
            record["outcome"] == "false_reject" for record in equipment_records
        ),
        "wrong_equipment_predictions": sum(
            record["outcome"] == "wrong_equipment" for record in equipment_records
        ),
        "other_samples": len(other_records),
        "false_accepts": sum(
            record["outcome"] == "false_accept" for record in other_records
        ),
    }


def summaries_by_split(
    records: list[EvaluationRecord],
) -> dict[str, dict[str, int]]:
    return {
        split: summarize([record for record in records if record["split"] == split])
        for split in ("calibration", "holdout")
    }


def choose_calibration_candidate(
    sweep: list[dict[str, Any]],
    calibration_samples: list[ScoredSample],
) -> dict[str, Any]:
    zero_false_accepts = [
        candidate for candidate in sweep if candidate["summary"]["false_accepts"] == 0
    ]
    candidates = zero_false_accepts or sweep
    return max(
        candidates,
        key=lambda candidate: (
            -candidate["summary"]["false_accepts"],
            candidate["summary"]["correct_candidate_included"],
            -candidate["summary"]["false_rejections"],
            -candidate["summary"]["wrong_equipment_predictions"],
            min(
                abs(candidate["threshold"] - sample["max_equipment_similarity"])
                for sample in calibration_samples
            ),
            -candidate["threshold"],
        ),
    )


def build_report(scored: list[ScoredSample]) -> dict[str, Any]:
    thresholds = [round(step / 100, 2) for step in range(20, 46)]
    sweep = []
    calibration_samples = [sample for sample in scored if sample["split"] == "calibration"]
    for threshold in thresholds:
        records = evaluate_at_threshold(calibration_samples, threshold)
        sweep.append(
            {
                "threshold": threshold,
                "summary": summarize(records),
            }
        )

    candidate = choose_calibration_candidate(sweep, calibration_samples)
    configured_records = evaluate_at_threshold(scored, MIN_EQUIPMENT_SIMILARITY)
    candidate_records = evaluate_at_threshold(scored, candidate["threshold"])
    return {
        "model_id": MODEL_ID,
        "configured_threshold": MIN_EQUIPMENT_SIMILARITY,
        "calibration_threshold_candidate": candidate["threshold"],
        "threshold_selection_rule": (
            "Prefer zero false accepts, then maximize correct-candidate coverage and "
            "the minimum distance to any calibration sample score."
        ),
        "calibration_sweep": sweep,
        "configured_threshold_summary_by_split": summaries_by_split(configured_records),
        "calibration_candidate_summary_by_split": summaries_by_split(candidate_records),
        "configured_threshold_samples": configured_records,
        "calibration_candidate_samples": candidate_records,
        "caution": (
            "This is a small fixed sample set, not a representative accuracy estimate. "
            "Use calibration only to explore a threshold; keep holdout images untouched."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate the local CLIP image classifier on its fixed image set."
    )
    parser.add_argument(
        "--output",
        help="Optional JSON report path (relative to the project root unless absolute).",
    )
    args = parser.parse_args()

    scored = score_samples(load_manifest())
    report = build_report(scored)
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        output_path = Path(args.output)
        if not output_path.is_absolute():
            output_path = ROOT_DIR / output_path
        output_path.write_text(rendered + "\n", encoding="utf-8")
        print(f"Evaluation report written to {output_path}")
    else:
        print(rendered)


if __name__ == "__main__":
    main()
