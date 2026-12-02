from flask import Flask, render_template, request, redirect, url_for, session

from equipment_data import EQUIPMENT, get_equipment_by_id, search_equipment
from plan_generator import PlanInput, apply_adjustment, generate_plan, suggest_adjustment

app = Flask(__name__)
app.secret_key = "dev-only-mvp-secret"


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
    """Low-risk photo assist: never auto-confirm an uncertain identification."""
    if request.method == "GET":
        result = session.pop("identify_result", {})
        return render_template(
            "identify.html",
            suggestion=result.get("suggestion"),
            confidence=result.get("confidence"),
            filename=result.get("filename"),
            error=result.get("error"),
        )

    file = request.files.get("photo")
    if not file or not file.filename:
        session["identify_result"] = {
            "suggestion": None,
            "confidence": "none",
            "filename": None,
            "error": "請選擇一張器材照片。",
        }
        return redirect(url_for("identify"))
    if not file.mimetype or not file.mimetype.startswith("image/"):
        session["identify_result"] = {
            "suggestion": None,
            "confidence": "none",
            "filename": None,
            "error": "檔案格式不是圖片，請重新選擇器材照片。",
        }
        return redirect(url_for("identify"))

    session["identify_result"] = {
        "suggestion": None,
        "confidence": "low",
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
