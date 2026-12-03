import sqlite3
from datetime import datetime, timedelta, timezone
from io import BytesIO

import pytest

from app import app as flask_app
from plan_generator import PlanInput, apply_adjustment, generate_plan, suggest_adjustment


@pytest.fixture()
def client(tmp_path):
    flask_app.config.update(
        TESTING=True,
        SECRET_KEY="test-secret",
        PLAN_HISTORY_DATABASE=str(tmp_path / "plan_history.sqlite3"),
    )
    with flask_app.test_client() as client:
        yield client


def test_index_shows_equipment(client):
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "啞鈴" in body
    assert "腿推機" in body
    assert "滑輪下拉機" in body


def test_index_shows_trial_metrics_and_roadmap(client):
    resp = client.get("/")
    body = resp.get_data(as_text=True)

    assert resp.status_code == 200
    for metric in ("搜尋效率", "課表可執行度", "安全信心度", "調整合理性"):
        assert metric in body
    for phase in ("Phase 1｜規劃中", "Phase 2｜後續評估", "Phase 3｜合作洽詢"):
        assert phase in body
    assert "尚未完成實地試用" in body
    assert "匿名與資料最小化" in body
    assert "5 位中央大學同學" in body
    assert "2–3 項器材" in body
    assert "不以單日體重判定" in body
    assert "體育室與體適能中心" in body


def test_search_by_name(client):
    resp = client.get("/?q=啞鈴")
    body = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "/equipment/dumbbell" in body
    assert "/equipment/leg_press" not in body
    assert "/equipment/lat_pulldown" not in body

def test_equipment_detail_has_safety_and_review(client):
    resp = client.get("/equipment/dumbbell")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "審閱狀態" in body
    assert "示範草稿 - 尚未經專業審閱" in body
    assert "停止訓練" in body or "立即停止" in body
    assert "替代" in body
    assert "/plan?equipment=dumbbell" in body


def test_equipment_link_prefills_plan_equipment(client):
    resp = client.get("/plan?equipment=leg_press")
    body = resp.get_data(as_text=True)

    assert resp.status_code == 200
    assert 'value="leg_press" checked' in body
    assert 'value="dumbbell" checked' not in body


def test_equipment_not_found(client):
    resp = client.get("/equipment/unknown")
    assert resp.status_code == 404


def test_identify_get(client):
    resp = client.get("/identify")
    assert resp.status_code == 200
    assert "輔助辨識" in resp.get_data(as_text=True)
    assert "照片會傳送至 OpenAI API" in resp.get_data(as_text=True)


def test_identify_post_without_file(client):
    resp = client.post("/identify", data={}, follow_redirects=True)
    assert resp.status_code == 200
    assert "請選擇一張器材照片" in resp.get_data(as_text=True)


def test_identify_upload_shows_equipment_suggestion(client, monkeypatch):
    monkeypatch.setattr(
        "app.identify_equipment",
        lambda image_data: {
            "equipment_id": "dumbbell",
            "reason": "照片中可見手持短柄重量。",
        },
    )
    resp = client.post("/identify", data={
        "photo": (BytesIO(b"image-bytes"), "dumbbell.jpg", "image/jpeg"),
        "privacy_consent": "yes",
    }, content_type="multipart/form-data", follow_redirects=True)
    body = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "可能是：啞鈴" in body
    assert "照片中可見手持短柄重量" in body
    assert "確認並查看啞鈴教學" in body
    assert "我確認是腿推機" in body
    assert "我確認是滑輪下拉機" in body


def test_identify_upload_falls_back_when_equipment_is_unclear(client, monkeypatch):
    monkeypatch.setattr(
        "app.identify_equipment",
        lambda image_data: {"equipment_id": None, "reason": "照片中的器材不完整。"},
    )
    resp = client.post("/identify", data={
        "photo": (BytesIO(b"image-bytes"), "unknown.png", "image/png"),
        "privacy_consent": "yes",
    }, content_type="multipart/form-data", follow_redirects=True)
    body = resp.get_data(as_text=True)

    assert "目前無法從照片可靠辨識器材" in body
    assert "照片中的器材不完整" in body
    assert "我確認是啞鈴" in body


def test_identify_requires_explicit_photo_consent(client, monkeypatch):
    def recognition_should_not_run(image_data):
        raise AssertionError("Recognition must not run without consent")

    monkeypatch.setattr("app.identify_equipment", recognition_should_not_run)
    resp = client.post("/identify", data={
        "photo": (BytesIO(b"image-bytes"), "dumbbell.jpg", "image/jpeg"),
    }, content_type="multipart/form-data", follow_redirects=True)

    assert "請先閱讀照片傳送說明並勾選同意" in resp.get_data(as_text=True)


def test_identify_rejects_non_image_upload(client):
    resp = client.post("/identify", data={
        "photo": (BytesIO(b"not-an-image"), "notes.txt", "text/plain"),
        "privacy_consent": "yes",
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "目前只支援 JPG、PNG 或 WebP" in resp.get_data(as_text=True)


def test_identify_reports_invalid_image_data(client):
    resp = client.post("/identify", data={
        "photo": (BytesIO(b"not-an-image"), "photo.jpg", "image/jpeg"),
        "privacy_consent": "yes",
    }, content_type="multipart/form-data", follow_redirects=True)

    assert "無法讀取這張照片" in resp.get_data(as_text=True)


def test_plan_generation_route(client):
    resp = client.post("/plan", data={
        "goal": "habit",
        "experience": "beginner",
        "days_per_week": "2",
        "minutes_per_session": "30",
        "location": "中央大學校內健身房",
        "equipment": ["dumbbell", "bodyweight"],
        "preferences": "",
        "limitations": "",
        "review_period": "",
    })
    assert resp.status_code == 302
    plan_page = client.get(resp.headers["Location"])
    body = plan_page.get_data(as_text=True)
    assert "你的基礎課表" in body
    assert "不保證特定成果" in body
    assert "立即停止" in body


def test_plan_history_is_browser_scoped_and_excludes_limitations(client):
    client.post("/plan", data={
        "goal": "habit",
        "experience": "beginner",
        "days_per_week": "2",
        "minutes_per_session": "30",
        "equipment": ["dumbbell"],
        "limitations": "膝蓋不適",
    })

    history_response = client.get("/plan/history")
    body = history_response.get_data(as_text=True)
    assert history_response.status_code == 200
    assert "建立運動習慣課表" in body
    assert "膝蓋不適" not in body
    with client.session_transaction() as session_data:
        assert "limitations" not in session_data["last_form"]
        assert session_data["last_plan"]["limitations_note"] is not None

    with flask_app.test_client() as another_browser:
        other_history = another_browser.get("/plan/history").get_data(as_text=True)
    assert "最近 90 天還沒有課表歷史" in other_history


def test_plan_history_expires_after_90_days_and_supports_export_and_delete(client):
    client.post("/plan", data={
        "goal": "habit",
        "experience": "beginner",
        "days_per_week": "2",
        "minutes_per_session": "30",
        "equipment": ["dumbbell"],
    })
    export_response = client.get("/plan/history/export")
    assert export_response.mimetype == "application/json"
    assert "attachment" in export_response.headers["Content-Disposition"]
    exported_history = export_response.get_json()
    assert exported_history["retention_days"] == 90
    assert exported_history["records"][0]["plan"]["goal"] == "建立運動習慣"

    history_cookie = client.get_cookie("ncu_plan_history_id")
    old_timestamp = (datetime.now(timezone.utc) - timedelta(days=91)).isoformat(
        timespec="seconds"
    )
    with sqlite3.connect(flask_app.config["PLAN_HISTORY_DATABASE"]) as connection:
        connection.execute(
            "UPDATE plan_history SET created_at = ? WHERE browser_id = ?",
            (old_timestamp, history_cookie.value),
        )

    history_page = client.get("/plan/history")
    assert "最近 90 天還沒有課表歷史" in history_page.get_data(as_text=True)

    client.post("/plan", data={
        "goal": "habit",
        "experience": "beginner",
        "days_per_week": "2",
        "minutes_per_session": "30",
        "equipment": ["dumbbell"],
    })
    delete_response = client.post("/plan/history/delete")
    assert delete_response.status_code == 302
    empty_history = client.get(delete_response.headers["Location"])
    assert "最近 90 天還沒有課表歷史" in empty_history.get_data(as_text=True)


def test_plan_generator_limitations_note():
    plan = generate_plan(PlanInput(
        goal="habit", experience="beginner", days_per_week=2,
        minutes_per_session=30, location="NCU", equipment=["bodyweight"],
        preferences="", limitations="膝蓋不適", review_period="",
    ))
    assert plan["limitations_note"] is not None
    assert "不構成醫療建議" in plan["limitations_note"]


def test_adjustment_is_conservative_and_requires_confirmation():
    result = suggest_adjustment({
        "difficulty": "too_easy",
        "completed": "yes",
        "time_change": "same",
        "equipment_change": "same",
        "discomfort": "",
    })
    assert result["require_confirm"] is True
    joined = "\n".join(result["suggestions"])
    assert "連續兩次" in joined
    assert "不要在單次回饋後大幅增加" in joined


def test_adjustment_discomfort_is_safety_first():
    result = suggest_adjustment({
        "difficulty": "too_hard",
        "completed": "partial",
        "time_change": "same",
        "equipment_change": "same",
        "discomfort": "肩膀痛",
    })
    assert result["safety_first"] is True
    assert any("停止" in s for s in result["suggestions"])
    assert any("不提供診斷" in s for s in result["suggestions"])


def test_discomfort_feedback_does_not_store_the_submitted_text(client):
    client.post("/plan", data={
        "goal": "habit",
        "experience": "beginner",
        "days_per_week": "2",
        "minutes_per_session": "30",
        "equipment": ["dumbbell"],
    })
    client.post("/plan/feedback", data={
        "difficulty": "too_hard",
        "completed": "partial",
        "discomfort": "膝蓋非常痛",
    })

    with client.session_transaction() as session_data:
        assert session_data["pending_feedback"]["discomfort"] == "reported"
        assert "膝蓋非常痛" not in str(dict(session_data))


def test_discomfort_feedback_only_offers_confirmed_pause_and_cannot_keep_plan(client):
    client.post("/plan", data={
        "goal": "habit",
        "experience": "beginner",
        "days_per_week": "2",
        "minutes_per_session": "30",
        "equipment": ["dumbbell"],
    })
    feedback_response = client.post("/plan/feedback", data={
        "difficulty": "too_hard",
        "completed": "partial",
        "discomfort": "膝蓋不適",
    })
    body = client.get(feedback_response.headers["Location"]).get_data(as_text=True)

    assert "請先停止引起不適的動作" in body
    assert "確認暫停本課表主要動作" in body
    assert "保留原課表" not in body
    assert "reported</textarea>" not in body

    client.post("/plan/adjustment", data={"decision": "keep"})
    with client.session_transaction() as session_data:
        assert session_data["last_plan"]["sessions"][0]["main"]
        assert "pending_adjustment" in session_data

    client.post("/plan/adjustment", data={"decision": "apply"})
    with client.session_transaction() as session_data:
        assert session_data["last_plan"]["sessions"][0]["main"] == []


def test_adjustment_only_changes_plan_after_user_confirms(client):
    plan_response = client.post("/plan", data={
        "goal": "habit",
        "experience": "beginner",
        "days_per_week": "2",
        "minutes_per_session": "30",
        "equipment": ["dumbbell", "leg_press", "lat_pulldown"],
    })
    assert plan_response.status_code == 302
    with client.session_transaction() as session_data:
        original_sets = session_data["last_plan"]["sessions"][0]["main"][0]["sets"]
        assert original_sets == 2

    feedback_response = client.post("/plan/feedback", data={
        "difficulty": "too_hard",
        "completed": "partial",
        "time_change": "same",
        "equipment_change": "same",
        "discomfort": "",
    })
    assert feedback_response.status_code == 302
    feedback_page = client.get(feedback_response.headers["Location"])
    assert "確認套用調整建議" in feedback_page.get_data(as_text=True)
    with client.session_transaction() as session_data:
        assert session_data["last_plan"]["sessions"][0]["main"][0]["sets"] == original_sets
        assert "pending_adjustment" in session_data

    applied_response = client.post("/plan/adjustment", data={"decision": "apply"})
    assert applied_response.status_code == 302
    with client.session_transaction() as session_data:
        updated_plan = session_data["last_plan"]
        assert updated_plan["sessions"][0]["main"][0]["sets"] == 1
        assert "pending_adjustment" not in session_data

    plan_page = client.get("/plan").get_data(as_text=True)
    assert "已依確認的回饋套用保守調整" in plan_page
    assert "1 組" in plan_page
    history_page = client.get("/plan/history").get_data(as_text=True)
    assert "新產生" in history_page
    assert "使用者確認調整" in history_page


def test_keeping_original_plan_discards_pending_adjustment(client):
    client.post("/plan", data={
        "goal": "habit",
        "experience": "beginner",
        "days_per_week": "2",
        "minutes_per_session": "30",
        "equipment": ["dumbbell"],
    })
    client.post("/plan/feedback", data={"difficulty": "too_hard"})
    client.post("/plan/adjustment", data={"decision": "keep"})

    with client.session_transaction() as session_data:
        assert session_data["last_plan"]["sessions"][0]["main"][0]["sets"] == 2
        assert "pending_adjustment" not in session_data
        assert session_data["adjustment_applied"] == "已保留原課表，尚未套用任何調整。"


def test_confirming_discomfort_pauses_plan_movements():
    plan = generate_plan(PlanInput(
        goal="habit", experience="beginner", days_per_week=2,
        minutes_per_session=30, location="NCU", equipment=["bodyweight"],
        preferences="", limitations="", review_period="",
    ))
    adjusted = apply_adjustment(plan, {"discomfort": "肩膀痛"})

    assert plan["sessions"][0]["main"]
    assert adjusted["sessions"][0]["main"] == []
    assert "已暫停" in adjusted["adjustment_note"]
