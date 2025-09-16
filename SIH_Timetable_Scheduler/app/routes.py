import os
from flask import Blueprint, request, render_template, redirect, url_for, flash, jsonify, send_file
from werkzeug.utils import secure_filename
import pandas as pd

from app.excel_import import save_excel_to_mysql
from app.database import save_config, build_teacher_subject_map, get_db_connection, save_subject_selection
from app.scheduler import generate_timetable

routes = Blueprint("routes", __name__)

UPLOAD_FOLDER = "data"
ALLOWED_EXTENSIONS = {"xlsx"}

# ensure the folder exists
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


@routes.route("/", methods=["GET", "POST"])
def upload_file():
    messages = []

    if request.method == "POST":
        department = request.form.get("department")
        if not department:
            return "⚠️ Please select a department."

        # ---- Config values ----
        days_per_week = request.form.get("days_per_week")
        periods_per_day = request.form.get("periods_per_day")
        num_batches = request.form.get("num_batches")

        if days_per_week:
            save_config("days_per_week", days_per_week, department)
        if periods_per_day:
            save_config("periods_per_day", periods_per_day, department)
        if num_batches:
            save_config("num_batches", num_batches, department)

        # ---- Teachers file ----
        teacher_file = request.files.get("teachers_file")
        if teacher_file and allowed_file(teacher_file.filename):
            filename = secure_filename(teacher_file.filename)
            path = os.path.join(UPLOAD_FOLDER, filename)
            teacher_file.save(path)
            messages.append(save_excel_to_mysql(path, "teachers", department))
            # Build mapping automatically
            build_teacher_subject_map(department)

        # ---- Subjects file ----
        subject_file = request.files.get("subjects_file")
        if subject_file and allowed_file(subject_file.filename):
            filename = secure_filename(subject_file.filename)
            path = os.path.join(UPLOAD_FOLDER, filename)
            subject_file.save(path)
            messages.append(save_excel_to_mysql(path, "subjects", department))

            # ✅ Redirect to subject selection page after upload
            return redirect(url_for("routes.select_subjects", department=department))

        # ---- Classrooms file ----
        rooms_file = request.files.get("rooms_file")
        if rooms_file and allowed_file(rooms_file.filename):
            filename = secure_filename(rooms_file.filename)
            path = os.path.join(UPLOAD_FOLDER, filename)
            rooms_file.save(path)
            messages.append(save_excel_to_mysql(path, "rooms", department))

        messages.append(f"✅ Files and configuration saved for {department} department.")
        return "<br>".join(messages)

    return render_template("upload.html")


@routes.route("/select_subjects/<department>", methods=["GET", "POST"])
def select_subjects(department):
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)

    # fetch subjects from subjects_raw_<dept>
    cur.execute(f"SHOW TABLES LIKE 'subjects_raw_{department.lower()}'")
    exists = cur.fetchone()
    if not exists:
        return f"No subjects uploaded yet for {department}. Please upload first."

    cur.execute(f"SELECT * FROM subjects_raw_{department.lower()}")
    subjects = cur.fetchall()
    cur.close()
    conn.close()

    if request.method == "POST":
        selections = []
        for sub in subjects:
            sub_code = str(sub.get("SubjectCode") or "").strip()
            if not sub_code:
                continue
            if request.form.get(f"select_{sub_code}"):  # checkbox ticked
                selections.append(sub_code)

        save_subject_selection(department, selections)
        flash("✅ Subject selections saved!")

        # ✅ Redirect back to main page
        return redirect(url_for("routes.upload_file"))

    return render_template("select_subjects.html", department=department, subjects=subjects)


@routes.route("/generate", methods=["POST"])
def generate():
    dept = request.form.get("department_generate") or request.form.get("department")
    if not dept:
        return "Please select a department to generate timetable for.", 400

    result = generate_timetable(dept, timeout_seconds=120)
    if result.get("status") == "ok":
        return jsonify({
            "status": "ok",
            "message": result.get("message"),
            "num_assignments": result.get("num_assignments", 0),
            "excel": result.get("excel", "")
        })
    else:
        return jsonify(result), 400


@routes.route("/download/<department>")
def download_timetable(department):
    # Absolute path: project root + /data/timetable_<dept>.xlsx
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    file_path = os.path.join(base_dir, "data", f"timetable_{department.lower()}.xlsx")

    if not os.path.exists(file_path):
        return f"No timetable file found for {department}. Please generate it first."

    return send_file(file_path, as_attachment=True, download_name=f"{department.upper()}_Timetable.xlsx")
