import os
from functools import lru_cache
from typing import Any, Optional, TypedDict

from PIL import Image

MODEL_ID = "openai/clip-vit-base-patch32"
MIN_MATCH_SCORE = 0.5
MIN_SCORE_MARGIN = 0.1
MIN_EQUIPMENT_SIMILARITY = 0.27

_CANDIDATES = (
    {
        "equipment_id": "dumbbell",
        "name": "啞鈴",
        "prompts": (
            "a close-up photo of a single hex dumbbell with a short handle between two weighted ends",
            "a single adjustable dumbbell weight used in one hand for weightlifting",
            "a rack of dumbbells and free weights",
        ),
    },
    {
        "equipment_id": "leg_press",
        "name": "腿推機",
        "prompts": (
            "a leg press weight machine with seat, back rest and angled foot platform",
            "a person seated in a leg press machine pushing a large platform with both feet",
            "a side view of a 45 degree leg press machine with a large angled foot plate",
        ),
    },
    {
        "equipment_id": "lat_pulldown",
        "name": "滑輪下拉機",
        "prompts": (
            "a seated lat pulldown cable machine with a long bar hanging from an overhead pulley",
            "a gym cable machine with a seat and a lat pulldown bar",
            "a person seated at a lat pulldown machine pulling a bar down toward the chest",
        ),
    },
    {
        "equipment_id": None,
        "name": "其他／不在示範範圍",
        "prompts": (
            "a gym treadmill",
            "a stationary exercise bike in a gym",
            "a rowing machine in a gym",
        ),
    },
)


class EquipmentPrediction(TypedDict):
    equipment_id: Optional[str]
    name: str
    score: float


class ImageModelUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _load_model() -> tuple[Any, Any, Any]:
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "120")

    try:
        import torch
        from transformers import CLIPModel, CLIPProcessor
    except ImportError as exc:
        raise ImageModelUnavailable(
            "缺少本機辨識套件，請在專案資料夾執行 pip install -r requirements.txt。"
        ) from exc

    try:
        model = CLIPModel.from_pretrained(MODEL_ID)
        processor = CLIPProcessor.from_pretrained(MODEL_ID)
    except (OSError, ValueError) as exc:
        raise ImageModelUnavailable(
            "本機模型無法載入。首次使用需要網路下載模型，請確認網路連線與可用儲存空間後重試。"
        ) from exc

    model.to("cpu")
    model.eval()
    return torch, model, processor


def score_equipment_candidates(
    image: Image.Image,
) -> tuple[list[EquipmentPrediction], float]:
    torch, model, processor = _load_model()
    prompts = [
        prompt
        for candidate in _CANDIDATES
        for prompt in candidate["prompts"]
    ]
    inputs = processor(
        text=prompts,
        images=image,
        return_tensors="pt",
        padding=True,
    )

    with torch.inference_mode():
        logits = model(**inputs).logits_per_image[0]
        class_logits = []
        equipment_prompt_logits = []
        start = 0
        for candidate in _CANDIDATES:
            end = start + len(candidate["prompts"])
            prompt_logits = logits[start:end]
            class_logits.append(prompt_logits.mean())
            if candidate["equipment_id"] is not None:
                equipment_prompt_logits.extend(prompt_logits.tolist())
            start = end
        scores = torch.stack(class_logits).softmax(dim=0).tolist()

    max_equipment_similarity = max(equipment_prompt_logits) / model.logit_scale.exp().item()

    predictions: list[EquipmentPrediction] = [
        {
            "equipment_id": candidate["equipment_id"],
            "name": candidate["name"],
            "score": float(score),
        }
        for candidate, score in zip(_CANDIDATES, scores)
    ]
    return predictions, float(max_equipment_similarity)


def identify_equipment(image: Image.Image) -> list[EquipmentPrediction]:
    predictions, max_equipment_similarity = score_equipment_candidates(image)
    return select_candidate(
        predictions,
        max_equipment_similarity=max_equipment_similarity,
    )


def select_candidate(
    predictions: list[EquipmentPrediction],
    *,
    max_equipment_similarity: float,
    min_equipment_similarity: float = MIN_EQUIPMENT_SIMILARITY,
) -> list[EquipmentPrediction]:
    if max_equipment_similarity < min_equipment_similarity:
        other_candidate = next(
            (prediction for prediction in predictions if prediction["equipment_id"] is None),
            None,
        )
        if other_candidate is None:
            raise ValueError("Open-set rejection requires an 'other' candidate.")
        return [other_candidate]

    ranked = sorted(predictions, key=lambda prediction: prediction["score"], reverse=True)
    best = ranked[0]
    second = ranked[1]

    if (
        best["equipment_id"] is None
        and best["score"] >= MIN_MATCH_SCORE
        and best["score"] - second["score"] >= MIN_SCORE_MARGIN
    ):
        return [best]

    if (
        best["equipment_id"] is None
        or best["score"] < MIN_MATCH_SCORE
        or best["score"] - second["score"] < MIN_SCORE_MARGIN
    ):
        return ranked[:2]

    return [best]


if __name__ == "__main__":
    _load_model()
    print("Local image model is ready.")
