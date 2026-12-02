import hmac
import os
import re
import smtplib
import ssl
import sqlite3
from datetime import datetime
from email.message import EmailMessage
from email.utils import parseaddr

from flask import Flask, flash, render_template, request, redirect, url_for, session

from equipment_data import EQUIPMENT, get_equipment_by_id, search_equipment
from plan_generator import PlanInput, apply_adjustment, generate_plan, suggest_adjustment

app = Flask(__name__)
app.secret_key = "dev-only-mvp-secret"
app.config["WORKOUT_LOG_DATABASE"] = os.path.join(app.instance_path, "workout_logs.sqlite3")

TRIAL_CODES = ("P01", "P02", "P03", "P04", "P05")
MAX_BULK_RECIPIENTS = 1000
DIFFICULTY_LABELS = {
    "just_right": "剛好",
    "too_easy": "太輕鬆",
    "too_hard": "太吃力",
}


class EmailConfigurationError(ValueError):
    pass


class RecipientListError(ValueError):
    pass


@app.context_processor
def inject_globals():
    return {
        "all_equipment": EQUIPMENT,
        "safety_banner": "若運動中出現疼痛、暈眩、胸悶或不適，請立即停止；嚴重或持續症狀應尋求醫療協助。",
    }


def _initialize_workout_log_database():
    database_path = app.config["WORKOUT_LOG_DATABASE"]
    os.makedirs(os.path.dirname(database_path), exist_ok=True)
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS workout_logs (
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
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS phase_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                submitted_at TEXT NOT NULL,
                feedback TEXT NOT NULL
            )
            """
        )


def _is_valid_email_address(address: str) -> bool:
    _, parsed_address = parseaddr(address)
    local_part, separator, domain = address.partition("@")
    return (
        parsed_address == address
        and bool(separator and local_part and domain)
        and "." in domain
        and not domain.startswith(".")
        and not domain.endswith(".")
        and not any(character.isspace() for character in address)
        and len(address) <= 254
    )


def _parse_recipient_list(raw_recipients: str) -> list[str]:
    recipients = [
        address.strip()
        for address in re.split(r"[\s,;]+", raw_recipients)
        if address.strip()
    ]
    if not recipients:
        raise RecipientListError("請輸入至少一個已授權的收件地址。")
    if len(recipients) > MAX_BULK_RECIPIENTS:
        raise RecipientListError(
            f"每批最多可寄送給 {MAX_BULK_RECIPIENTS} 位收件人。"
        )
    if any(not _is_valid_email_address(address) for address in recipients):
        raise RecipientListError("名單中有無效的 Email 地址，請修正後再預覽。")

    unique_recipients = []
    seen = set()
    for recipient in recipients:
        normalized = recipient.casefold()
        if normalized not in seen:
            unique_recipients.append(recipient)
            seen.add(normalized)
    return unique_recipients


def _mask_recipient(address: str) -> str:
    local_part, _, domain = address.partition("@")
    visible_part = (
        f"{local_part[:2]}***{local_part[-1:]}"
        if len(local_part) > 2
        else f"{local_part[:1]}***"
    )
    return f"{visible_part}@{domain}"


def _email_content(phase: str, topic: str) -> tuple[str, str]:
    if phase == "facility":
        return (
            f"中大健身房設施擴充通知：{topic}",
            (
                f"您好，中央大學健身房已擴充設施「{topic}」。\n\n"
                "歡迎查看器材指南及相關安全提醒，並依場館公告確認設施開放資訊。"
            ),
        )
    if phase == "student_invitation":
        return (
            f"邀請參加中央大學健身房活動：{topic}",
            (
                f"您好，誠摯邀請您參加「{topic}」。\n\n"
                "請依中央大學體育室與體適能中心公告確認活動及場館資訊，"
                "並遵守現場使用規範。"
            ),
        )
    raise ValueError("找不到指定的通知類型。")


def _send_email(recipients: list[str], subject: str, body: str) -> int:
    required_settings = ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM")
    missing_settings = [name for name in required_settings if not os.environ.get(name)]
    if missing_settings:
        raise EmailConfigurationError(
            "尚未設定郵件寄送環境變數：" + ", ".join(missing_settings)
        )

    sender = os.environ["SMTP_FROM"].strip()
    if not _is_valid_email_address(sender):
        raise EmailConfigurationError("SMTP_FROM 不是有效的寄件 Email 地址。")
    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
    except ValueError as error:
        raise EmailConfigurationError("SMTP_PORT 必須是有效的連接埠數字。") from error
    if not 1 <= port <= 65535:
        raise EmailConfigurationError("SMTP_PORT 必須介於 1 到 65535。")

    message = EmailMessage()
    message["From"] = sender
    message["To"] = "Undisclosed recipients"
    message["Subject"] = subject
    message.set_content(body)

    timeout = 15
    if os.environ.get("SMTP_USE_SSL", "").lower() in {"1", "true", "yes"}:
        with smtplib.SMTP_SSL(
            os.environ["SMTP_HOST"],
            port,
            timeout=timeout,
            context=ssl.create_default_context(),
        ) as smtp:
            smtp.login(os.environ["SMTP_USERNAME"], os.environ["SMTP_PASSWORD"])
            refused = smtp.send_message(
                message, from_addr=sender, to_addrs=recipients
            )
    else:
        with smtplib.SMTP(os.environ["SMTP_HOST"], port, timeout=timeout) as smtp:
            smtp.ehlo()
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
            smtp.login(os.environ["SMTP_USERNAME"], os.environ["SMTP_PASSWORD"])
            refused = smtp.send_message(
                message, from_addr=sender, to_addrs=recipients
            )
    return len(refused)


def _get_workout_logs(trial_code: str) -> list[dict]:
    if trial_code not in TRIAL_CODES:
        return []

    _initialize_workout_log_database()
    database_path = app.config["WORKOUT_LOG_DATABASE"]
    with sqlite3.connect(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT recorded_at, session_day, planned_exercises,
                   completed_exercises, difficulty
            FROM workout_logs
            WHERE trial_code = ?
            ORDER BY id DESC
            LIMIT 20
            """,
            (trial_code,),
        ).fetchall()

    logs = []
    for row in rows:
        log = dict(row)
        planned = log["planned_exercises"]
        completed = log["completed_exercises"]
        log["completion_percent"] = round(completed / planned * 100) if planned else 0
        log["status"] = (
            "完整完成" if planned > 0 and completed == planned
            else "部分完成" if completed > 0
            else "未完成"
        )
        logs.append(log)
    return logs


def _workout_log_template_context():
    trial_code = session.get("trial_code", "")
    return {
        "trial_code": trial_code,
        "trial_codes": TRIAL_CODES,
        "difficulty_labels": DIFFICULTY_LABELS,
        "workout_logs": _get_workout_logs(trial_code),
    }


@app.get("/")
def index():
    query = request.args.get("q", "").strip()
    muscle = request.args.get("muscle", "").strip()
    purpose = request.args.get("purpose", "").strip()
    results = search_equipment(query=query, muscle_group=muscle, training_purpose=purpose)
    muscles = sorted({m for item in EQUIPMENT for m in item["muscle_groups"]})
    purposes = sorted({p for item in EQUIPMENT for p in item["training_purposes"]})
    return render_template(
        "index.html",
        query=query,
        muscle=muscle,
        purpose=purpose,
        results=results,
        muscles=muscles,
        purposes=purposes,
    )


@app.post("/feedback")
def submit_phase_feedback():
    feedback = request.form.get("feedback", "").strip()
    if not feedback:
        flash("請先輸入意見內容。", "warn")
        return redirect(url_for("index") + "#phase-feedback")
    if len(feedback) > 1000:
        flash("意見內容最多 1000 個字元。", "danger")
        return redirect(url_for("index") + "#phase-feedback")

    _initialize_workout_log_database()
    database_path = app.config["WORKOUT_LOG_DATABASE"]
    submitted_at = datetime.now().astimezone().isoformat(timespec="seconds")
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            "INSERT INTO phase_feedback (submitted_at, feedback) VALUES (?, ?)",
            (submitted_at, feedback),
        )

    flash("謝謝提供意見，已匿名保存。", "success")
    return redirect(url_for("index") + "#phase-feedback")


@app.post("/roadmap/email-preview")
def roadmap_email_preview():
    phase = request.form.get("phase", "")
    raw_recipients = request.form.get("recipients", "")
    dispatch_token = request.form.get("dispatch_token", "")
    topic = request.form.get("topic", "").strip()
    expected_token = os.environ.get("MAIL_DISPATCH_TOKEN", "")
    if not expected_token:
        flash("實際寄信尚未啟用，請先設定 MAIL_DISPATCH_TOKEN。", "danger")
        return redirect(url_for("index") + "#metrics-roadmap")
    if not hmac.compare_digest(dispatch_token, expected_token):
        flash("管理者寄送驗證碼錯誤。", "danger")
        return redirect(url_for("index") + "#metrics-roadmap")
    try:
        recipients = _parse_recipient_list(raw_recipients)
    except RecipientListError as error:
        flash(str(error), "danger")
        return redirect(url_for("index") + "#metrics-roadmap")
    if not topic or len(topic) > 100:
        flash("請輸入 1 至 100 個字元的設施或活動名稱。", "danger")
        return redirect(url_for("index") + "#metrics-roadmap")

    if any(character in topic for character in "\r\n"):
        flash("設施或活動名稱不可包含換行字元。", "danger")
        return redirect(url_for("index") + "#metrics-roadmap")
    try:
        subject, body = _email_content(phase, topic)
    except ValueError as error:
        flash(str(error), "danger")
        return redirect(url_for("index") + "#metrics-roadmap")

    return render_template(
        "email_preview.html",
        email_preview={
            "phase": phase,
            "topic": topic,
            "recipients": recipients,
            "masked_recipients": [_mask_recipient(address) for address in recipients[:10]],
            "subject": subject,
            "body": body,
        },
    )


@app.post("/roadmap/email-send")
def roadmap_email_send():
    phase = request.form.get("phase", "")
    raw_recipients = request.form.get("recipients", "")
    dispatch_token = request.form.get("dispatch_token", "")
    topic = request.form.get("topic", "").strip()
    authorized = request.form.get("authorized") == "yes"
    expected_token = os.environ.get("MAIL_DISPATCH_TOKEN", "")
    if not expected_token:
        flash("實際寄信尚未啟用，請先設定 MAIL_DISPATCH_TOKEN。", "danger")
        return redirect(url_for("index") + "#metrics-roadmap")
    if not hmac.compare_digest(dispatch_token, expected_token):
        flash("管理者寄送驗證碼錯誤。", "danger")
        return redirect(url_for("index") + "#metrics-roadmap")
    if not authorized:
        flash("請確認你有權聯絡名單中的所有收件人。", "danger")
        return redirect(url_for("index") + "#metrics-roadmap")
    try:
        recipients = _parse_recipient_list(raw_recipients)
    except RecipientListError as error:
        flash(str(error), "danger")
        return redirect(url_for("index") + "#metrics-roadmap")
    if not topic or len(topic) > 100 or any(character in topic for character in "\r\n"):
        flash("請輸入有效的 1 至 100 個字元設施或活動名稱。", "danger")
        return redirect(url_for("index") + "#metrics-roadmap")
    try:
        subject, body = _email_content(phase, topic)
    except ValueError as error:
        flash(str(error), "danger")
        return redirect(url_for("index") + "#metrics-roadmap")

    try:
        refused_count = _send_email(recipients, subject, body)
    except EmailConfigurationError as error:
        flash(str(error), "danger")
        return redirect(url_for("index") + "#metrics-roadmap")
    except (OSError, smtplib.SMTPException):
        app.logger.exception("SMTP email delivery failed")
        flash(
            "寄送結果無法確認，請先查看郵件服務的寄件紀錄，避免重複群發。",
            "danger",
        )
        return redirect(url_for("index") + "#metrics-roadmap")

    return render_template(
        "email_sent.html",
        email_sent={
            "recipient_count": len(recipients),
            "sent_count": len(recipients) - refused_count,
            "refused_count": refused_count,
            "subject": subject,
            "body": body,
        },
    )


@app.get("/equipment/<equipment_id>")
def equipment_detail(equipment_id: str):
    item = get_equipment_by_id(equipment_id)
    if not item:
        return render_template("not_found.html", message="找不到該器材。請回到搜尋頁確認名稱。"), 404
    return render_template("equipment.html", item=item)


@app.route("/identify", methods=["GET", "POST"])
def identify():
    """Low-risk photo assist: never auto-confirm an uncertain identification."""
    if request.method == "GET":
        return render_template("identify.html", suggestion=None, confidence=None, filename=None)

    file = request.files.get("photo")
    if not file or not file.filename:
        return render_template("identify.html", suggestion=None, confidence="none", filename=None, error="請選擇一張器材照片。")
    if not file.mimetype or not file.mimetype.startswith("image/"):
        return render_template(
            "identify.html",
            suggestion=None,
            confidence="none",
            filename=None,
            error="檔案格式不是圖片，請重新選擇器材照片。",
        )

    return render_template(
        "identify.html",
        suggestion=None,
        confidence="low",
        filename=file.filename,
        error=None,
    )


@app.route("/plan", methods=["GET", "POST"])
def plan():
    if request.method == "GET":
        return render_template(
            "plan_form.html",
            form=session.get("last_form", {}),
            generated=session.get("last_plan"),
            feedback_result=session.get("pending_adjustment"),
            feedback=session.get("pending_feedback"),
            applied_message=session.get("adjustment_applied"),
            **_workout_log_template_context(),
        )

    form = request.form
    try:
        days = int(form.get("days_per_week", "2"))
        minutes = int(form.get("minutes_per_session", "30"))
    except ValueError:
        days, minutes = 2, 30
    days = max(1, min(days, 6))
    minutes = max(15, min(minutes, 120))

    equipment = form.getlist("equipment")
    data = PlanInput(
        goal=form.get("goal", "habit"),
        experience=form.get("experience", "beginner"),
        days_per_week=days,
        minutes_per_session=minutes,
        location=form.get("location", "中央大學校內健身房"),
        equipment=equipment,
        preferences=form.get("preferences", ""),
        limitations=form.get("limitations", ""),
        review_period=form.get("review_period", ""),
    )
    generated = generate_plan(data)
    session["last_plan"] = generated
    session["last_form"] = dict(form)
    session["last_form"]["equipment"] = equipment
    session.pop("pending_adjustment", None)
    session.pop("pending_feedback", None)
    session.pop("adjustment_applied", None)
    return render_template(
        "plan_form.html",
        form=session["last_form"],
        generated=generated,
        feedback_result=None,
        applied_message=None,
        **_workout_log_template_context(),
    )


@app.post("/plan/complete")
def record_workout_completion():
    generated = session.get("last_plan")
    if not generated:
        flash("請先產生課表，再記錄完成狀況。", "warn")
        return redirect(url_for("plan"))

    try:
        session_index = int(request.form.get("session_index", ""))
    except ValueError:
        flash("訓練日資料無效，請重新載入課表。", "danger")
        return redirect(url_for("plan"))

    sessions = generated.get("sessions", [])
    if session_index < 0 or session_index >= len(sessions):
        flash("找不到這個訓練日，請重新載入課表。", "danger")
        return redirect(url_for("plan"))

    session_plan = sessions[session_index]
    planned_exercises = len(session_plan.get("main", []))
    if planned_exercises == 0:
        flash("這個訓練日沒有主要動作，無法建立完成紀錄。", "warn")
        return redirect(url_for("plan"))

    trial_code = request.form.get("trial_code", "")
    if trial_code not in TRIAL_CODES:
        flash("請選擇有效的匿名試用代碼。", "danger")
        return redirect(url_for("plan"))

    difficulty = request.form.get("difficulty", "")
    if difficulty not in DIFFICULTY_LABELS:
        flash("請選擇本次訓練的感受難度。", "danger")
        return redirect(url_for("plan"))

    raw_indices = request.form.getlist("completed_exercises")
    try:
        completed_indices = [int(value) for value in raw_indices]
    except ValueError:
        flash("完成動作資料無效，請重新勾選。", "danger")
        return redirect(url_for("plan"))

    if (
        len(set(completed_indices)) != len(completed_indices)
        or any(index < 0 or index >= planned_exercises for index in completed_indices)
    ):
        flash("完成動作資料與目前課表不符，請重新勾選。", "danger")
        return redirect(url_for("plan"))

    completed_exercises = len(completed_indices)
    recorded_at = datetime.now().astimezone().isoformat(timespec="seconds")
    _initialize_workout_log_database()
    database_path = app.config["WORKOUT_LOG_DATABASE"]
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            INSERT INTO workout_logs (
                trial_code, recorded_at, session_day, planned_exercises,
                completed_exercises, difficulty
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                trial_code,
                recorded_at,
                session_plan["day"],
                planned_exercises,
                completed_exercises,
                difficulty,
            ),
        )

    session["trial_code"] = trial_code
    status = "完整完成" if completed_exercises == planned_exercises else (
        "部分完成" if completed_exercises else "未完成"
    )
    flash(
        f"已保存 {session_plan['day']} 紀錄：{status} "
        f"（{completed_exercises}/{planned_exercises} 個主要動作）。",
        "success",
    )
    return redirect(url_for("plan"))


@app.post("/plan/feedback")
def plan_feedback():
    generated = session.get("last_plan")
    form = session.get("last_form", {})
    if not generated:
        return redirect(url_for("plan"))

    feedback = {
        "difficulty": request.form.get("difficulty", ""),
        "completed": request.form.get("completed", ""),
        "time_change": request.form.get("time_change", ""),
        "equipment_change": request.form.get("equipment_change", ""),
        "discomfort": request.form.get("discomfort", ""),
    }
    feedback_result = suggest_adjustment(feedback)
    session["pending_adjustment"] = feedback_result
    session["pending_feedback"] = feedback
    session.pop("adjustment_applied", None)
    return render_template(
        "plan_form.html",
        form=form,
        generated=generated,
        feedback_result=feedback_result,
        feedback=feedback,
        applied_message=None,
        **_workout_log_template_context(),
    )


@app.post("/plan/adjustment")
def plan_adjustment():
    if not session.get("last_plan") or not session.get("pending_adjustment"):
        return redirect(url_for("plan"))

    decision = request.form.get("decision")
    if decision == "apply":
        session["last_plan"] = apply_adjustment(
            session["last_plan"], session.get("pending_feedback", {})
        )
        session["adjustment_applied"] = session["last_plan"]["adjustment_note"]
    elif decision == "keep":
        session["adjustment_applied"] = "已保留原課表，尚未套用任何調整。"
    else:
        return redirect(url_for("plan"))

    session.pop("pending_adjustment", None)
    session.pop("pending_feedback", None)
    return redirect(url_for("plan"))


@app.get("/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    app.run(debug=True)
