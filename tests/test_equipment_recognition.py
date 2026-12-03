from io import BytesIO

import pytest
from PIL import Image

import equipment_recognition
from equipment_recognition import EquipmentRecognitionError, identify_equipment


def _jpeg():
    image = Image.new("RGB", (32, 24), color=(120, 80, 40))
    output = BytesIO()
    image.save(output, format="JPEG")
    return output.getvalue()


class FakeClassifier:
    def __init__(self, predictions):
        self.predictions = predictions
        self.candidate_labels = None

    def __call__(self, image, candidate_labels, hypothesis_template):
        assert image.mode == "RGB"
        self.candidate_labels = candidate_labels
        assert hypothesis_template == "This is a photo of {}."
        return self.predictions


def test_identify_equipment_returns_ranked_candidates_without_api_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    classifier = FakeClassifier([
        {"label": equipment_recognition.EQUIPMENT_LABELS["leg_press"], "score": 0.30},
        {"label": equipment_recognition.EQUIPMENT_LABELS["other"], "score": 0.28},
        {"label": equipment_recognition.EQUIPMENT_LABELS["dumbbell"], "score": 0.24},
        {"label": equipment_recognition.EQUIPMENT_LABELS["lat_pulldown"], "score": 0.18},
    ])
    monkeypatch.setattr(equipment_recognition, "_load_classifier", lambda: classifier)

    result = identify_equipment(_jpeg())

    assert result["candidate_ids"] == ["leg_press", "dumbbell", "lat_pulldown"]
    assert "依模型排序" in result["reason"]
    assert len(classifier.candidate_labels) == 4
    assert classifier.candidate_labels[-1] == equipment_recognition.EQUIPMENT_LABELS["other"]


def test_identify_equipment_warns_when_other_ranks_first(monkeypatch):
    classifier = FakeClassifier([
        {"label": equipment_recognition.EQUIPMENT_LABELS["other"], "score": 0.48},
        {"label": equipment_recognition.EQUIPMENT_LABELS["dumbbell"], "score": 0.30},
        {"label": equipment_recognition.EQUIPMENT_LABELS["leg_press"], "score": 0.15},
        {"label": equipment_recognition.EQUIPMENT_LABELS["lat_pulldown"], "score": 0.07},
    ])
    monkeypatch.setattr(equipment_recognition, "_load_classifier", lambda: classifier)

    result = identify_equipment(_jpeg())

    assert result["candidate_ids"] == ["dumbbell", "leg_press", "lat_pulldown"]
    assert "未收錄" in result["reason"]


def test_identify_equipment_returns_empty_candidates_when_model_has_no_predictions(monkeypatch):
    classifier = FakeClassifier([])
    monkeypatch.setattr(equipment_recognition, "_load_classifier", lambda: classifier)

    result = identify_equipment(_jpeg())

    assert result["candidate_ids"] == []
    assert "手動選擇" in result["reason"]


def test_identify_equipment_rejects_non_image_data():
    with pytest.raises(EquipmentRecognitionError, match="無法讀取這張照片"):
        identify_equipment(b"not an image")


def test_identify_equipment_rejects_unsupported_image_format():
    image = Image.new("RGB", (8, 8), color=(0, 0, 0))
    output = BytesIO()
    image.save(output, format="GIF")

    with pytest.raises(EquipmentRecognitionError, match="只支援 JPG、PNG 或 WebP"):
        identify_equipment(output.getvalue())


def test_identify_equipment_reports_model_loading_failure(monkeypatch):
    def fail_to_load():
        raise EquipmentRecognitionError(
            "本機辨識模型無法載入。首次使用請確認網路可下載模型，再重新送出照片。"
        )

    monkeypatch.setattr(equipment_recognition, "_load_classifier", fail_to_load)

    with pytest.raises(EquipmentRecognitionError, match="本機辨識模型無法載入"):
        identify_equipment(_jpeg())
