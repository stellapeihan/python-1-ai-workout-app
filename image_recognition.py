import os
from functools import lru_cache
from typing import Any, Optional, TypedDict

from PIL import Image

MODEL_ID = "openai/clip-vit-base-patch32"

_CANDIDATES = (
    {
        "equipment_id": "dumbbell",
        "name": "啞鈴",
        "prompt": "a photo of a dumbbell, a free weight used for exercise",
    },
    {
        "equipment_id": "leg_press",
        "name": "腿推機",
        "prompt": "a photo of a seated leg press machine in a gym, with a weighted platform pushed by the legs",
    },
    {
        "equipment_id": "lat_pulldown",
        "name": "滑輪下拉機",
        "prompt": "a photo of a lat pulldown cable machine in a gym, with a bar hanging overhead",
    },
    {
        "equipment_id": None,
        "name": "其他／不在示範範圍",
        "prompt": "a photo of gym equipment other than a dumbbell, leg press machine, or lat pulldown machine",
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


def identify_equipment(image: Image.Image) -> list[EquipmentPrediction]:
    torch, model, processor = _load_model()
    inputs = processor(
        text=[candidate["prompt"] for candidate in _CANDIDATES],
        images=image,
        return_tensors="pt",
        padding=True,
    )

    with torch.inference_mode():
        scores = model(**inputs).logits_per_image[0].softmax(dim=0).tolist()

    predictions: list[EquipmentPrediction] = [
        {
            "equipment_id": candidate["equipment_id"],
            "name": candidate["name"],
            "score": float(score),
        }
        for candidate, score in zip(_CANDIDATES, scores)
    ]
    return sorted(predictions, key=lambda prediction: prediction["score"], reverse=True)


if __name__ == "__main__":
    _load_model()
    print("Local image model is ready.")
