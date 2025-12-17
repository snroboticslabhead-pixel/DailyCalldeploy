import os
import io
import csv
import pandas as pd
import calendar
from datetime import date, datetime, timedelta
from functools import wraps
from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_file, send_from_directory, jsonify
)
from werkzeug.utils import secure_filename
from json import JSONEncoder
from sqlalchemy.engine import Engine
from sqlalchemy import event, text

import config
from db_setup import db, init_db, Campus, Class, Section, Teacher, Student, StudentAttendance, TeacherAttendance, ClubTask, ClubTaskStatus
import models

# --- Custom JSON Encoder to handle non-primitive types (from SQLAlchemy models) ---

class SQLAlchemyJSONEncoder(JSONEncoder):
    """Custom JSON encoder to handle SQLAlchemy objects, datetime, and date."""
    def default(self, o):
        if isinstance(o, db.Model):
            # For SQLAlchemy model instances, convert to a dict
            fields = {}
            for field in [x for x in dir(o) if not x.startswith('_') and x != 'metadata' and x not in ['query', 'query_class', 'class_obj', 'section']]:
                try:
                    data = o.__getattribute__(field)
                    # Convert to string if it's an ID that was Int in DB but expected as Str in Flask routes
                    if field.endswith('_id') and isinstance(data, int):
                        fields[field] = str(data)
                    # Skip callable methods or complex relationship properties
                    elif callable(data) or field in ['attendance', 'students', 'classes', 'sections', 'task_statuses', 'statuses', 'campus', 'class', 'teacher']:
                        continue
                    else:
                        fields[field] = data
                except:
                    continue
            
            # Handle class_obj/section explicitly for templates that use them
            if hasattr(o, 'class_obj') and o.class_obj:
                fields['class_obj_name'] = o.class_obj.name
            if hasattr(o, 'section') and o.section:
                fields['section_name'] = o.section.name

            return fields
        if isinstance(o, datetime):
            return o.isoformat()
        if isinstance(o, date):
            return o.isoformat()
        return JSONEncoder.default(self, o)

app = Flask(__name__, template_folder="templates", static_folder="static")
app.config.from_object(config)
app.secret_key = config.SECRET_KEY
app.json_encoder = SQLAlchemyJSONEncoder # <-- Apply custom encoder

# Initialize SQLAlchemy
init_db(app)

# Configure upload folder
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

# Helper function to convert to int, used instead of MongoDB's to_oid
def to_int(v):
    if v is None:
        return None
    try:
        # Tries to convert string ID to int
        if isinstance(v, str) and v.isdigit():
            return int(v)
        # If it's already an integer
        if isinstance(v, int):
            return v
        return None
    except:
        return None

# --- AUTH DECORATORS & HELPERS ---

# Helper: Get Current User's Access (Converts string IDs from session back to int)
def get_current_user_access():
    if session.get("admin_logged_in"):
        return {"role": "admin"}

    if session.get("teacher_logged_in") and session.get("teacher_access"):
        access_data = session["teacher_access"].copy()
        
        # Convert IDs back to int for database queries
        if access_data.get("campus_id"):
            access_data["campus_id"] = to_int(access_data["campus_id"])
        
        if access_data.get("allowed_classes"):
            access_data["allowed_classes"] = [to_int(o) for o in access_data["allowed_classes"]]
        if access_data.get("allowed_sections"):
            access_data["allowed_sections"] = [to_int(o) for o in access_data["allowed_sections"]]

        return {"role": "teacher", **access_data}
        
    return {"role": "guest"}

# Decorator: Admin Only
def admin_required(f):
    @wraps(f)
    def wrap(*a, **kw):
        if not session.get("admin_logged_in"):
            flash("Admin login required.", "danger")
            return redirect(url_for("login"))
        return f(*a, **kw)
    return wrap

# Decorator: Admin or Teacher Access
def auth_required(f):
    @wraps(f)
    def wrap(*a, **kw):
        if not session.get("admin_logged_in") and not session.get("teacher_logged_in"):
            flash("Login required.", "danger")
            return redirect(url_for("login"))
        return f(*a, **kw)
    return wrap

@app.context_processor
def inject():
    user_access = get_current_user_access()
    
    # Pass teacher_id if available so it can be used in the navbar profile link
    teacher_id = session.get("teacher_id") if user_access["role"] == "teacher" else None
    
    return dict(
        db=db, # Pass the db object (or session) to templates if needed (used in list.html)
        admin_user=session.get("admin_user"),
        teacher_user=session.get("teacher_user"),
        user_role=user_access["role"],
        teacher_id=teacher_id,
        # Add the models here
        Campus=Campus,
        Class=Class,
        Section=Section,
        Teacher=Teacher,
        Student=Student
    )

# --- LOGIN ---
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = request.form.get("username")
        p = request.form.get("password")
        user_type = request.form.get("user_type")

        if user_type == "admin":
            if u == config.ADMIN_USERNAME and p == config.ADMIN_PASSWORD:
                session.clear()
                session.permanent = True
                session["admin_logged_in"] = True
                session["admin_user"] = u
                return redirect(url_for("dashboard"))
        
        elif user_type == "teacher":
            teacher = models.authenticate_teacher(db, u, p)
            if teacher:
                session.clear()
                session.permanent = True
                session["teacher_logged_in"] = True
                session["teacher_user"] = teacher.employee_id
                session["teacher_id"] = str(teacher.id)

                # Convert all IDs in access_control to strings before storing in session
                access_control = teacher.access_control.copy()
                
                if access_control.get("campus_id"):
                    access_control["campus_id"] = str(access_control["campus_id"])
                
                if access_control.get("allowed_classes"):
                    access_control["allowed_classes"] = [str(o) for o in access_control["allowed_classes"]]
                if access_control.get("allowed_sections"):
                    access_control["allowed_sections"] = [str(o) for o in access_control["allowed_sections"]]

                session["teacher_access"] = access_control
                
                # REWRITE: Direct teacher to their view page instead of dashboard
                return redirect(url_for("teachers_view", id=str(teacher.id)))
        
        flash("Invalid Login or User Type", "danger")

    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully", "success")
    return redirect(url_for("login"))

# --- TEACHER PROFILE REDIRECT ---
@app.route("/my-profile")
@auth_required
def my_profile():
    if session.get("teacher_id"):
        return redirect(url_for("teachers_view", id=session["teacher_id"]))
    elif session.get("admin_logged_in"):
        flash("Admins access profiles via the Teachers list.", "info")
        return redirect(url_for("teachers_list"))
    else:
        flash("User not logged in as a recognized role.", "danger")
        return redirect(url_for("login"))


# --- DASHBOARD ---
@app.route("/")
@app.route("/dashboard")
@auth_required
def dashboard():
    user_access = get_current_user_access()
    
    campus_filter = {}
    if user_access["role"] == "teacher" and user_access.get("campus_id"):
        campus_filter["campus_id"] = user_access["campus_id"]

    totals = {
        "students": db.session.query(Student).filter_by(**campus_filter).count(),
        "classes": db.session.query(Class).filter_by(**campus_filter).count(),
        "sections": db.session.query(Section).filter_by(**campus_filter).count(),
        "campuses": db.session.query(Campus).count() if user_access["role"] == "admin" else (db.session.query(Campus).filter_by(id=user_access["campus_id"]).count() if user_access.get("campus_id") else 0),
        "teachers": db.session.query(Teacher).filter_by(**campus_filter).count()
    }

    recent_students = models.list_students(db, filter=campus_filter, limit=6)
    
    if user_access["role"] == "admin":
        recent_teachers = models.list_teachers(db, limit=6)
    else:
        teacher_id = to_int(session["teacher_id"])
        recent_teachers = models.list_teachers(db, filter={"id": teacher_id}, limit=6) if teacher_id else []
        
    # Ensure IDs are strings for template consistency
    for s in recent_students:
        s.id = str(s.id)
        
    for t in recent_teachers:
        t.id = str(t.id)

    return render_template("dashboard.html", totals=totals, recent_students=recent_students, recent_teachers=recent_teachers)

# --- STUDENTS LIST ---
@app.route("/students")
@auth_required
def students_list():
    user_access = get_current_user_access()
    
    q = request.args.get("q", "").strip()
    f_campus = request.args.get("campus_id", "").strip()
    f_class = request.args.get("class_id", "").strip()
    f_section = request.args.get("section_id", "").strip()
    
    filter_query = {}

    if q:
        # Translate MongoDB regex search to SQLAlchemy OR filter
        filter_query["$or"] = [
            {"first_name": {"$regex": q}},
            {"last_name": {"$regex": q}},
            {"admission_no": {"$regex": q}},
        ]
    
    if f_campus:
        filter_query["campus_id"] = to_int(f_campus)
        
    if f_class:
        filter_query["class_id"] = to_int(f_class)
        
    if f_section:
        filter_query["section_id"] = to_int(f_section)

    students = []
    
    # Apply teacher access restrictions and filter dropdowns
    teacher_restricted_campus_id = None
    if user_access["role"] == "teacher" and user_access.get("campus_id"):
        teacher_restricted_campus_id = user_access["campus_id"]
        teacher_campus_id_str = str(teacher_restricted_campus_id)
        
        # Enforce campus filter for teachers
        if f_campus and f_campus != teacher_campus_id_str:
            flash("You are restricted to your assigned campus.", "danger")
            # Redirect to self without invalid campus filter
            redirect_args = {k: v for k, v in request.args.items() if k != 'campus_id'}
            redirect_args['campus_id'] = teacher_campus_id_str
            return redirect(url_for("students_list", **redirect_args))
        
        if not f_campus:
            f_campus = teacher_campus_id_str
            filter_query["campus_id"] = teacher_restricted_campus_id
            
        # Fetch students after setting the campus filter for teachers
        students = models.list_students(db, filter=filter_query, limit=500, teacher_access=user_access)
        campuses = models.list_campuses(db, filter={"id": teacher_restricted_campus_id})
    else:
        students = models.list_students(db, filter=filter_query, limit=500)
        campuses = models.list_campuses(db)
        
    campus_filter_id = f_campus or (str(teacher_restricted_campus_id) if teacher_restricted_campus_id else None)
    
    # Fetch classes and sections, respecting teacher access
    classes = models.list_classes(db, campus_id=campus_filter_id, teacher_access=user_access)
    sections = models.list_sections(db, class_id=f_class or None, campus_id=campus_filter_id, teacher_access=user_access)
    
    # Eager loading is handled in models.py (list_students). 
    # We only need to convert IDs to strings for templates using explicit attributes.
    for s in students:
        # Convert IDs to strings for templates (required for URL_FOR/JS/Form consistency)
        s.id = str(s.id)
        s.campus_id = str(s.campus_id) if s.campus_id else None
        s.class_id = str(s.class_id) if s.class_id else None
        s.section_id = str(s.section_id) if s.section_id else None
        
        # The relationship objects (s.campus, s.class_obj, s.section) are now loaded correctly
        # and are safe to access in the template.

    return render_template("students_list.html",
                           students=students,
                           campuses=campuses,
                           classes=classes,
                           sections=sections,
                           q=q,
                           f_campus=f_campus,
                           f_class=f_class,
                           f_section=f_section)

# --- STUDENTS CRUD (ADMIN ONLY) ---
@app.route("/students/create", methods=["GET", "POST"])
@admin_required
def students_create():
    campuses = models.list_campuses(db)
    classes = models.list_classes(db)
    sections = models.list_sections(db)
    
    # Convert IDs for template compatibility (using .id, removing legacy ._id)
    campuses_for_template = [{'name': c.name, 'id': str(c.id)} for c in campuses]
    classes_for_template = [{'name': cl.name, 'id': str(cl.id), 'campus_id': str(cl.campus_id) if cl.campus_id else None} for cl in classes]
    sections_for_template = [{'name': s.name, 'id': str(s.id), 'class_id': str(s.class_id) if s.class_id else None} for s in sections]


    if request.method == "POST":
        payload = request.form.to_dict()
        
        if 'photo' in request.files:
            photo = request.files['photo']
            if photo and photo.filename != '':
                filename = secure_filename(photo.filename)
                photo_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                photo.save(photo_path)
                payload['photo_url'] = f"/{app.config['UPLOAD_FOLDER']}/{filename}"
        
        models.create_student(db, payload)
        db.session.commit()
        flash("Student added successfully", "success")
        return redirect(url_for("students_list"))

    return render_template("student_form.html",
                           student=None,
                           campuses=campuses_for_template,
                           classes=classes_for_template,
                           sections=sections_for_template,
                           form_action=url_for("students_create"))

@app.route("/students/<id>/edit", methods=["GET", "POST"])
@admin_required
def students_edit(id):
    s = models.get_student(db, id)
    if not s:
        flash("Student not found", "danger")
        return redirect(url_for("students_list"))

    campuses = models.list_campuses(db)
    classes = models.list_classes(db)
    sections = models.list_sections(db)
    
    # Convert IDs for template compatibility (using .id, removing legacy ._id)
    campuses_for_template = [{'name': c.name, 'id': str(c.id)} for c in campuses]
    classes_for_template = [{'name': cl.name, 'id': str(cl.id), 'campus_id': str(cl.campus_id) if cl.campus_id else None} for cl in classes]
    sections_for_template = [{'name': s.name, 'id': str(s.id), 'class_id': str(s.class_id) if s.class_id else None} for s in sections]


    if request.method == "POST":
        payload = request.form.to_dict()
        
        if 'photo' in request.files:
            photo = request.files['photo']
            if photo and photo.filename != '':
                filename = secure_filename(photo.filename)
                photo_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                photo.save(photo_path)
                payload['photo_url'] = f"/{app.config['UPLOAD_FOLDER']}/{filename}"
        
        models.update_student(db, id, payload)
        flash("Student updated", "success")
        return redirect(url_for("students_list"))

    return render_template("student_form.html",
                           student=s,
                           campuses=campuses_for_template,
                           classes=classes_for_template,
                           sections=sections_for_template,
                           form_action=url_for("students_edit", id=id))

@app.route("/students/<id>/delete", methods=["POST"])
@admin_required
def students_delete(id):
    models.delete_student(db, id)
    flash("Student deleted", "success")
    return redirect(url_for("students_list"))

@app.route("/students/<id>/view")
@auth_required
def students_view(id):
    s = models.get_student(db, id)
    if not s:
        flash("Student not found", "danger")
        return redirect(url_for("students_list"))

    user_access = get_current_user_access()
    if user_access["role"] == "teacher" and user_access.get("campus_id") and s.campus_id != user_access["campus_id"]:
        flash("Access denied: Student is not in your assigned campus.", "danger")
        return redirect(url_for("students_list"))

    campus = models.get_campus(db, s.campus_id) if s.campus_id else None
    klass = models.get_class(db, s.class_id) if s.class_id else None
    section = models.get_section(db, s.section_id) if s.section_id else None
    
    attendance_stats = models.get_student_attendance_stats(db, id)
    total = attendance_stats["Present"] + attendance_stats["Absent"] + attendance_stats["Late"]
    attendance_percentage = round(((attendance_stats["Present"] + (attendance_stats["Late"] * 0.5)) / total * 100), 1) if total > 0 else 0

    return render_template("student_view.html",
                           student=s,
                           campus=campus,
                           klass=klass,
                           section=section,
                           attendance_stats=attendance_stats,
                           attendance_percentage=attendance_percentage)

# --- BULK UPLOAD HANDLER (ADMIN ONLY) ---
@app.route("/students/upload", methods=["POST"])
@admin_required
def students_upload():
    file = request.files.get("file")

    if not file:
        flash("Please upload a file", "danger")
        return redirect(url_for("students_list"))

    filename = file.filename.lower()

    try:
        if filename.endswith(".csv"):
            df = pd.read_csv(file)
        elif filename.endswith(".xlsx"):
            df = pd.read_excel(file)
        else:
            flash("Only CSV or XLSX files allowed", "danger")
            return redirect(url_for("students_list"))
    except Exception as e:
        flash(f"Error reading file: {e}", "danger")
        return redirect(url_for("students_list"))

    results = models.bulk_create_students(db, df)
    db.session.commit()
    flash(f"Uploaded: {results['success']} | Failed: {results['failed']}", "success")

    return redirect(url_for("students_list"))

# --- EXPORT ENDPOINTS (ADMIN ONLY) ---
@app.route("/students/export/csv")
@admin_required
def export_students_csv():
    students = models.list_students(db)
    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow(["first_name", "last_name", "admission_no",
                     "campus_id", "class_id", "section_id",
                     "phone", "email", "dob", "notes"])

    for s in students:
        writer.writerow([
            s.first_name,
            s.last_name,
            s.admission_no,
            s.campus_id,
            s.class_id,
            s.section_id,
            s.phone,
            s.email,
            s.dob.isoformat() if s.dob else "",
            s.notes
        ])

    output.seek(0)
    return send_file(io.BytesIO(output.getvalue().encode()),
                     mimetype="text/csv",
                     as_attachment=True,
                     download_name="students.csv")

@app.route("/students/export/xlsx")
@admin_required
def export_students_xlsx():
    students = models.list_students(db)
    
    # Convert SQLAlchemy objects to dicts for DataFrame, handling nested contact
    data = []
    for s in students:
        s_dict = {
            "id": s.id,
            "first_name": s.first_name,
            "last_name": s.last_name,
            "admission_no": s.admission_no,
            "campus_id": s.campus_id,
            "class_id": s.class_id,
            "section_id": s.section_id,
            "phone": s.phone,
            "email": s.email,
            "dob": s.dob.isoformat() if s.dob else None,
            "notes": s.notes,
            "created_at": s.created_at.isoformat() if s.created_at else None
        }
        data.append(s_dict)
        
    df = pd.DataFrame(data)

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        df.to_excel(writer, index=False, sheet_name="Students")

    output.seek(0)
    return send_file(output,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     as_attachment=True,
                     download_name="students.xlsx")

# --- TEACHERS LIST (ADMIN ONLY) ---
@app.route("/teachers")
@admin_required
def teachers_list():
    q = request.args.get("q", "").strip()
    f_campus = request.args.get("campus_id", "")
    
    filter_query = {}

    if q:
        filter_query["$or"] = [
            {"first_name": {"$regex": q}},
            {"last_name": {"$regex": q}},
            {"employee_id": {"$regex": q}},
            {"subject": {"$regex": q}}
        ]
    
    if f_campus:
        filter_query["campus_id"] = to_int(f_campus)
    
    teachers = models.list_teachers(db, filter=filter_query)
    
    campuses = models.list_campuses(db)
    
    # Ensure IDs are strings for consistency in templates
    for t in teachers:
        t.id = str(t.id)

    return render_template("teachers_list.html",
                           teachers=teachers,
                           campuses=campuses,
                           q=q,
                           f_campus=f_campus)

# --- TEACHER CRUD (ADMIN ONLY) ---
@app.route("/teachers/create", methods=["GET", "POST"])
@admin_required
def teachers_create():
    campuses = models.list_campuses(db)
    classes = models.list_classes(db)
    sections = models.list_sections(db)

    if request.method == "POST":
        create_payload = request.form.to_dict()
        
        create_payload["allowed_classes"] = request.form.getlist("allowed_classes")
        create_payload["allowed_sections"] = request.form.getlist("allowed_sections")

        if 'photo' in request.files:
            photo = request.files['photo']
            if photo and photo.filename != '':
                filename = secure_filename(photo.filename)
                photo_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                photo.save(photo_path)
                create_payload['photo_url'] = f"/{app.config['UPLOAD_FOLDER']}/{filename}"
        
        models.create_teacher(db, create_payload)
        flash("Teacher added successfully", "success")
        return redirect(url_for("teachers_list"))

    return render_template("teacher_form.html",
                           teacher=None,
                           campuses=campuses,
                           classes=classes,
                           sections=sections,
                           selected_classes=[],
                           selected_sections=[],
                           form_action=url_for("teachers_create"))

@app.route("/teachers/<id>/edit", methods=["GET", "POST"])
@admin_required
def teachers_edit(id):
    t = models.get_teacher(db, id)
    if not t:
        flash("Teacher not found", "danger")
        return redirect(url_for("teachers_list"))

    campuses = models.list_campuses(db)
    classes = models.list_classes(db)
    sections = models.list_sections(db)

    if request.method == "POST":
        update_payload = request.form.to_dict()
        
        update_payload["allowed_classes"] = request.form.getlist("allowed_classes")
        update_payload["allowed_sections"] = request.form.getlist("allowed_sections")

        if 'photo' in request.files:
            photo = request.files['photo']
            if photo and photo.filename != '':
                filename = secure_filename(photo.filename)
                photo_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                photo.save(photo_path)
                update_payload['photo_url'] = f"/{app.config['UPLOAD_FOLDER']}/{filename}"
        
        models.update_teacher(db, id, update_payload)
        flash("Teacher updated", "success")
        return redirect(url_for("teachers_list"))

    # Need to convert allowed lists to strings for the template to check against
    selected_classes = [str(c) for c in t.access_control.get('allowed_classes', [])]
    selected_sections = [str(s) for s in t.access_control.get('allowed_sections', [])]

    return render_template("teacher_form.html",
                           teacher=t,
                           campuses=campuses,
                           classes=classes,
                           sections=sections,
                           selected_classes=selected_classes,
                           selected_sections=selected_sections,
                           form_action=url_for("teachers_edit", id=id))

@app.route("/teachers/<id>/delete", methods=["POST"])
@admin_required
def teachers_delete(id):
    models.delete_teacher(db, id)
    flash("Teacher deleted", "success")
    return redirect(url_for("teachers_list"))

@app.route("/teachers/<id>/view")
@auth_required
def teachers_view(id):
    user_access = get_current_user_access()
    
    if user_access["role"] == "teacher" and str(id) != session.get("teacher_id"):
        flash("Access denied: You can only view your own profile.", "danger")
        return redirect(url_for("teachers_view", id=session.get("teacher_id")))
        
    t = models.get_teacher(db, id)
    if not t:
        flash("Teacher not found", "danger")
        if user_access["role"] == "admin":
            return redirect(url_for("teachers_list"))
        else:
            return redirect(url_for("dashboard"))

    campus = models.get_campus(db, t.campus_id) if t.campus_id else None
    
    attendance_stats = models.get_teacher_attendance_stats(db, id)
    total = attendance_stats["Present"] + attendance_stats["Absent"] + attendance_stats["Late"]
    attendance_percentage = round(((attendance_stats["Present"] + (attendance_stats["Late"] * 0.5)) / total * 100), 1) if total > 0 else 0

    return render_template("teacher_view.html",
                           teacher=t,
                           campus=campus,
                           attendance_stats=attendance_stats,
                           attendance_percentage=attendance_percentage)

# --- CLASSES CRUD (ADMIN ONLY) ---
@app.route("/classes")
@admin_required
def classes_list():
    f_campus = request.args.get("campus_id", "")
    classes = models.list_classes(db, campus_id=f_campus if f_campus else None)
    campuses = models.list_campuses(db)
    
    # Ensure IDs are strings for consistency in templates
    for cl in classes:
        cl.id = str(cl.id)
    for c in campuses:
        c.id = str(c.id)

    return render_template("classes_list.html", classes=classes, campuses=campuses, f_campus=f_campus)

@app.route("/classes/create", methods=["GET", "POST"])
@admin_required
def classes_create():
    campuses = models.list_campuses(db)
    
    # Ensure IDs are strings for consistency in templates
    for c in campuses:
        c.id = str(c.id)

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        campus_id = request.form.get("campus_id")
        
        models.create_class(db, {"name": name, "campus_id": campus_id})
        flash("Class created successfully", "success")
        return redirect(url_for("classes_list"))

    return render_template("class_form.html",
                           class_obj=None,
                           campuses=campuses,
                           form_action=url_for("classes_create"))

@app.route("/classes/<id>/edit", methods=["GET", "POST"])
@admin_required
def classes_edit(id):
    cl = models.get_class(db, id)
    if not cl:
        flash("Class not found", "danger")
        return redirect(url_for("classes_list"))

    campuses = models.list_campuses(db)
    
    # Ensure IDs are strings for consistency in templates
    cl.id = str(cl.id)
    for c in campuses:
        c.id = str(c.id)


    if request.method == "POST":
        name = request.form.get("name", "").strip()
        campus_id = request.form.get("campus_id")
        
        models.update_class(db, id, {"name": name, "campus_id": campus_id})
        flash("Class updated successfully", "success")
        return redirect(url_for("classes_list"))

    return render_template("class_form.html",
                           class_obj=cl,
                           campuses=campuses,
                           form_action=url_for("classes_edit", id=id))

@app.route("/classes/<id>/delete", methods=["POST"])
@admin_required
def classes_delete(id):
    models.delete_class(db, id)
    flash("Class deleted", "success")
    return redirect(url_for("classes_list"))

# --- SECTIONS CRUD (ADMIN ONLY) ---
@app.route("/sections")
@admin_required
def sections_list():
    sections = models.list_sections(db)
    campuses = models.list_campuses(db)
    classes = models.list_classes(db)
    
    # Ensure IDs are strings for consistency in templates
    for s in sections:
        s.id = str(s.id)
    for c in campuses:
        c.id = str(c.id)
    for cl in classes:
        cl.id = str(cl.id)
        
    return render_template("sections_list.html", sections=sections, campuses=campuses, classes=classes)

@app.route("/sections/create", methods=["GET", "POST"])
@admin_required
def sections_create():
    if request.method == "POST":
        models.create_section(db, request.form.to_dict())
        flash("Section created successfully", "success")
        return redirect(url_for("sections_list"))
    
    campuses = models.list_campuses(db)
    classes = models.list_classes(db)
    
    # Ensure IDs are strings for consistency in templates
    for c in campuses:
        c.id = str(c.id)
    for cl in classes:
        cl.id = str(cl.id)
        cl.campus_id = str(cl.campus_id) if cl.campus_id else None

    return render_template("section_form.html",
                           section=None,
                           campuses=campuses,
                           classes=classes,
                           form_action=url_for("sections_create"))

@app.route("/sections/<id>/edit", methods=["GET", "POST"])
@admin_required
def sections_edit(id):
    section = models.get_section(db, id)
    if not section:
        flash("Section not found", "danger")
        return redirect(url_for("sections_list"))

    if request.method == "POST":
        models.update_section(db, id, request.form.to_dict())
        flash("Section updated successfully", "success")
        return redirect(url_for("sections_list"))
    
    campuses = models.list_campuses(db)
    classes = models.list_classes(db)
    
    # Ensure IDs are strings for consistency in templates
    section.id = str(section.id)
    section.campus_id = str(section.campus_id) if section.campus_id else None
    section.class_id = str(section.class_id) if section.class_id else None

    for c in campuses:
        c.id = str(c.id)
    for cl in classes:
        cl.id = str(cl.id)
        cl.campus_id = str(cl.campus_id) if cl.campus_id else None
        
    return render_template("section_form.html",
                           section=section,
                           campuses=campuses,
                           classes=classes,
                           form_action=url_for("sections_edit", id=id))

@app.route("/sections/<id>/delete", methods=["POST"])
@admin_required
def sections_delete_route(id):
    models.delete_section(db, id)
    flash("Section removed", "success")
    return redirect(url_for("sections_list"))

# --- CAMPUSES CRUD (ADMIN ONLY) ---
@app.route("/campuses")
@admin_required
def campuses_list():
    q = request.args.get("q", "").strip()
    filter_query = {}
    if q:
        filter_query["name"] = q # Will be converted to ilike in models
    
    campuses = models.list_campuses(db, filter=filter_query)
    
    # Ensure IDs are strings for consistency in templates
    for c in campuses:
        c.id = str(c.id)
        
    return render_template("campuses_list.html", campuses=campuses, q=q)

@app.route("/campuses/create", methods=["POST"])
@admin_required
def campuses_create():
    models.create_campus(db, request.form.to_dict())
    flash("Campus created", "success")
    return redirect(url_for("campuses_list"))

@app.route("/campuses/<id>/edit", methods=["GET", "POST"])
@admin_required
def campuses_edit(id):
    campus = models.get_campus(db, id)
    if not campus:
        flash("Campus not found", "danger")
        return redirect(url_for("campuses_list"))
    
    # Ensure ID is string for consistency in template
    campus.id = str(campus.id)

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        address = request.form.get("address", "").strip()
        
        if not name:
            flash("Campus name is required", "danger")
            return render_template("campus_form.html", campus=campus, form_action=url_for("campuses_edit", id=id))
        
        if campus.name == name and campus.address == address:
            flash("No changes made", "info")
            return render_template("campus_form.html", campus=campus, form_action=url_for("campuses_edit", id=id))
        
        models.update_campus(db, id, {"name": name, "address": address})
        flash("Campus updated successfully", "success")
        return redirect(url_for("campuses_list"))

    return render_template("campus_form.html", campus=campus, form_action=url_for("campuses_edit", id=id))

@app.route("/campuses/<id>/delete", methods=["POST"])
@admin_required
def campuses_delete(id):
    models.delete_campus(db, id)
    flash("Campus deleted", "success")
    return redirect(url_for("campuses_list"))

# --- FILE UPLOAD HANDLER ---
@app.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

# --- STUDENT ATTENDANCE SYSTEM ---
@app.route("/attendance/mark", methods=["GET", "POST"])
@auth_required
def attendance_mark():
    user_access = get_current_user_access()

    f_campus = request.args.get("campus_id", "").strip()
    f_class = request.args.get("class_id", "").strip()
    f_section = request.args.get("section_id", "").strip()
    f_date = request.args.get("date", date.today().isoformat())

    teacher_restricted_campus_id = None
    if user_access["role"] == "teacher" and user_access.get("campus_id"):
        teacher_restricted_campus_id = user_access["campus_id"]
        teacher_campus_id_str = str(teacher_restricted_campus_id)
        
        # Enforce campus filter for teachers
        if f_campus and f_campus != teacher_campus_id_str:
            flash("You can only mark attendance for your assigned campus.", "danger")
            return redirect(url_for('attendance_mark', campus_id=teacher_campus_id_str, date=f_date))
            
        f_campus = teacher_campus_id_str

    students = []
    existing_attendance = {}

    query = {}
    if f_campus: query["campus_id"] = to_int(f_campus)
    if f_class: query["class_id"] = to_int(f_class)
    if f_section: query["section_id"] = to_int(f_section)

    # Use list_students to automatically apply class/section filters for teachers
    students = models.list_students(db, filter=query, limit=500, teacher_access=user_access)
    
    # Ensure IDs are strings for consistency in templates
    for s in students:
        s.id = str(s.id)

    student_ids = [to_int(s.id) for s in students]
    if student_ids:
        # Fetch existing attendance from the SQLAlchemy model
        attendance_records = db.session.query(StudentAttendance).filter(
            StudentAttendance.student_id.in_(student_ids),
            StudentAttendance.date == models.parse_date(f_date)
        ).all()
        existing_attendance = {str(r.student_id): r.status for r in attendance_records}

    # Fetch names for display
    campus_name = ""
    if f_campus:
        campus = models.get_campus(db, f_campus)
        if campus: campus_name = campus.name

    class_name = ""
    if f_class:
        cls = models.get_class(db, f_class)
        if cls: class_name = cls.name

    section_name = ""
    if f_section:
        sec = models.get_section(db, f_section)
        if sec: section_name = sec.name

    # Post submission handling
    if request.method == "POST":
        target_date = request.form.get("target_date")
        
        # Collect submitted student IDs from form keys
        submitted_student_ids = [
            to_int(key.split("_")[1]) for key in request.form 
            if key.startswith("status_") and to_int(key.split("_")[1]) is not None
        ]
        
        # Fetch metadata for submitted students
        # Use an in_() query to fetch all required metadata in one go
        students_meta_query = db.session.query(Student).filter(Student.id.in_(submitted_student_ids)).all()
        students_meta = {s.id: s for s in students_meta_query}
        
        attendance_data = []
        for key, value in request.form.items():
            if key.startswith("status_"):
                student_id = to_int(key.split("_")[1])
                student_obj = students_meta.get(student_id)
                
                if student_obj:
                    # Final security check before saving
                    if teacher_restricted_campus_id and student_obj.campus_id != teacher_restricted_campus_id:
                        flash(f"Access denied: Student {student_id} is outside your campus.", "danger")
                        continue
                        
                    attendance_data.append({
                        "student_id": student_id,
                        "class_id": student_obj.class_id,
                        "section_id": student_obj.section_id,
                        "campus_id": student_obj.campus_id,
                        "date": target_date,
                        "status": value
                    })
        
        if attendance_data:
            models.mark_attendance_bulk(db, attendance_data)
            flash(f"Attendance saved for {target_date}", "success")
            
        # Redirect back to the form with the same filters
        return redirect(url_for('attendance_mark', campus_id=f_campus, class_id=f_class, section_id=f_section, date=target_date))

    # Dropdown lists
    if user_access["role"] == "teacher" and teacher_restricted_campus_id:
        campuses = models.list_campuses(db, filter={"id": teacher_restricted_campus_id})
        classes = models.list_classes(db, campus_id=f_campus, teacher_access=user_access)
        sections = models.list_sections(db, class_id=f_class, campus_id=f_campus, teacher_access=user_access)
    else:
        campuses = models.list_campuses(db)
        classes = models.list_classes(db, campus_id=f_campus if f_campus else None)
        section_filter_campus = f_campus if (f_campus and not f_class) else None
        sections = models.list_sections(db, class_id=f_class if f_class else None, campus_id=section_filter_campus)
        
    # Ensure IDs are strings for consistency in templates
    for c in campuses: c.id = str(c.id)
    for cl in classes: cl.id = str(cl.id)
    for s in sections: s.id = str(s.id)


    return render_template("attendance_mark.html",
                           students=students,
                           campuses=campuses,
                           classes=classes,
                           sections=sections,
                           f_campus=f_campus,
                           f_class=f_class,
                           f_section=f_section,
                           f_date=f_date,
                           existing_attendance=existing_attendance,
                           campus_name=campus_name,
                           class_name=class_name,
                           section_name=section_name)

@app.route("/students/<id>/attendance")
@auth_required
def student_attendance_view(id):
    s = models.get_student(db, id)
    if not s:
        flash("Student not found", "danger")
        return redirect(url_for("students_list"))

    user_access = get_current_user_access()
    if user_access["role"] == "teacher" and user_access.get("campus_id") and s.campus_id != user_access["campus_id"]:
        flash("Access denied: Student is not in your assigned campus.", "danger")
        return redirect(url_for("students_list"))
    
    # Ensure ID is string for consistency in templates
    s.id = str(s.id)

    try:
        year = int(request.args.get("year", datetime.now().year))
        month = int(request.args.get("month", datetime.now().month))
    except:
        year = datetime.now().year
        month = datetime.now().month

    records = models.get_student_monthly_attendance(db, id, year, month)
    attendance_map = {r['date']: r['status'] for r in records}

    cal = calendar.Calendar()
    month_days = cal.monthdayscalendar(year, month)
    
    stats = {"Present": 0, "Absent": 0, "Late": 0}
    for status in attendance_map.values():
        if status in stats:
            stats[status] += 1

    current_date = datetime(year, month, 1)

    return render_template("student_attendance.html",
                           student=s,
                           calendar_weeks=month_days,
                           year=year,
                           month=month,
                           attendance_map=attendance_map,
                           current_date=current_date,
                           stats=stats)

# --- TEACHER ATTENDANCE SYSTEM ---
@app.route("/teacher-attendance/mark", methods=["GET", "POST"])
@admin_required
def teacher_attendance_mark():
    f_campus = request.args.get("campus_id", "").strip()
    f_date = request.args.get("date", date.today().isoformat())
    session_type = request.args.get("session", "morning")

    teachers = []
    existing_attendance = {}

    query = {}
    if f_campus: query["campus_id"] = to_int(f_campus)
    
    teachers = models.list_teachers(db, filter=query)
    
    # Ensure IDs are strings for consistency in templates
    for t in teachers:
        t.id = str(t.id)

    teacher_ids = [to_int(t.id) for t in teachers]
    if teacher_ids:
        # Fetch existing attendance
        date_obj = models.parse_date(f_date)
        attendance_records = db.session.query(TeacherAttendance).filter(
            TeacherAttendance.teacher_id.in_(teacher_ids),
            TeacherAttendance.date == date_obj,
            TeacherAttendance.session == session_type
        ).all()
        existing_attendance = {str(r.teacher_id): r.status for r in attendance_records}

    campus_name = ""
    if f_campus:
        campus = models.get_campus(db, f_campus)
        if campus: campus_name = campus.name

    if request.method == "POST":
        target_date = request.form.get("target_date")
        target_session = request.form.get("session")
        
        # Collect submitted teacher IDs from form keys
        submitted_teacher_ids = [
            to_int(key.split("_")[1]) for key in request.form 
            if key.startswith("status_") and to_int(key.split("_")[1]) is not None
        ]

        # Fetch metadata for submitted teachers
        teachers_meta_query = db.session.query(Teacher).filter(Teacher.id.in_(submitted_teacher_ids)).all()
        teachers_meta = {t.id: t for t in teachers_meta_query}
        
        attendance_data = []
        for key, value in request.form.items():
            if key.startswith("status_"):
                teacher_id = to_int(key.split("_")[1])
                teacher_obj = teachers_meta.get(teacher_id)
                
                if teacher_obj:
                    attendance_data.append({
                        "teacher_id": teacher_id,
                        "campus_id": teacher_obj.campus_id,
                        "date": target_date,
                        "session": target_session,
                        "status": value
                    })
        
        if attendance_data:
            models.mark_teacher_attendance(db, attendance_data)
            flash(f"Teacher {target_session} attendance saved for {target_date}", "success")
            
        return redirect(url_for('teacher_attendance_mark', campus_id=f_campus, date=target_date, session=target_session))

    campuses = models.list_campuses(db)
    # Ensure IDs are strings for consistency in templates
    for c in campuses: c.id = str(c.id)


    return render_template("teacher_attendance_mark.html",
                           teachers=teachers,
                           campuses=campuses,
                           f_campus=f_campus,
                           f_date=f_date,
                           session=session_type,
                           existing_attendance=existing_attendance,
                           campus_name=campus_name)

@app.route("/teachers/<id>/attendance")
@auth_required
def teacher_attendance_view(id):
    t = models.get_teacher(db, id)
    if not t:
        flash("Teacher not found", "danger")
        return redirect(url_for("teachers_list"))
    
    user_access = get_current_user_access()
    if user_access["role"] == "teacher" and str(t.id) != session.get("teacher_id"):
        flash("Access denied: You can only view your own attendance.", "danger")
        return redirect(url_for("teachers_view", id=session.get("teacher_id")))

    # Ensure ID is string for consistency in templates
    t.id = str(t.id)

    try:
        year = int(request.args.get("year", datetime.now().year))
        month = int(request.args.get("month", datetime.now().month))
    except:
        year = datetime.now().year
        month = datetime.now().month

    records = models.get_teacher_monthly_attendance(db, id, year, month)
    attendance_map = {}
    for r in records:
        date_key = r['date']
        if date_key not in attendance_map:
            attendance_map[date_key] = {}
        attendance_map[date_key][r['session']] = r['status']

    cal = calendar.Calendar()
    month_days = cal.monthdayscalendar(year, month)
    
    stats = {"Present": 0, "Absent": 0, "Late": 0}
    for status_dict in attendance_map.values():
        for status in status_dict.values():
            if status in stats:
                stats[status] += 1

    current_date = datetime(year, month, 1)

    return render_template("teacher_attendance.html",
                           teacher=t,
                           calendar_weeks=month_days,
                           year=year,
                           month=month,
                           attendance_map=attendance_map,
                           current_date=current_date,
                           stats=stats)

# --- CLUB TASK SYSTEM (NEW FEATURE) ---
@app.route("/club-tasks")
@auth_required
def club_tasks_list():
    user_access = get_current_user_access()

    # Filters
    f_campus = request.args.get("campus_id", "").strip()
    f_class = request.args.get("class_id", "").strip()
    f_section = request.args.get("section_id", "").strip()
    f_date_from = request.args.get("date_from", "").strip()
    f_date_to = request.args.get("date_to", "").strip()

    query = {}
    if f_campus: query["target_campus_id"] = to_int(f_campus)
    if f_class: query["target_class_id"] = to_int(f_class)
    if f_section: query["target_section_id"] = to_int(f_section)

    if f_date_from or f_date_to:
        date_query = {}
        if f_date_from:
            date_query["$gte"] = datetime.strptime(f_date_from, '%Y-%m-%d')
        if f_date_to:
            # Add one day to include the end date in the filter
            end_date = datetime.strptime(f_date_to, '%Y-%m-%d') + timedelta(days=1)
            date_query["$lte"] = end_date
            
        if date_query:
            query["created_at"] = date_query

    # Fetch data
    tasks = models.list_club_tasks(db, filter=query, teacher_access=user_access)
    
    # Fetch status summary for all tasks
    task_ids = [t.id for t in tasks]
    task_summaries = models.get_club_task_summary_stats(db, task_ids)

    # Fetch related names for display
    campus_map = {str(c.id): c.name for c in models.list_campuses(db)}
    class_map = {str(cl.id): cl.name for cl in models.list_classes(db)}
    section_map = {str(s.id): s.name for s in models.list_sections(db)}


    # Merge summaries into tasks
    for task in tasks:
        task_id_str = str(task.id)
        # Default stats if no records exist in club_task_status
        task.summary_stats = task_summaries.get(task_id_str, {'Pending': 0, 'In Progress': 0, 'Completed': 0, 'Total': 0, 'Completion_Percent': 0})
        
        # Convert IDs to strings for template logic consistency
        task.id = str(task.id)
        task.target_campus_id = str(task.target_campus_id) if task.target_campus_id else None
        task.target_class_id = str(task.target_class_id) if task.target_class_id else None
        task.target_section_id = str(task.target_section_id) if task.target_section_id else None
        
        # Add display names for template
        task.campus_name = campus_map.get(task.target_campus_id)
        task.class_name = class_map.get(task.target_class_id)
        task.section_name = section_map.get(task.target_section_id)


    # Dropdowns for filter
    campus_filter = None
    if user_access["role"] == "teacher" and user_access.get("campus_id"):
        campus_filter = {"id": user_access["campus_id"]}
        
    campuses = models.list_campuses(db, filter=campus_filter)
    classes = models.list_classes(db, teacher_access=user_access)
    sections = models.list_sections(db, teacher_access=user_access)
    
    # Ensure IDs are strings for consistency in templates
    for c in campuses: c.id = str(c.id)
    for cl in classes: cl.id = str(cl.id)
    for s in sections: s.id = str(s.id)

    return render_template("club_tasks_list.html",
                           tasks=tasks,
                           campuses=campuses,
                           classes=classes,
                           sections=sections,
                           f_campus=f_campus,
                           f_class=f_class,
                           f_section=f_section,
                           f_date_from=f_date_from,
                           f_date_to=f_date_to)

@app.route("/club-tasks/create", methods=["GET", "POST"])
@auth_required
def club_tasks_create():
    user_access = get_current_user_access()
    
    campus_filter = None
    if user_access["role"] == "teacher" and user_access.get("campus_id"):
        campus_filter = {"id": user_access["campus_id"]}
        
    campuses = models.list_campuses(db, filter=campus_filter)
    classes = models.list_classes(db, teacher_access=user_access)
    sections = models.list_sections(db, teacher_access=user_access)

    # Convert IDs back to strings for JS consumption in the template
    def serialize_list(data_list):
        serialized = []
        for item in data_list:
            item_dict = {}
            for k, v in item.__dict__.items():
                if not k.startswith('_') and k != 'metadata' and not callable(v):
                    item_dict[k] = str(v) if isinstance(v, int) else v
            serialized.append(item_dict)
        return serialized

    serialized_sections = serialize_list(sections)

    default_campus_id = str(user_access["campus_id"]) if user_access["role"] == "teacher" and user_access.get("campus_id") else None

    # Ensure IDs are strings for consistency in templates
    for c in campuses: c.id = str(c.id)
    for cl in classes: cl.id = str(cl.id)


    if request.method == "POST":
        payload = request.form.to_dict()
        
        if user_access["role"] == "teacher":
            teacher_id = to_int(session.get("teacher_id"))
            teacher_obj = models.get_teacher(db, teacher_id)
            assigned_by_name = f"{teacher_obj.first_name} {teacher_obj.last_name}".strip()
            
            payload["assigned_by_id"] = teacher_id
            payload["assigned_by_name"] = assigned_by_name
            
            if default_campus_id and payload.get("target_campus_id") and payload["target_campus_id"] != default_campus_id:
                flash("Error: You can only assign tasks within your assigned campus.", "danger")
                return redirect(url_for("club_tasks_list"))

        else: # Admin
            payload["assigned_by_id"] = "admin"
            payload["assigned_by_name"] = session.get("admin_user", "Admin")

        models.create_club_task(db, payload)
        flash("Club Task created successfully", "success")
        return redirect(url_for("club_tasks_list"))

    return render_template("club_task_form.html",
                           task=None,
                           campuses=campuses,
                           classes=classes,
                           sections=serialized_sections, # PASS SERIALIZED SECTIONS
                           default_campus_id=default_campus_id,
                           user_role=user_access["role"],
                           form_action=url_for("club_tasks_create"))


@app.route("/club-tasks/<id>/delete", methods=["POST"])
@admin_required
def club_tasks_delete(id):
    models.delete_club_task(db, id)
    # The status records are deleted via CASCADE in SQLAlchemy model definition
    flash("Club Task and associated statuses deleted", "success")
    return redirect(url_for("club_tasks_list"))


@app.route("/club-tasks/<id>/status", methods=["GET", "POST"])
@auth_required
def club_tasks_status(id):
    # This call loads the task and converts its IDs to strings, but leaves due_date as date object (fixed in models.py)
    task = models.get_club_task(db, id)
    if not task:
        flash("Club Task not found", "danger")
        return redirect(url_for("club_tasks_list"))
        
    user_access = get_current_user_access()
    
    # Teacher Access Control: Check if the teacher should see this task
    if user_access["role"] == "teacher":
        task_campus_id = to_int(task.target_campus_id)
        task_class_id = to_int(task.target_class_id)
        task_section_id = to_int(task.target_section_id)
        task_target_type = task.target_type
        
        allowed_campus = user_access.get("campus_id")
        allowed_classes = user_access.get("allowed_classes", [])
        allowed_sections = user_access.get("allowed_sections", [])

        is_allowed = False
        if task_target_type == 'all':
            is_allowed = True
        elif task_target_type == 'campus' and task_campus_id == allowed_campus:
            is_allowed = True
        elif task_target_type == 'class' and task_campus_id == allowed_campus and task_class_id in allowed_classes:
            is_allowed = True
        elif task_target_type == 'section' and task_campus_id == allowed_campus and task_class_id in allowed_classes and task_section_id in allowed_sections:
            is_allowed = True
        
        if not is_allowed:
            flash("Access denied: This task is not assigned to your teaching scope.", "danger")
            return redirect(url_for("club_tasks_list"))


    # --- Determine Target Student Filter ---
    student_query = {}
    
    # 1. Start with the most specific target filter from the Task
    if task.target_type == "section" and task.target_section_id:
        student_query["section_id"] = to_int(task.target_section_id)
    elif task.target_type == "class" and task.target_class_id:
        student_query["class_id"] = to_int(task.target_class_id)
    elif task.target_type == "campus" and task.target_campus_id:
        student_query["campus_id"] = to_int(task.target_campus_id)
    elif task.target_type == "all":
        pass

    # Get the final list of students
    students = models.list_students(db, filter=student_query, limit=500, teacher_access=user_access)
    
    # Ensure IDs are strings for consistency in templates
    for s in students:
        s.id = str(s.id)
        s.campus_id = str(s.campus_id) if s.campus_id else None
        s.class_id = str(s.class_id) if s.class_id else None
        s.section_id = str(s.section_id) if s.section_id else None

    student_ids = [to_int(s.id) for s in students]
    
    # Get existing status
    status_map = models.get_club_task_status_map(db, id, student_ids)

    # Add relevant names for display
    campus = models.get_campus(db, task.target_campus_id) if task.target_campus_id else None
    klass = models.get_class(db, task.target_class_id) if task.target_class_id else None
    section = models.get_section(db, task.target_section_id) if task.target_section_id else None

    # Maps for student display
    class_name_map = {str(c.id): c.name for c in models.list_classes(db)}
    section_name_map = {str(s.id): s.name for s in models.list_sections(db)}
    
    # Handle POST submission
    if request.method == "POST":
        
        update_records = []
        teacher_id_str = session.get("teacher_id") or "admin" # ID of the person marking
        
        for student in students:
            student_id = to_int(student.id)
            form_key = f"status_{student.id}"
            status = request.form.get(form_key)
            
            if status:
                record = {
                    "student_id": student_id,
                    "status": status,
                    "teacher_id": teacher_id_str,
                    "campus_id": to_int(student.campus_id),
                    "class_id": to_int(student.class_id),
                    "section_id": to_int(student.section_id),
                }
                if status == 'Completed':
                    record["date_completed"] = date.today().isoformat()
                
                update_records.append(record)

        if update_records:
            models.update_club_task_status_bulk(db, id, update_records)
            flash("Club Task statuses updated successfully.", "success")
        else:
            flash("No statuses were selected for update.", "info")
            
        return redirect(url_for("club_tasks_status", id=id))

    return render_template("club_task_status.html",
                           task=task,
                           students=students,
                           status_map=status_map,
                           campus=campus,
                           klass=klass,
                           section=section,
                           class_name_map=class_name_map,
                           section_name_map=section_name_map)


# --- API ENDPOINTS FOR DYNAMIC LOADING ---
@app.route("/api/classes")
@auth_required
def api_classes():
    user_access = get_current_user_access()
    campus_id_str = request.args.get("campus_id")
    
    if user_access["role"] == "teacher" and user_access.get("campus_id"):
        teacher_campus_id_str = str(user_access["campus_id"])
        
        if campus_id_str and campus_id_str != teacher_campus_id_str:
            return jsonify([])
        
        campus_id_str = teacher_campus_id_str

    classes = models.list_classes(db, campus_id=campus_id_str if campus_id_str else None, teacher_access=user_access)
    
    serialized_classes = []
    for c in classes:
        c_dict = {
            "id": str(c.id), # Use 'id' consistently for API
            "name": c.name,
            "campus_id": str(c.campus_id) if c.campus_id else ""
        }
        serialized_classes.append(c_dict)
        
    return jsonify(serialized_classes)

@app.route("/api/sections")
@auth_required
def api_sections():
    user_access = get_current_user_access()
    class_id_str = request.args.get("class_id")
    campus_id_str = request.args.get("campus_id")

    if user_access["role"] == "teacher" and user_access.get("campus_id"):
        teacher_campus_id_str = str(user_access["campus_id"])
        
        if campus_id_str and campus_id_str != teacher_campus_id_str:
            return jsonify([])
        
        if not campus_id_str:
            campus_id_str = teacher_campus_id_str

    sections = models.list_sections(db,
                                    class_id=class_id_str if class_id_str else None,
                                    campus_id=campus_id_str if campus_id_str else None,
                                    teacher_access=user_access)
    
    serialized_sections = []
    for s in sections:
        s_dict = {
            "id": str(s.id), # Use 'id' consistently for API
            "name": s.name,
            "campus_id": str(s.campus_id) if s.campus_id else "",
            "class_id": str(s.class_id) if s.class_id else ""
        }
        serialized_sections.append(s_dict)
        
    return jsonify(serialized_sections)

# --- RUN SERVER ---
if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=5000,
        debug=True
    )