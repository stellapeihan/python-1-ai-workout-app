import json
import os
import secrets
import sqlite3
from datetime import datetime

from flask import (
    Flask,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from PIL import Image, ImageOps
from werkzeug.exceptions import RequestEntityTooLarge

from equipment_data import EQUIPMENT, get_equipment_by_id, search_equipment
from image_recognition import ImageModelUnavailable, identify_equipment
from plan_history import (
    RETENTION_DAYS,
    delete_plan_history,
    get_plan_history,
    save_plan_history,
)
from plan_generator import PlanInput, apply_adjustment, generate_plan, suggest_adjustment

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["WORKOUT_LOG_DATABASE"] = os.path.join(app.instance_path, "workout_logs.sqlite3")
app.config["PLAN_HISTORY_DATABASE"] = os.path.join(app.instance_path, "plan_history.sqlite3")
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000

PLAN_HISTORY_COOKIE = "ncu_plan_history_id"


@app.before_request
def assign_plan_history_id():
    g.plan_history_id = request.cookies.get(PLAN_HISTORY_COOKIE) or secrets.token_urlsafe(32)


@app.after_request
def persist_plan_history_id(response):
    response.set_cookie(
        PLAN_HISTORY_COOKIE,
        g.plan_history_id,
        max_age=RETENTION_DAYS * 24 * 60 * 60,
        httponly=True,
        secure=request.is_secure,
        samesite="Lax",
    )
    return response


@app.errorhandler(RequestEntityTooLarge)
def handle_upload_too_large(_error):
    if request.endpoint == "identify":
        return render_template(
            "identify.html",
            error="照片檔案不可超過 10 MB，請縮小圖片後重試。",
        ), 413
    return "提交內容超過伺服器允許的大小。", 413


def _save_plan_history(plan: dict, event_type: str = "generated") -> None:
    history_plan = {key: value for key, value in plan.items() if key != "limitations_note"}
    save_plan_history(
        current_app.config["PLAN_HISTORY_DATABASE"],
        g.plan_history_id,
        history_plan,
        event_type,
    )

TRIAL_CODES = ("P01", "P02", "P03", "P04", "P05")
DIFFICULTY_LABELS = {
    "just_right": "剛好",
    "too_easy": "太輕鬆",
    "too_hard": "太吃力",
}
COMPLETION_REASON_LABELS = {
    "equipment_not_found": "找不到器材",
    "equipment_unavailable": "器材不可用",
    "instructions_unclear": "說明不清楚",
    "time_insufficient": "時間不夠",
    "movement_too_difficult": "動作太難",
    "stopped_for_discomfort": "因不適停止（不記錄細節）",
    "other": "其他",
}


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
        connection.row_factory = sqlite3.Row
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS workout_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trial_code TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                session_day TEXT NOT NULL,
                planned_exercises INTEGER NOT NULL,
                completed_exercises INTEGER NOT NULL,
                difficulty TEXT NOT NULL,
                completion_reasons TEXT NOT NULL DEFAULT '[]'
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
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(workout_logs)")
        }
        if "completion_reasons" not in columns:
            connection.execute(
                "ALTER TABLE workout_logs ADD COLUMN completion_reasons TEXT NOT NULL DEFAULT '[]'"
            )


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
                   completed_exercises, difficulty, completion_reasons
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
        log["completion_reasons"] = [
            COMPLETION_REASON_LABELS[reason]
            for reason in json.loads(log["completion_reasons"])
        ]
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


@app.get("/equipment/<equipment_id>")
def equipment_detail(equipment_id: str):
    item = get_equipment_by_id(equipment_id)
    if not item:
        return render_template("not_found.html", message="找不到該器材。請回到搜尋頁確認名稱。"), 404
    return render_template("equipment.html", item=item)


@app.route("/identify", methods=["GET", "POST"])
def identify():
    """Rank local-model photo candidates without auto-confirming equipment."""
    if request.method == "GET":
        result = session.pop("identify_result", {})
        return render_template(
            "identify.html",
            predictions=result.get("predictions"),
            filename=result.get("filename"),
            error=result.get("error"),
        )

    file = request.files.get("photo")
    if not file or not file.filename:
        session["identify_result"] = {
            "predictions": None,
            "filename": None,
            "error": "請選擇一張器材照片。",
        }
        return redirect(url_for("identify"))
    if file.mimetype not in {"image/jpeg", "image/png", "image/webp"}:
        session["identify_result"] = {
            "predictions": None,
            "filename": None,
            "error": "目前只支援 JPG、PNG 或 WebP 格式的照片。",
        }
        return redirect(url_for("identify"))

    try:
        with Image.open(file.stream) as uploaded_image:
            if uploaded_image.width * uploaded_image.height > MAX_IMAGE_PIXELS:
                session["identify_result"] = {
                    "predictions": None,
                    "filename": file.filename,
                    "error": "照片尺寸過大，請縮小圖片後再試。",
                }
                return redirect(url_for("identify"))
            uploaded_image.verify()
        file.stream.seek(0)
        with Image.open(file.stream) as uploaded_image:
            image = ImageOps.exif_transpose(uploaded_image).convert("RGB")
    except (OSError, Image.DecompressionBombError):
        session["identify_result"] = {
            "predictions": None,
            "filename": file.filename,
            "error": "無法讀取這張圖片，請改用 JPEG、PNG 或 WebP 圖片。",
        }
        return redirect(url_for("identify"))

    try:
        predictions = identify_equipment(image)
    except ImageModelUnavailable as exc:
        session["identify_result"] = {
            "predictions": None,
            "filename": file.filename,
            "error": str(exc),
        }
        return redirect(url_for("identify"))

    session["identify_result"] = {
        "predictions": predictions,
        "filename": file.filename,
        "error": None,
    }
    return redirect(url_for("identify"))


@app.route("/plan", methods=["GET", "POST"])
def plan():
    if request.method == "GET":
        form_data = dict(session.get("last_form", {}))
        equipment_id = request.args.get("equipment", "")
        if get_equipment_by_id(equipment_id):
            form_data["equipment"] = [equipment_id]
        return render_template(
            "plan_form.html",
            form=form_data,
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
    session["last_form"] = {
        "goal": data.goal,
        "experience": data.experience,
        "days_per_week": days,
        "minutes_per_session": minutes,
        "location": data.location,
        "equipment": equipment,
        "preferences": data.preferences,
        "review_period": data.review_period,
    }
    _save_plan_history(generated)
    session.pop("pending_adjustment", None)
    session.pop("pending_feedback", None)
    session.pop("adjustment_applied", None)
    return redirect(url_for("plan"))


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

    completion_reasons = request.form.getlist("completion_reasons")
    if (
        len(set(completion_reasons)) != len(completion_reasons)
        or any(reason not in COMPLETION_REASON_LABELS for reason in completion_reasons)
    ):
        flash("完成原因選項無效，請重新選擇。", "danger")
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
                completed_exercises, difficulty, completion_reasons
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trial_code,
                recorded_at,
                session_plan["day"],
                planned_exercises,
                completed_exercises,
                difficulty,
                json.dumps(completion_reasons),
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
    if not generated:
        return redirect(url_for("plan"))

    feedback = {
        "difficulty": request.form.get("difficulty", ""),
        "completed": request.form.get("completed", ""),
        "time_change": request.form.get("time_change", ""),
        "equipment_change": request.form.get("equipment_change", ""),
        "discomfort": "reported" if request.form.get("discomfort", "").strip() else "",
    }
    feedback_result = suggest_adjustment(feedback)
    session["pending_adjustment"] = feedback_result
    session["pending_feedback"] = feedback
    session.pop("adjustment_applied", None)
    return redirect(url_for("plan"))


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
        _save_plan_history(session["last_plan"], "adjusted")
    elif decision == "keep":
        if session["pending_adjustment"].get("safety_first"):
            session["adjustment_applied"] = (
                "回報不適後無法保留原課表，請先確認暫停主要動作。"
            )
            return redirect(url_for("plan"))
        session["adjustment_applied"] = "已保留原課表，尚未套用任何調整。"
    else:
        return redirect(url_for("plan"))

    session.pop("pending_adjustment", None)
    session.pop("pending_feedback", None)
    return redirect(url_for("plan"))


@app.get("/plan/history")
def plan_history():
    history = get_plan_history(
        current_app.config["PLAN_HISTORY_DATABASE"],
        g.plan_history_id,
    )
    return render_template("plan_history.html", history=history)


@app.get("/plan/history/export")
def export_plan_history():
    history = get_plan_history(
        current_app.config["PLAN_HISTORY_DATABASE"],
        g.plan_history_id,
    )
    response = jsonify({"retention_days": RETENTION_DAYS, "records": history})
    response.headers["Content-Disposition"] = 'attachment; filename="plan-history.json"'
    return response


@app.post("/plan/history/delete")
def remove_plan_history():
    delete_plan_history(
        current_app.config["PLAN_HISTORY_DATABASE"],
        g.plan_history_id,
    )
    return redirect(url_for("plan_history"))


@app.get("/pilot-feedback")
def pilot_feedback():
    return render_template("pilot_feedback.html")


@app.get("/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    app.run(debug=True)
