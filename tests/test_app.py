import json
import sqlite3
from datetime import datetime, timedelta, timezone
from io import BytesIO
import sqlite3

import pytest
from PIL import Image

from app import app as flask_app
from image_recognition import ImageModelUnavailable
from plan_generator import PlanInput, apply_adjustment, generate_plan, suggest_adjustment


@pytest.fixture()
def client(tmp_path):
    flask_app.config.update(
        TESTING=True,
        SECRET_KEY="test-secret",
        WORKOUT_LOG_DATABASE=str(tmp_path / "workout_logs.sqlite3"),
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
    assert 'id="searchTimeStatus"' in body
    assert 'name="purpose"' in body
    assert "第一次進健身房？先照這三步" in body
    assert "不知道器材名稱？拍照找器材" in body
    assert 'href="/identify"' in body
    assert "確認後就能直接查看使用教學與安全提醒" in body
    assert 'src="/static/images/dumbbell-photo.png" alt="啞鈴器材照片"' in body
    assert 'src="/static/images/leg-press-photo.png" alt="腿推機器材照片"' in body
    assert 'src="/static/images/lat-pulldown-photo.png" alt="滑輪下拉機器材照片"' in body


def test_index_shows_trial_metrics_and_roadmap(client):
    resp = client.get("/")
    body = resp.get_data(as_text=True)

    assert resp.status_code == 200
    for metric in ("搜尋效率", "課表可執行度", "安全信心度", "調整合理性"):
        assert metric in body
    for phase in ("Phase 1｜目前原型", "Phase 2｜後續評估", "Phase 3｜合作洽詢"):
        assert phase in body
    assert 'id="pilot-metrics-source-status"' in body
    assert "home_pilot_metrics.js" in body
    assert "輸入或更新五人試用回覆" in body
    assert "尚未完成實地試用" in body
    assert "匿名與資料最小化" in body
    assert "5 位中央大學同學" in body
    assert "2–3 項器材" in body
    assert "不以單日體重判定" in body
    assert "體育室與體適能中心" in body


def test_roadmap_email_forms_and_routes_are_removed(client):
    body = client.get("/").get_data(as_text=True)

    assert "Phase 2｜後續評估" in body
    assert "Phase 3｜合作洽詢" in body
    assert "設施擴充通知 Email 群發" not in body
    assert "新生健身房邀請 Email 群發" not in body
    assert 'name="recipients"' not in body
    assert client.post("/roadmap/email-preview").status_code == 404
    assert client.post("/roadmap/email-send").status_code == 404


def test_phase_one_feedback_is_saved_without_identifying_user(client):
    response = client.post(
        "/feedback",
        data={"feedback": "希望新增更多器材使用教學。"},
        follow_redirects=True,
    )
    database_path = flask_app.config["WORKOUT_LOG_DATABASE"]
    with sqlite3.connect(database_path) as connection:
        rows = connection.execute(
            "SELECT feedback FROM phase_feedback"
        ).fetchall()

    assert response.status_code == 200
    assert "謝謝提供意見，已匿名保存" in response.get_data(as_text=True)
    assert rows == [("希望新增更多器材使用教學。",)]


def test_phase_one_feedback_rejects_empty_and_overlong_messages(client):
    client.post("/feedback", data={"feedback": "有效意見"})
    empty_response = client.post("/feedback", data={"feedback": "   "})
    long_response = client.post("/feedback", data={"feedback": "意" * 1001})

    assert empty_response.status_code == 302
    assert long_response.status_code == 302
    with sqlite3.connect(flask_app.config["WORKOUT_LOG_DATABASE"]) as connection:
        count = connection.execute("SELECT COUNT(*) FROM phase_feedback").fetchone()[0]
    assert count == 1


def test_search_efficiency_calculator_is_available(client):
    resp = client.get("/")
    body = resp.get_data(as_text=True)

    assert resp.status_code == 200
    assert 'id="search-time-before"' in body
    assert 'id="search-time-after"' in body
    assert 'id="search-efficiency-result"' in body
    assert "搜尋時間縮短" in body
    assert "搜尋耗時增加" in body


def test_plan_completion_calculator_is_available(client):
    resp = client.get("/")
    body = resp.get_data(as_text=True)

    assert resp.status_code == 200
    assert 'id="completed-plan-users"' in body
    assert 'id="plan-completion-result"' in body
    assert "第一份個人化課表完成率" in body


def test_safety_confidence_calculator_is_available(client):
    resp = client.get("/")
    body = resp.get_data(as_text=True)

    assert resp.status_code == 200
    assert 'id="safety-confidence-calculator"' in body
    assert 'id="operation-confidence-1"' in body
    assert 'id="process-understanding-5"' in body
    assert 'id="safety-confidence-result"' in body
    assert "不是 AI 對器材或動作安全性的評分" in body
    assert "安全信心度：" in body
    assert "總分 ${totalScore} / 50" in body


def test_adjustment_reasonableness_calculator_is_available(client):
    resp = client.get("/")
    body = resp.get_data(as_text=True)

    assert resp.status_code == 200
    assert 'id="adjustment-reasonableness-calculator"' in body
    assert 'id="adjustment-agree-count"' in body
    assert 'id="adjustment-evaluated-count"' in body
    assert 'id="adjustment-reasonableness-result"' in body
    assert "認同人數不可多於實際評估人數" in body
    assert "調整建議認同比例" in body


def test_search_by_name(client):
    resp = client.get("/?q=啞鈴")
    body = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "/equipment/dumbbell" in body
    assert "/equipment/leg_press" not in body
    assert "/equipment/lat_pulldown" not in body


@pytest.mark.parametrize(
    ("query", "equipment_id"),
    [
        ("Dumbbell", "dumbbell"),
        ("DUMBBELLS", "dumbbell"),
        ("free weights", "dumbbell"),
        ("Leg Press Machine", "leg_press"),
        ("leg-press", "leg_press"),
        ("坐姿腿推機", "leg_press"),
        ("Lat Pull Down", "lat_pulldown"),
        ("cable-lat pulldown", "lat_pulldown"),
        ("高位下拉機", "lat_pulldown"),
    ],
)
def test_search_by_bilingual_equipment_name(client, query, equipment_id):
    body = client.get("/", query_string={"q": query}).get_data(as_text=True)
    assert f"/equipment/{equipment_id}" in body
    for other_id in {"dumbbell", "leg_press", "lat_pulldown"} - {equipment_id}:
        assert f"/equipment/{other_id}" not in body


def test_search_by_training_purpose(client):
    resp = client.get("/?purpose=建立運動習慣")
    body = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "/equipment/dumbbell" in body
    assert "/equipment/leg_press" not in body
    assert "/equipment/lat_pulldown" not in body


def test_search_query_matches_muscle_and_purpose(client):
    body = client.get("/?q=背部").get_data(as_text=True)
    assert "/equipment/lat_pulldown" in body
    assert "/equipment/leg_press" not in body


def test_equipment_detail_has_safety_and_review(client):
    resp = client.get("/equipment/dumbbell")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "審閱狀態" in body
    assert "示範草稿 - 尚未經專業審閱" in body
    assert "資料來源與整理方式" in body
    assert "https://exrx.net/WeightExercises/Quadriceps/DBLunge" in body
    assert "本頁內容為示範摘要，非逐字翻譯" in body
    assert "停止訓練" in body or "立即停止" in body
    assert "替代" in body
    assert "/plan?equipment=dumbbell" in body


def test_each_equipment_detail_has_a_relevant_reference(client):
    references = {
        "leg_press": "https://exrx.net/WeightExercises/Quadriceps/SL45LegPress",
        "lat_pulldown": "https://exrx.net/WeightExercises/LatissimusDorsi/CBFrontPulldown",
    }

    for equipment_id, source_url in references.items():
        response = client.get(f"/equipment/{equipment_id}")
        assert response.status_code == 200
        assert source_url in response.get_data(as_text=True)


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
    body = resp.get_data(as_text=True)
    assert "輔助辨識" in body
    assert 'id="camera-start"' in body
    assert 'id="camera-capture"' in body
    assert 'id="photo"' in body
    assert "一次只拍一個主要器材" in body
    assert "不會逐一偵測" in body
    assert 'id="manual-confirmation"' in body
    assert 'id="manual-equipment"' in body
    assert 'id="manual-confirm" type="button" disabled' in body
    assert 'value="dumbbell">啞鈴</option>' in body
    assert "identify_camera.js" in body
    assert 'id="identify-submit"' in body
    assert 'id="identify-status"' in body
    assert "identify_upload.js" in body


def test_identify_post_without_file(client):
    resp = client.post("/identify", data={}, follow_redirects=True)
    assert resp.status_code == 200
    assert "請選擇一張器材照片" in resp.get_data(as_text=True)


def test_identify_upload_shows_only_top_local_model_candidate(client, monkeypatch):
    monkeypatch.setattr("app.identify_equipment", lambda image: [
        {"equipment_id": "dumbbell", "name": "啞鈴", "score": 0.72},
    ])
    image = BytesIO()
    Image.new("RGB", (16, 16), color="gray").save(image, format="PNG")
    image.seek(0)

    resp = client.post("/identify", data={
        "photo": (image, "equipment.png", "image/png"),
    }, content_type="multipart/form-data", follow_redirects=True)
    body = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "模型候選結果，請對照器材照片後確認" in body
    assert "模型候選" in body
    assert "候選相對匹配分數（排序參考，非正確率）：72.0%" in body
    assert "我確認是啞鈴，查看教學" in body
    assert body.count('class="prediction-card"') == 1
    assert 'class="prediction-grid"' in body
    assert 'src="/static/images/dumbbell-photo.png" alt="啞鈴器材照片"' in body


def test_identify_shows_equipment_comparison_photo_and_attribution(client, monkeypatch):
    monkeypatch.setattr("app.identify_equipment", lambda image: [
        {"equipment_id": "leg_press", "name": "腿推機", "score": 0.72},
    ])
    image = BytesIO()
    Image.new("RGB", (16, 16), color="gray").save(image, format="PNG")
    image.seek(0)

    resp = client.post("/identify", data={
        "photo": (image, "equipment.png", "image/png"),
    }, content_type="multipart/form-data", follow_redirects=True)
    body = resp.get_data(as_text=True)

    assert resp.status_code == 200
    assert "腿推機器材照片對照" in body
    assert body.count('class="prediction-gallery-image"') == 2
    assert "器材照片" in body
    assert "補充對照照片" in body
    assert "500px-Girl_playing_weights_with_legs_on_the_exercise_machine.jpg" in body
    assert "照片來源：Nenad Stojkovic" in body
    assert "CC BY 2.0" in body
    assert "https://creativecommons.org/licenses/by/2.0/" in body
    assert "https://commons.wikimedia.org/wiki/File:Girl_playing_weights_with_legs_on_the_exercise_machine.jpg" in body


def test_identify_displays_two_candidates_when_model_is_uncertain(client, monkeypatch):
    monkeypatch.setattr("app.identify_equipment", lambda image: [
        {"equipment_id": None, "name": "其他／不在示範範圍", "score": 0.48},
        {"equipment_id": "leg_press", "name": "腿推機", "score": 0.42},
    ])
    image = BytesIO()
    Image.new("RGB", (16, 16), color="gray").save(image, format="PNG")
    image.seek(0)

    resp = client.post("/identify", data={
        "photo": (image, "equipment.png", "image/png"),
    }, content_type="multipart/form-data", follow_redirects=True)
    body = resp.get_data(as_text=True)

    assert resp.status_code == 200
    assert "模型無法明確區分以下候選" in body
    assert "腿推機" in body
    assert "其他／不在示範範圍" in body


def test_identify_does_not_show_equipment_candidate_when_other_is_clear(
    client, monkeypatch
):
    monkeypatch.setattr("app.identify_equipment", lambda image: [
        {
            "equipment_id": None,
            "name": "其他／不在示範範圍",
            "score": 0.732,
        },
    ])
    image = BytesIO()
    Image.new("RGB", (16, 16), color="gray").save(image, format="PNG")
    image.seek(0)

    resp = client.post("/identify", data={
        "photo": (image, "homework.png", "image/png"),
    }, content_type="multipart/form-data", follow_redirects=True)
    body = resp.get_data(as_text=True)

    assert resp.status_code == 200
    assert "照片較符合「其他／不在示範範圍」" in body
    assert "模型未將照片判為已收錄器材" in body
    assert "查看啞鈴教學" not in body


def test_identify_rejects_oversized_upload(client):
    resp = client.post("/identify", data={
        "photo": (BytesIO(b"x" * (10 * 1024 * 1024 + 1)), "large.png", "image/png"),
    }, content_type="multipart/form-data")

    assert resp.status_code == 413
    assert "照片檔案不可超過 10 MB" in resp.get_data(as_text=True)


def test_oversized_plan_request_does_not_render_identify_page(client, monkeypatch):
    monkeypatch.setitem(flask_app.config, "MAX_CONTENT_LENGTH", 128)
    resp = client.post("/plan", data={"preferences": "x" * 1024})

    assert resp.status_code == 413
    assert "拍照輔助辨識" not in resp.get_data(as_text=True)


def test_identify_reports_invalid_image_bytes(client):
    resp = client.post("/identify", data={
        "photo": (BytesIO(b"not-an-image"), "broken.png", "image/png"),
    }, content_type="multipart/form-data", follow_redirects=True)

    assert "無法讀取這張圖片" in resp.get_data(as_text=True)


def test_identify_reports_local_model_unavailable(client, monkeypatch):
    def fail_model(image):
        raise ImageModelUnavailable("本機模型尚未下載。")

    monkeypatch.setattr("app.identify_equipment", fail_model)
    image = BytesIO()
    Image.new("RGB", (16, 16), color="gray").save(image, format="PNG")
    image.seek(0)
    resp = client.post("/identify", data={
        "photo": (image, "equipment.png", "image/png"),
    }, content_type="multipart/form-data", follow_redirects=True)

    assert "本機模型尚未下載" in resp.get_data(as_text=True)


def test_identify_rejects_non_image_upload(client):
    resp = client.post("/identify", data={
        "photo": (BytesIO(b"not-an-image"), "notes.txt", "text/plain"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "目前只支援 JPG、PNG 或 WebP" in resp.get_data(as_text=True)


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
    assert "訓練紀錄與每週進度" in body
    assert "記錄這次訓練" in body
    assert 'id="logWeight"' in body
    assert 'id="logSets"' in body
    assert 'id="logReps"' in body
    assert 'id="logDifficulty"' in body


def test_pilot_feedback_page_renders_anonymous_evaluation_form(client):
    resp = client.get("/pilot-feedback")
    body = resp.get_data(as_text=True)

    assert resp.status_code == 200
    assert "五人試用回饋" in body
    assert "P1–P5" in body
    assert "不填姓名或健康資料" in body
    assert 'id="pilotFeedbackForm"' in body
    assert 'id="exportPilotFeedback"' in body
    assert 'id="pilotFeedbackRows"' in body
    assert "pilot_feedback.js" in body


def test_workout_completion_is_saved_and_shown_in_history(client):
    client.post("/plan", data={
        "goal": "habit",
        "experience": "beginner",
        "days_per_week": "2",
        "minutes_per_session": "30",
        "equipment": ["dumbbell", "leg_press", "lat_pulldown"],
    })
    with client.session_transaction() as session_data:
        planned_exercises = len(session_data["last_plan"]["sessions"][0]["main"])
    assert planned_exercises > 0

    response = client.post("/plan/complete", data={
        "session_index": "0",
        "trial_code": "P01",
        "difficulty": "just_right",
        "completed_exercises": [str(index) for index in range(planned_exercises)],
    }, follow_redirects=True)
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "完整完成" in body
    assert f"{planned_exercises}/{planned_exercises}" in body
    assert "100%" in body
    assert "P01 的課表完成紀錄" in body


def test_workout_completion_rejects_unknown_trial_code(client):
    client.post("/plan", data={
        "goal": "habit",
        "experience": "beginner",
        "days_per_week": "2",
        "minutes_per_session": "30",
        "equipment": ["dumbbell"],
    })

    response = client.post("/plan/complete", data={
        "session_index": "0",
        "trial_code": "P06",
        "difficulty": "just_right",
        "completed_exercises": ["0"],
    }, follow_redirects=True)

    assert "請選擇有效的匿名試用代碼" in response.get_data(as_text=True)


def test_workout_completion_saves_reason_categories_and_migrates_existing_db(client):
    database_path = flask_app.config["WORKOUT_LOG_DATABASE"]
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE workout_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trial_code TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                session_day TEXT NOT NULL,
                planned_exercises INTEGER NOT NULL,
                completed_exercises INTEGER NOT NULL,
                difficulty TEXT NOT NULL
            )
            """
        )

    client.post("/plan", data={
        "goal": "habit",
        "experience": "beginner",
        "days_per_week": "2",
        "minutes_per_session": "30",
        "equipment": ["dumbbell", "leg_press", "lat_pulldown"],
    })
    with client.session_transaction() as session_data:
        planned_exercises = len(session_data["last_plan"]["sessions"][0]["main"])
    assert planned_exercises > 0

    response = client.post("/plan/complete", data={
        "session_index": "0",
        "trial_code": "P02",
        "difficulty": "too_hard",
        "completion_reasons": ["equipment_unavailable", "instructions_unclear"],
    }, follow_redirects=True)

    assert response.status_code == 200
    assert "器材不可用、說明不清楚" in response.get_data(as_text=True)
    with sqlite3.connect(database_path) as connection:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(workout_logs)")
        }
        saved_reasons = connection.execute(
            "SELECT completion_reasons FROM workout_logs WHERE trial_code = ?",
            ("P02",),
        ).fetchone()[0]

    assert "completion_reasons" in columns
    assert json.loads(saved_reasons) == ["equipment_unavailable", "instructions_unclear"]


def test_workout_completion_rejects_unknown_reason(client):
    client.post("/plan", data={
        "goal": "habit",
        "experience": "beginner",
        "days_per_week": "2",
        "minutes_per_session": "30",
        "equipment": ["dumbbell"],
    })

    response = client.post("/plan/complete", data={
        "session_index": "0",
        "trial_code": "P01",
        "difficulty": "just_right",
        "completion_reasons": ["medical_details"],
    }, follow_redirects=True)

    assert "完成原因選項無效" in response.get_data(as_text=True)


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


def test_discomfort_feedback_does_not_store_free_text_or_keep_original_plan(client):
    client.post("/plan", data={
        "goal": "habit",
        "experience": "beginner",
        "days_per_week": "2",
        "minutes_per_session": "30",
        "equipment": ["dumbbell"],
    })
    symptom_details = "肩膀痛，晚上也會痛"
    feedback_response = client.post("/plan/feedback", data={
        "difficulty": "too_hard",
        "completed": "partial",
        "time_change": "same",
        "equipment_change": "same",
        "discomfort": symptom_details,
    })

    with client.session_transaction() as session_data:
        assert session_data["pending_feedback"]["discomfort"] == "reported"
        assert symptom_details not in str(session_data)

    feedback_page = client.get(feedback_response.headers["Location"])
    body = feedback_page.get_data(as_text=True)
    assert "安全優先" in body
    assert symptom_details not in body
    assert "確認暫停本課表主要動作" in body
    assert "保留原課表" not in body
    assert '<textarea id="discomfort" name="discomfort"' in body
    assert "reported</textarea>" not in body

    keep_response = client.post("/plan/adjustment", data={"decision": "keep"})
    assert keep_response.status_code == 302
    with client.session_transaction() as session_data:
        assert "pending_adjustment" in session_data
        assert "pending_feedback" in session_data
        assert any(
            session_plan["main"] for session_plan in session_data["last_plan"]["sessions"]
        )
        assert session_data["adjustment_applied"].startswith("回報不適")

    apply_response = client.post("/plan/adjustment", data={"decision": "apply"})
    assert apply_response.status_code == 302
    with client.session_transaction() as session_data:
        assert all(
            not session_plan["main"]
            for session_plan in session_data["last_plan"]["sessions"]
        )
        assert "pending_feedback" not in session_data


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
