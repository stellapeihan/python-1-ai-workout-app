import base64
import json
from io import BytesIO

import pytest
from PIL import Image

import equipment_recognition
from equipment_recognition import EquipmentRecognitionError, identify_equipment


def _jpeg_with_metadata():
    image = Image.new("RGB", (32, 24), color=(120, 80, 40))
    exif = Image.Exif()
    exif[270] = "private metadata"
    output = BytesIO()
    image.save(output, format="JPEG", exif=exif)
    return output.getvalue()


class FakeResponse:
    def __init__(self, result):
        self.result = result

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self):
        return json.dumps(self.result).encode("utf-8")


def test_identify_equipment_sends_stripped_photo_and_parses_result(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-api-key")
    request_data = {}

    def fake_urlopen(request, timeout):
        request_data["request"] = request
        request_data["timeout"] = timeout
        return FakeResponse({
            "output": [{
                "type": "message",
                "content": [{
                    "type": "output_text",
                    "text": json.dumps({
                        "equipment_id": "leg_press",
                        "reason": "可見座椅與大型踏板。",
                    }),
                }],
            }],
        })

    monkeypatch.setattr(equipment_recognition, "urlopen", fake_urlopen)
    result = identify_equipment(_jpeg_with_metadata())

    assert result == {
        "equipment_id": "leg_press",
        "reason": "可見座椅與大型踏板。",
    }
    request = request_data["request"]
    payload = json.loads(request.data)
    assert request.full_url == equipment_recognition.API_URL
    assert request.get_header("Authorization") == "Bearer test-api-key"
    assert payload["store"] is False
    assert payload["model"] == "gpt-4o-mini"
    assert payload["text"]["format"]["schema"]["properties"]["equipment_id"]["enum"] == [
        "dumbbell", "leg_press", "lat_pulldown", None,
    ]

    data_url = payload["input"][0]["content"][1]["image_url"]
    sent_image = base64.b64decode(data_url.split(",", 1)[1])
    with Image.open(BytesIO(sent_image)) as image:
        assert image.format == "JPEG"
        assert not image.getexif()
    assert "private metadata" not in request.data.decode("utf-8")
    assert request_data["timeout"] == 30


def test_identify_equipment_requires_an_api_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(EquipmentRecognitionError, match="尚未設定 API 金鑰"):
        identify_equipment(_jpeg_with_metadata())


def test_identify_equipment_rejects_non_image_data(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-api-key")

    with pytest.raises(EquipmentRecognitionError, match="無法讀取這張照片"):
        identify_equipment(b"not an image")


def test_identify_equipment_rejects_unsupported_model_results(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-api-key")

    def fake_urlopen(request, timeout):
        return FakeResponse({
            "output": [{
                "type": "message",
                "content": [{
                    "type": "output_text",
                    "text": json.dumps({
                        "equipment_id": "unknown_equipment",
                        "reason": "看起來像器材。",
                    }),
                }],
            }],
        })

    monkeypatch.setattr(equipment_recognition, "urlopen", fake_urlopen)
    with pytest.raises(EquipmentRecognitionError, match="不支援的器材結果"):
        identify_equipment(_jpeg_with_metadata())
