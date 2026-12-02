from io import BytesIO
import sqlite3

import pytest

from app import app as flask_app
from plan_generator import PlanInput, apply_adjustment, generate_plan, suggest_adjustment


@pytest.fixture()
def client(tmp_path):
    flask_app.config.update(
        TESTING=True,
        SECRET_KEY="test-secret",
        WORKOUT_LOG_DATABASE=str(tmp_path / "workout_logs.sqlite3"),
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


def test_index_shows_trial_metrics_and_roadmap(client):
    resp = client.get("/")
    body = resp.get_data(as_text=True)

    assert resp.status_code == 200
    for metric in ("搜尋效率", "課表可執行度", "安全信心度", "調整合理性"):
        assert metric in body
    for phase in ("Phase 1", "Phase 2", "Phase 3"):
        assert phase in body
    assert "5 位使用者" in body
    assert "2–3 項器材教學與課表原型" in body
    assert "不以單日體重判定" in body
    assert "體育室與體適能中心" in body


def test_roadmap_email_forms_require_authorized_bulk_lists(client):
    body = client.get("/").get_data(as_text=True)

    assert 'name="recipients"' in body
    assert body.count('name="dispatch_token"') == 2
    assert "已授權收件人 Email 名單" in body
    assert "最多 1000 人" in body
    assert "先預覽收件數與內容，再由管理者確認寄送" in body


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


@pytest.mark.parametrize(
    ("phase", "topic", "expected_subject"),
    [
        ("facility", "新增飛輪", "中大健身房設施擴充通知：新增飛輪"),
        ("student_invitation", "新生體驗活動", "邀請參加中央大學健身房活動：新生體驗活動"),
    ],
)
def test_roadmap_email_preview_shows_authorized_bulk_recipient_count(
    client, monkeypatch, phase, topic, expected_subject
):
    monkeypatch.setenv("MAIL_DISPATCH_TOKEN", "test-dispatch-token")

    def fail_if_smtp_used(*args, **kwargs):
        raise AssertionError("Preview must not send email")

    monkeypatch.setattr("app.smtplib.SMTP", fail_if_smtp_used)
    response = client.post(
        "/roadmap/email-preview",
        data={
            "phase": phase,
            "topic": topic,
            "recipients": "student1@example.edu\nstudent2@example.edu",
            "dispatch_token": "test-dispatch-token",
        },
    )
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert expected_subject in body
    assert "收件人數：</strong>2 人" in body
    assert "st***1@example.edu" in body
    assert "確認並群發" in body
    assert "BCC 隱藏" in body


def test_roadmap_email_preview_rejects_invalid_recipient_and_bad_token(
    client, monkeypatch
):
    monkeypatch.setenv("MAIL_DISPATCH_TOKEN", "test-dispatch-token")
    response = client.post(
        "/roadmap/email-preview",
        data={
            "phase": "facility",
            "topic": "新增飛輪",
            "recipients": "not-an-email",
            "dispatch_token": "test-dispatch-token",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert "名單中有無效的 Email 地址" in response.get_data(as_text=True)

    bad_token_response = client.post(
        "/roadmap/email-preview",
        data={
            "phase": "facility",
            "topic": "新增飛輪",
            "recipients": "student@example.edu",
            "dispatch_token": "wrong-token",
        },
        follow_redirects=True,
    )
    assert "管理者寄送驗證碼錯誤" in bad_token_response.get_data(as_text=True)


def test_bulk_email_sends_only_after_explicit_confirmation_and_uses_bcc(
    client, monkeypatch
):
    monkeypatch.setenv("MAIL_DISPATCH_TOKEN", "test-dispatch-token")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.edu")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USERNAME", "sender@example.edu")
    monkeypatch.setenv("SMTP_PASSWORD", "test-password")
    monkeypatch.setenv("SMTP_FROM", "sender@example.edu")
    smtp_calls = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            smtp_calls.append(self)
            self.host = host
            self.port = port
            self.timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def ehlo(self):
            pass

        def starttls(self, context):
            pass

        def login(self, username, password):
            assert username == "sender@example.edu"
            assert password == "test-password"

        def send_message(self, message, from_addr, to_addrs):
            self.message = message
            self.from_addr = from_addr
            self.to_addrs = to_addrs
            return {}

    monkeypatch.setattr("app.smtplib.SMTP", FakeSMTP)
    recipients = "student1@example.edu\nstudent2@example.edu\nstudent1@example.edu"
    preview_response = client.post(
        "/roadmap/email-preview",
        data={
            "phase": "facility",
            "topic": "新增飛輪",
            "recipients": recipients,
            "dispatch_token": "test-dispatch-token",
        },
    )
    assert preview_response.status_code == 200
    assert smtp_calls == []

    send_response = client.post(
        "/roadmap/email-send",
        data={
            "phase": "facility",
            "topic": "新增飛輪",
            "recipients": recipients,
            "dispatch_token": "test-dispatch-token",
            "authorized": "yes",
        },
    )
    body = send_response.get_data(as_text=True)

    assert send_response.status_code == 200
    assert "郵件服務已接受寄送給 2 位收件人" in body
    assert len(smtp_calls) == 1
    assert smtp_calls[0].to_addrs == [
        "student1@example.edu",
        "student2@example.edu",
    ]
    assert smtp_calls[0].message["To"] == "Undisclosed recipients"
    assert smtp_calls[0].message["Bcc"] is None


def test_bulk_email_requires_authorization_and_enforces_batch_limit(
    client, monkeypatch
):
    monkeypatch.setenv("MAIL_DISPATCH_TOKEN", "test-dispatch-token")
    recipients = "\n".join(
        f"student{index}@example.edu" for index in range(1001)
    )
    response = client.post(
        "/roadmap/email-preview",
        data={
            "phase": "facility",
            "topic": "新增飛輪",
            "recipients": recipients,
            "dispatch_token": "test-dispatch-token",
        },
        follow_redirects=True,
    )
    assert "每批最多可寄送給 1000 位收件人" in response.get_data(as_text=True)

    unconfirmed_response = client.post(
        "/roadmap/email-send",
        data={
            "phase": "facility",
            "topic": "新增飛輪",
            "recipients": "student@example.edu",
            "dispatch_token": "test-dispatch-token",
        },
        follow_redirects=True,
    )
    assert "請確認你有權聯絡名單中的所有收件人" in (
        unconfirmed_response.get_data(as_text=True)
    )


def test_bulk_email_reports_missing_smtp_configuration(client, monkeypatch):
    monkeypatch.setenv("MAIL_DISPATCH_TOKEN", "test-dispatch-token")
    for setting in (
        "SMTP_HOST",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "SMTP_FROM",
    ):
        monkeypatch.delenv(setting, raising=False)

    response = client.post(
        "/roadmap/email-send",
        data={
            "phase": "student_invitation",
            "topic": "新生體驗活動",
            "recipients": "student@example.edu",
            "dispatch_token": "test-dispatch-token",
            "authorized": "yes",
        },
        follow_redirects=True,
    )

    assert "尚未設定郵件寄送環境變數" in response.get_data(as_text=True)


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
    assert "停止訓練" in body or "立即停止" in body
    assert "替代" in body


def test_equipment_not_found(client):
    resp = client.get("/equipment/unknown")
    assert resp.status_code == 404


def test_identify_get(client):
    resp = client.get("/identify")
    assert resp.status_code == 200
    assert "輔助辨識" in resp.get_data(as_text=True)


def test_identify_post_without_file(client):
    resp = client.post("/identify", data={})
    assert resp.status_code == 200
    assert "請選擇一張器材照片" in resp.get_data(as_text=True)


def test_identify_upload_uses_low_risk_fallback_and_manual_choices(client):
    resp = client.post("/identify", data={
        "photo": (BytesIO(b"image-bytes"), "dumbbell.jpg", "image/jpeg"),
    }, content_type="multipart/form-data")
    body = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "無法高信心辨識" in body
    assert "不會依照片或檔名推測器材" in body
    assert "我確認是啞鈴" in body
    assert "我確認是腿推機" in body
    assert "我確認是滑輪下拉機" in body


def test_identify_rejects_non_image_upload(client):
    resp = client.post("/identify", data={
        "photo": (BytesIO(b"not-an-image"), "notes.txt", "text/plain"),
    }, content_type="multipart/form-data")
    assert "檔案格式不是圖片" in resp.get_data(as_text=True)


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
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "你的基礎課表" in body
    assert "不保證特定成果" in body
    assert "立即停止" in body
    assert "訓練紀錄與每週進度" in body
    assert "記錄這次訓練" in body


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


def test_adjustment_only_changes_plan_after_user_confirms(client):
    plan_response = client.post("/plan", data={
        "goal": "habit",
        "experience": "beginner",
        "days_per_week": "2",
        "minutes_per_session": "30",
        "equipment": ["dumbbell", "leg_press", "lat_pulldown"],
    })
    assert plan_response.status_code == 200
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
    assert "確認套用調整建議" in feedback_response.get_data(as_text=True)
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
