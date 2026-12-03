from functools import lru_cache
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

from equipment_data import EQUIPMENT


MODEL_ID = "openai/clip-vit-base-patch32"
MAX_IMAGE_PIXELS = 20_000_000
MAX_IMAGE_SIZE = (1280, 1280)
MIN_MATCH_SCORE = 0.7
MIN_SCORE_MARGIN = 0.25

EQUIPMENT_LABELS = {
    "dumbbell": "dumbbells",
    "leg_press": "a seated leg press machine",
    "lat_pulldown": "a cable lat pulldown machine",
    "other": "a different type of gym equipment",
}


class EquipmentRecognitionError(Exception):
    pass


def _prepare_image(image_data: bytes) -> Image.Image:
    try:
        with Image.open(BytesIO(image_data)) as image:
            if image.format not in {"JPEG", "PNG", "WEBP"}:
                raise EquipmentRecognitionError(
                    "目前只支援 JPG、PNG 或 WebP 格式的照片。"
                )
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise EquipmentRecognitionError(
                    "照片尺寸過大，請縮小圖片後再試一次。"
                )
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail(MAX_IMAGE_SIZE)
            return image
    except EquipmentRecognitionError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise EquipmentRecognitionError(
            "無法讀取這張照片，請改用 JPG、PNG 或 WebP 圖片。"
        ) from error


@lru_cache(maxsize=1)
def _load_classifier():
    try:
        from transformers import pipeline

        return pipeline(
            "zero-shot-image-classification",
            model=MODEL_ID,
            device=-1,
        )
    except ImportError as error:
        raise EquipmentRecognitionError(
            "本機辨識套件尚未安裝，請先依 README 安裝專案套件。"
        ) from error
    except (OSError, RuntimeError, ValueError) as error:
        raise EquipmentRecognitionError(
            "本機辨識模型無法載入。首次使用請確認網路可下載模型，再重新送出照片。"
        ) from error


def identify_equipment(image_data: bytes) -> dict:
    image = _prepare_image(image_data)
    classifier = _load_classifier()
    labels = list(EQUIPMENT_LABELS.values())

    try:
        predictions = classifier(
            image,
            candidate_labels=labels,
            hypothesis_template="This is a photo of {}.",
        )
    except (OSError, RuntimeError, ValueError) as error:
        raise EquipmentRecognitionError(
            "本機辨識模型執行失敗，請重新整理後再試，或改用器材搜尋。"
        ) from error

    if not predictions:
        return {"equipment_id": None, "reason": "模型無法從照片判斷器材。"}

    predictions = sorted(
        predictions,
        key=lambda prediction: prediction.get("score", 0),
        reverse=True,
    )
    top_prediction = predictions[0]
    equipment_id = next(
        (
            key
            for key, label in EQUIPMENT_LABELS.items()
            if label == top_prediction.get("label")
        ),
        None,
    )
    top_score = top_prediction.get("score", 0)
    next_score = predictions[1].get("score", 0) if len(predictions) > 1 else 0

    if (
        equipment_id in {None, "other"}
        or top_score < MIN_MATCH_SCORE
        or top_score - next_score < MIN_SCORE_MARGIN
    ):
        return {
            "equipment_id": None,
            "reason": "照片不夠清楚或器材不在目前收錄範圍內。",
        }

    equipment_name = next(
        item["name"] for item in EQUIPMENT if item["id"] == equipment_id
    )
    return {
        "equipment_id": equipment_id,
        "reason": f"本機模型判斷可能是「{equipment_name}」，請對照實物確認。",
    }
