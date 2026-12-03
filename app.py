import os
import secrets

from flask import Flask, current_app, g, jsonify, render_template, request, redirect, url_for, session
from werkzeug.exceptions import RequestEntityTooLarge

from equipment_data import EQUIPMENT, get_equipment_by_id, search_equipment
from equipment_recognition import EquipmentRecognitionError, identify_equipment
from plan_history import (
    RETENTION_DAYS,
    delete_plan_history,
    get_plan_history,
    save_plan_history,
)
from plan_generator import PlanInput, apply_adjustment, generate_plan, suggest_adjustment

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["PLAN_HISTORY_DATABASE"] = os.path.join(app.instance_path, "plan_history.sqlite3")
app.config["MAX_CONTENT_LENGTH"] = 9 * 1024 * 1024

PLAN_HISTORY_COOKIE = "ncu_plan_history_id"
MAX_PHOTO_SIZE = 8 * 1024 * 1024


@app.errorhandler(RequestEntityTooLarge)
def handle_upload_too_large(error):
    if request.endpoint == "identify":
        session["identify_result"] = {
            "error": "照片超過 8 MB，請縮小圖片後再試一次。"
        }
        return redirect(url_for("identify"))
    return error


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


def _save_plan_history(plan: dict, event_type: str = "generated") -> None:
    history_plan = {key: value for key, value in plan.items() if key != "limitations_note"}
    save_plan_history(
        current_app.config["PLAN_HISTORY_DATABASE"],
        g.plan_history_id,
        history_plan,
        event_type,
    )


@app.context_processor
def inject_globals():
    return {
        "all_equipment": EQUIPMENT,
        "safety_banner": "若運動中出現疼痛、暈眩、胸悶或不適，請立即停止；嚴重或持續症狀應尋求醫療協助。",
    }


@app.get("/")
def index():
    query = request.args.get("q", "").strip()
    muscle = request.args.get("muscle", "").strip()
    results = search_equipment(query=query, muscle_group=muscle)
    muscles = sorted({m for item in EQUIPMENT for m in item["muscle_groups"]})
    return render_template("index.html", query=query, muscle=muscle, results=results, muscles=muscles)


@app.get("/equipment/<equipment_id>")
def equipment_detail(equipment_id: str):
    item = get_equipment_by_id(equipment_id)
    if not item:
        return render_template("not_found.html", message="找不到該器材。請回到搜尋頁確認名稱。"), 404
    return render_template("equipment.html", item=item)


@app.route("/identify", methods=["GET", "POST"])
def identify():
    if request.method == "GET":
        result = session.pop("identify_result", {})
        suggestion = get_equipment_by_id(result.get("equipment_id", ""))
        return render_template(
            "identify.html",
            suggestion=suggestion,
            reason=result.get("reason"),
            attempted=result.get("attempted", False),
            error=result.get("error"),
        )

    file = request.files.get("photo")
    if not file or not file.filename:
        session["identify_result"] = {
            "error": "請選擇一張器材照片。",
        }
        return redirect(url_for("identify"))
    if request.form.get("privacy_consent") != "yes":
        session["identify_result"] = {
            "error": "請先閱讀照片傳送說明並勾選同意，才能開始辨識。",
        }
        return redirect(url_for("identify"))
    if file.mimetype not in {"image/jpeg", "image/png", "image/webp"}:
        session["identify_result"] = {
            "error": "目前只支援 JPG、PNG 或 WebP 格式的照片。",
        }
        return redirect(url_for("identify"))

    image_data = file.read(MAX_PHOTO_SIZE + 1)
    if len(image_data) > MAX_PHOTO_SIZE:
        session["identify_result"] = {
            "error": "照片超過 8 MB，請縮小圖片後再試一次。"
        }
        return redirect(url_for("identify"))

    try:
        result = identify_equipment(image_data)
    except EquipmentRecognitionError as error:
        session["identify_result"] = {"error": str(error)}
        return redirect(url_for("identify"))

    session["identify_result"] = {
        "attempted": True,
        "equipment_id": result["equipment_id"],
        "reason": result["reason"],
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


@app.get("/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    app.run(debug=True)
