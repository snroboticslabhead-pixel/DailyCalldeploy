from db_setup import db, Campus, Class, Section, Teacher, Student, StudentAttendance, TeacherAttendance, ClubTask, ClubTaskStatus, clean_str
from datetime import datetime, date
from sqlalchemy import func, or_, and_, cast
from sqlalchemy.orm import aliased, joinedload
from sqlalchemy.sql import expression
from werkzeug.security import generate_password_hash, check_password_hash
import pandas as pd
import io

# --- Helpers ---
# We use Python int/str conversion instead of MongoDB's to_oid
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

def parse_date(date_str):
    if not date_str:
        return None
    try:
        # Tries to parse date from 'YYYY-MM-DD'
        if isinstance(date_str, str):
            return datetime.strptime(date_str, '%Y-%m-%d').date()
        # Handle pandas/numpy date objects if they slipped through
        elif hasattr(date_str, 'to_pydatetime'):
            return date_str.to_pydatetime().date()
        elif isinstance(date_str, date):
             return date_str
        return None
    except ValueError:
        return None
    except Exception:
         return None

# Helper to handle the comma-separated ID lists in Teacher model
def serialize_id_list(id_list):
    return ",".join([str(to_int(i)) for i in id_list if to_int(i) is not None])

def deserialize_id_list(id_str):
    if not id_str:
        return []
    return [to_int(i) for i in id_str.split(',') if to_int(i) is not None]

# ---------------- CAMPUSES ----------------

def create_campus(db_session, data):
    name = clean_str(data.get("name"))
    address = clean_str(data.get("address"))
    
    existing = db_session.session.query(Campus).filter(Campus.name == name).first()
    if existing:
        return existing.id

    doc = Campus(name=name, address=address)
    db_session.session.add(doc)
    db_session.session.commit()
    return doc.id

def list_campuses(db_session, filter=None):
    query = db_session.session.query(Campus)
    if filter and filter.get("id"):
        query = query.filter(Campus.id == to_int(filter["id"]))
    if filter and filter.get("name"):
        query = query.filter(Campus.name.ilike(f'%{filter["name"]}%'))
    
    return query.order_by(Campus.name).all()

def get_campus(db_session, id_str):
    _id = to_int(id_str)
    return db_session.session.query(Campus).get(_id) if _id else None

def update_campus(db_session, id_str, data):
    _id = to_int(id_str)
    campus = db_session.session.query(Campus).get(_id)
    if not campus: return False
    
    campus.name = clean_str(data.get("name"))
    campus.address = clean_str(data.get("address"))
    
    try:
        db_session.session.commit()
        return True
    except:
        db_session.session.rollback()
        return False

def delete_campus(db_session, id_str):
    _id = to_int(id_str)
    campus = db_session.session.query(Campus).get(_id)
    if not campus: return False
    
    try:
        db_session.session.delete(campus)
        db_session.session.commit()
        return True
    except:
        db_session.session.rollback()
        return False

# ---------------- SECTIONS ----------------

def create_section(db_session, data):
    name = clean_str(data.get("name"))
    campus_id = to_int(data.get("campus_id"))
    class_id = to_int(data.get("class_id"))

    existing = db_session.session.query(Section).filter(
        Section.name == name,
        Section.campus_id == campus_id,
        Section.class_id == class_id
    ).first()
    if existing:
        return existing.id

    doc = Section(name=name, campus_id=campus_id, class_id=class_id)
    db_session.session.add(doc)
    db_session.session.commit()
    return doc.id

def list_sections(db_session, campus_id=None, class_id=None, teacher_access=None):
    query = db_session.session.query(Section)
    
    if campus_id: query = query.filter(Section.campus_id == to_int(campus_id))
    if class_id: query = query.filter(Section.class_id == to_int(class_id))
    
    if teacher_access and teacher_access.get("role") == "teacher":
        teacher_campus_id = teacher_access.get("campus_id")
        allowed_classes = teacher_access.get("allowed_classes", [])
        allowed_sections = teacher_access.get("allowed_sections", [])

        # Campus filtering (must match teacher's campus if set)
        if teacher_campus_id:
            # Removed the premature count/return, let the main query handle the filtering
            query = query.filter(Section.campus_id == teacher_campus_id)

        # Class filtering (must be in allowed list if set)
        if allowed_classes:
            query = query.filter(Section.class_id.in_(allowed_classes))
            
        # Section filtering (Only show sections the teacher manages, if not filtering by class)
        # Note: This logic is complex. For dropdowns, we usually want all sections of an allowed class.
        # If no class is explicitly selected in the dropdown, restrict to allowed_sections.
        if allowed_sections and not class_id:
             # Apply section filter only if no specific class is requested AND allowed_classes is empty.
             # If allowed_classes is present, it's generally to see sections *within* those classes.
             if not allowed_classes:
                 query = query.filter(Section.id.in_(allowed_sections))
             
    return query.order_by(Section.name).all()

def get_section(db_session, id_str):
    _id = to_int(id_str)
    return db_session.session.query(Section).get(_id) if _id else None

def update_section(db_session, id_str, data):
    _id = to_int(id_str)
    section = db_session.session.query(Section).get(_id)
    if not section: return False
    
    section.name = clean_str(data.get("name"))
    section.campus_id = to_int(data.get("campus_id"))
    section.class_id = to_int(data.get("class_id"))
    
    try:
        db_session.session.commit()
        return True
    except:
        db_session.session.rollback()
        return False

def delete_section(db_session, id_str):
    _id = to_int(id_str)
    section = db_session.session.query(Section).get(_id)
    if not section: return False
    
    try:
        db_session.session.delete(section)
        db_session.session.commit()
        return True
    except:
        db_session.session.rollback()
        return False

# ---------------- CLASSES ----------------

def create_class(db_session, data):
    name = clean_str(data.get("name"))
    campus_id = to_int(data.get("campus_id"))

    existing = db_session.session.query(Class).filter(
        Class.name == name,
        Class.campus_id == campus_id
    ).first()
    if existing:
        return existing.id

    doc = Class(name=name, campus_id=campus_id)
    db_session.session.add(doc)
    db_session.session.commit()
    return doc.id

def list_classes(db_session, campus_id=None, teacher_access=None):
    query = db_session.session.query(Class)
    
    if campus_id: query = query.filter(Class.campus_id == to_int(campus_id))

    if teacher_access and teacher_access.get("role") == "teacher":
        teacher_campus_id = teacher_access.get("campus_id")
        allowed_classes = teacher_access.get("allowed_classes", [])
        
        # Campus filtering (must match teacher's campus if set)
        if teacher_campus_id:
            # Removed the premature count/return, let the main query handle the filtering
            query = query.filter(Class.campus_id == teacher_campus_id)

        # Class filtering (must be in allowed list if set)
        if allowed_classes:
            query = query.filter(Class.id.in_(allowed_classes))

    return query.order_by(Class.name).all()

def get_class(db_session, id_str):
    _id = to_int(id_str)
    return db_session.session.query(Class).get(_id) if _id else None

def update_class(db_session, id_str, data):
    _id = to_int(id_str)
    cls = db_session.session.query(Class).get(_id)
    if not cls: return False
    
    cls.name = clean_str(data.get("name"))
    cls.campus_id = to_int(data.get("campus_id"))
    
    try:
        db_session.session.commit()
        return True
    except:
        db_session.session.rollback()
        return False

def delete_class(db_session, id_str):
    _id = to_int(id_str)
    cls = db_session.session.query(Class).get(_id)
    if not cls: return False
    
    try:
        db_session.session.delete(cls)
        db_session.session.commit()
        return True
    except:
        db_session.session.rollback()
        return False

# ---------------- STUDENTS ----------------

def create_student(db_session, data):
    admission_no = clean_str(data.get("admission_no"))
    existing = db_session.session.query(Student).filter(Student.admission_no == admission_no).first()
    
    if existing:
        return existing.id

    doc = Student(
        first_name=clean_str(data.get("first_name")),
        last_name=clean_str(data.get("last_name")),
        admission_no=admission_no,
        campus_id=to_int(data.get("campus_id")),
        class_id=to_int(data.get("class_id")),
        section_id=to_int(data.get("section_id")),
        dob=parse_date(data.get("dob")),
        phone=clean_str(data.get("phone")),
        email=clean_str(data.get("email")),
        notes=clean_str(data.get("notes")),
    )
    
    if data.get("photo_url"):
        doc.photo_url = data.get("photo_url")
    
    db_session.session.add(doc)
    db_session.session.commit()
    return doc.id

def list_students(db_session, filter=None, limit=1000, teacher_access=None):
    # EAGER LOAD the related objects (Campus, Class, Section)
    query = db_session.session.query(Student).options(
        joinedload(Student.campus),
        joinedload(Student.class_obj), # Using class_obj as defined in db_setup.py
        joinedload(Student.section)
    )
    
    if filter:
        if filter.get("campus_id"): query = query.filter(Student.campus_id == to_int(filter["campus_id"]))
        if filter.get("class_id"): query = query.filter(Student.class_id == to_int(filter["class_id"]))
        if filter.get("section_id"): query = query.filter(Student.section_id == to_int(filter["section_id"]))
        
        # Handle complex OR filter for search (q)
        if filter.get("$or"):
            or_clauses = []
            for clause in filter["$or"]:
                # Assuming regex logic is adapted to SQLAlchemy ilike
                if "first_name" in clause:
                    regex = clause["first_name"]["$regex"]
                    or_clauses.append(Student.first_name.ilike(f'%{regex}%'))
                elif "last_name" in clause:
                    regex = clause["last_name"]["$regex"]
                    or_clauses.append(Student.last_name.ilike(f'%{regex}%'))
                elif "admission_no" in clause:
                    regex = clause["admission_no"]["$regex"]
                    or_clauses.append(Student.admission_no.ilike(f'%{regex}%'))
            if or_clauses:
                query = query.filter(or_(*or_clauses))

    if teacher_access and teacher_access.get("role") == "teacher":
        teacher_filter = []
        teacher_campus_id = teacher_access.get("campus_id")
        
        # Campus filtering (must match teacher's campus if set)
        if teacher_campus_id:
            query = query.filter(Student.campus_id == teacher_campus_id)
        
        # Class filtering (must be in allowed list if set)
        allowed_classes = teacher_access.get("allowed_classes", [])
        if allowed_classes:
            query = query.filter(Student.class_id.in_(allowed_classes))

        # Section filtering (Only show sections the teacher manages, if not filtering by class)
        allowed_sections = teacher_access.get("allowed_sections", [])
        if allowed_sections and not filter.get("class_id"):
             # Apply section filter only if no specific class is requested AND allowed_classes is empty.
             # If allowed_classes is present, it's generally to see students in those classes.
             if not allowed_classes:
                 query = query.filter(Student.section_id.in_(allowed_sections))
            
    return query.order_by(Student.created_at.desc()).limit(limit).all()

def get_student(db_session, id_str):
    _id = to_int(id_str)
    student = db_session.session.query(Student).get(_id) if _id else None
    
    # Add section_display field for compatibility (since it was in the old model)
    if student:
        # NOTE: section_display is not a real column anymore. It should be handled by the form.
        pass
        
    return student

def update_student(db_session, id_str, data):
    _id = to_int(id_str)
    student = db_session.session.query(Student).get(_id)
    if not student: return False
    
    student.first_name = clean_str(data.get("first_name"))
    student.last_name = clean_str(data.get("last_name"))
    student.admission_no = clean_str(data.get("admission_no"))
    
    # Handle campus, class, section IDs - ensure they're properly converted
    campus_id = data.get("campus_id")
    if campus_id:
        student.campus_id = to_int(campus_id)
    else:
        student.campus_id = None
        
    class_id = data.get("class_id")
    if class_id:
        student.class_id = to_int(class_id)
    else:
        student.class_id = None
        
    section_id = data.get("section_id")
    if section_id:
        student.section_id = to_int(section_id)
    else:
        student.section_id = None
    
    # student.section_display = clean_str(data.get("section_name")) # REMOVED

    student.dob = parse_date(data.get("dob"))
    student.phone = clean_str(data.get("phone"))
    student.email = clean_str(data.get("email"))
    student.notes = clean_str(data.get("notes"))
    
    if data.get("photo_url"):
        student.photo_url = data.get("photo_url")
    
    try:
        db_session.session.commit()
        return True
    except:
        db_session.session.rollback()
        return False

def delete_student(db_session, id_str):
    _id = to_int(id_str)
    student = db_session.session.query(Student).get(_id)
    if not student: return False
    
    try:
        db_session.session.delete(student)
        db_session.session.commit()
        return True
    except:
        db_session.session.rollback()
        return False

def search_students(db_session, q, limit=50):
    if not q: return list_students(db_session, limit=limit)
    
    q_filter = f'%{q}%'
    query = db_session.session.query(Student).filter(
        or_(
            Student.first_name.ilike(q_filter),
            Student.last_name.ilike(q_filter),
            Student.admission_no.ilike(q_filter)
        )
    ).order_by(Student.created_at.desc()).limit(limit)
    
    return query.all()

def bulk_create_students(db_session, df):
    success = 0
    failed = 0

    for _, row in df.iterrows():
        fname = clean_str(row.get("first_name"))
        adm_no = clean_str(row.get("admission_no"))
        
        if not fname or not adm_no:
            failed += 1
            continue

        campus_name = clean_str(row.get("campus"))
        campus_id = None
        if campus_name:
            campus_id = create_campus(db_session, {"name": campus_name, "address": ""})

        class_name = clean_str(row.get("class"))
        class_id = None
        if class_name:
            class_id = create_class(db_session, {"name": class_name, "campus_id": campus_id})

        section_name = clean_str(row.get("section"))
        section_id = None
        if section_name:
            section_id = create_section(db_session, {
                "name": section_name,
                "campus_id": campus_id,
                "class_id": class_id
            })

        data = {
            "first_name": fname,
            "last_name": clean_str(row.get("last_name")),
            "admission_no": adm_no,
            "phone": clean_str(row.get("phone")),
            "email": clean_str(row.get("email")),
            "dob": clean_str(row.get("dob")),
            "notes": clean_str(row.get("notes")),
            "campus_id": campus_id,
            "class_id": class_id,
            "section_id": section_id,
        }

        try:
            create_student(db_session, data)
            success += 1
        except Exception as e:
            print(f"Bulk Student Creation Error: {e}")
            failed += 1

    return {"success": success, "failed": failed}


# ---------------- TEACHERS ----------------

def create_teacher(db_session, data):
    employee_id = clean_str(data.get("employee_id"))
    existing = db_session.session.query(Teacher).filter(Teacher.employee_id == employee_id).first()
    
    password = clean_str(data.get("password")) or "password123"
    
    if existing:
        return existing.id

    doc = Teacher(
        first_name=clean_str(data.get("first_name")),
        last_name=clean_str(data.get("last_name")),
        employee_id=employee_id,
        password=password,
        campus_id=to_int(data.get("campus_id")),
        subject=clean_str(data.get("subject")),
        phone=clean_str(data.get("phone")),
        email=clean_str(data.get("email")),
        qualification=clean_str(data.get("qualification")),
        experience=clean_str(data.get("experience")),
        notes=clean_str(data.get("notes")),
        # Store allowed IDs as comma-separated strings
        allowed_classes_str=serialize_id_list(data.get("allowed_classes", [])),
        allowed_sections_str=serialize_id_list(data.get("allowed_sections", []))
    )
    
    if data.get("photo_url"):
        doc.photo_url = data.get("photo_url")
    
    db_session.session.add(doc)
    db_session.session.commit()
    return doc.id

def list_teachers(db_session, filter=None, limit=1000):
    query = db_session.session.query(Teacher).options(joinedload(Teacher.campus)) # ADDED EAGER LOADING
    
    if filter:
        if filter.get("campus_id"): query = query.filter(Teacher.campus_id == to_int(filter["campus_id"]))
        
        # Handle complex OR filter for search (q)
        if filter.get("$or"):
            or_clauses = []
            for clause in filter["$or"]:
                if "first_name" in clause:
                    regex = clause["first_name"]["$regex"]
                    or_clauses.append(Teacher.first_name.ilike(f'%{regex}%'))
                elif "last_name" in clause:
                    regex = clause["last_name"]["$regex"]
                    or_clauses.append(Teacher.last_name.ilike(f'%{regex}%'))
                elif "employee_id" in clause:
                    regex = clause["employee_id"]["$regex"]
                    or_clauses.append(Teacher.employee_id.ilike(f'%{regex}%'))
                elif "subject" in clause:
                    regex = clause["subject"]["$regex"]
                    or_clauses.append(Teacher.subject.ilike(f'%{regex}%'))
            if or_clauses:
                query = query.filter(or_(*or_clauses))
        
        if filter.get("id"):
            query = query.filter(Teacher.id == to_int(filter["id"]))

    return query.order_by(Teacher.created_at.desc()).limit(limit).all()

def get_teacher(db_session, id_str):
    _id = to_int(id_str)
    teacher = db_session.session.query(Teacher).get(_id)
    
    if teacher:
        # Manually attach the "access_control" data structure to emulate MongoDB doc
        teacher.access_control = {
            "campus_id": teacher.campus_id,
            "allowed_classes": deserialize_id_list(teacher.allowed_classes_str),
            "allowed_sections": deserialize_id_list(teacher.allowed_sections_str),
        }
    return teacher

def update_teacher(db_session, id_str, data):
    _id = to_int(id_str)
    teacher = db_session.session.query(Teacher).get(_id)
    if not teacher: return False
    
    teacher.first_name = clean_str(data.get("first_name"))
    teacher.last_name = clean_str(data.get("last_name"))
    teacher.employee_id = clean_str(data.get("employee_id"))
    teacher.campus_id = to_int(data.get("campus_id"))
    teacher.subject = clean_str(data.get("subject"))
    teacher.phone = clean_str(data.get("phone"))
    teacher.email = clean_str(data.get("email"))
    teacher.qualification = clean_str(data.get("qualification"))
    teacher.experience = clean_str(data.get("experience"))
    teacher.notes = clean_str(data.get("notes"))
    
    new_password = clean_str(data.get("password"))
    if new_password:
        teacher.password = new_password
        
    if data.get("photo_url"):
        teacher.photo_url = data.get("photo_url")

    # Update access control strings
    teacher.allowed_classes_str = serialize_id_list(data.get("allowed_classes", []))
    teacher.allowed_sections_str = serialize_id_list(data.get("allowed_sections", []))
    
    try:
        db_session.session.commit()
        return True
    except:
        db_session.session.rollback()
        return False

def delete_teacher(db_session, id_str):
    _id = to_int(id_str)
    teacher = db_session.session.query(Teacher).get(_id)
    if not teacher: return False
    
    try:
        db_session.session.delete(teacher)
        db_session.session.commit()
        return True
    except:
        db_session.session.rollback()
        return False

def authenticate_teacher(db_session, employee_id, password):
    teacher = db_session.session.query(Teacher).filter(Teacher.employee_id == employee_id).first()
    if teacher and teacher.password == password:
        # Manually attach access control structure for use in the app
        teacher.access_control = {
            "campus_id": teacher.campus_id,
            "allowed_classes": deserialize_id_list(teacher.allowed_classes_str),
            "allowed_sections": deserialize_id_list(teacher.allowed_sections_str),
        }
        return teacher
    return None

# ---------------- STUDENT ATTENDANCE ----------------

def mark_attendance_bulk(db_session, data_list):
    for record in data_list:
        student_id = to_int(record['student_id'])
        date_obj = parse_date(record['date'])
        
        if not student_id or not date_obj:
            continue

        attendance = db_session.session.query(StudentAttendance).filter_by(
            student_id=student_id, date=date_obj
        ).first()

        if attendance:
            attendance.status = record['status']
            attendance.updated_at = datetime.utcnow()
            attendance.class_id = to_int(record['class_id'])
            attendance.section_id = to_int(record['section_id'])
            attendance.campus_id = to_int(record['campus_id'])
        else:
            new_attendance = StudentAttendance(
                student_id=student_id,
                date=date_obj,
                status=record['status'],
                class_id=to_int(record['class_id']),
                section_id=to_int(record['section_id']),
                campus_id=to_int(record['campus_id'])
            )
            db_session.session.add(new_attendance)

    try:
        db_session.session.commit()
        return True
    except Exception as e:
        db_session.session.rollback()
        print(f"Bulk attendance failed: {e}")
        return False

def get_student_monthly_attendance(db_session, student_id_str, year, month):
    student_id = to_int(student_id_str)
    start_date = date(year, month, 1)
    
    if month == 12:
        end_date = date(year + 1, 1, 1)
    else:
        end_date = date(year, month + 1, 1)

    records = db_session.session.query(StudentAttendance).filter(
        StudentAttendance.student_id == student_id,
        StudentAttendance.date >= start_date,
        StudentAttendance.date < end_date
    ).all()
    
    # Format the result to match the original MongoDB structure for the template
    return [{"date": r.date.isoformat(), "status": r.status} for r in records]

def get_student_attendance_stats(db_session, student_id_str):
    student_id = to_int(student_id_str)
    
    results = db_session.session.query(
        StudentAttendance.status,
        func.count(StudentAttendance.id).label('count')
    ).filter(
        StudentAttendance.student_id == student_id
    ).group_by(StudentAttendance.status).all()
    
    stats = {r.status: r.count for r in results}
    
    for status in ['Present', 'Absent', 'Late']:
        if status not in stats:
            stats[status] = 0
            
    return stats

# ---------------- TEACHER ATTENDANCE ----------------

def mark_teacher_attendance(db_session, data_list):
    for record in data_list:
        teacher_id = to_int(record['teacher_id'])
        date_obj = parse_date(record['date'])
        session_type = record['session']
        
        if not teacher_id or not date_obj:
            continue

        attendance = db_session.session.query(TeacherAttendance).filter_by(
            teacher_id=teacher_id, date=date_obj, session=session_type
        ).first()

        if attendance:
            attendance.status = record['status']
            attendance.updated_at = datetime.utcnow()
            attendance.campus_id = to_int(record['campus_id'])
        else:
            new_attendance = TeacherAttendance(
                teacher_id=teacher_id,
                date=date_obj,
                session=session_type,
                status=record['status'],
                campus_id=to_int(record['campus_id'])
            )
            db_session.session.add(new_attendance)

    try:
        db_session.session.commit()
        return True
    except Exception as e:
        db_session.session.rollback()
        print(f"Bulk teacher attendance failed: {e}")
        return False

def get_teacher_monthly_attendance(db_session, teacher_id_str, year, month):
    teacher_id = to_int(teacher_id_str)
    start_date = date(year, month, 1)
    
    if month == 12:
        end_date = date(year + 1, 1, 1)
    else:
        end_date = date(year, month + 1, 1)

    records = db_session.session.query(TeacherAttendance).filter(
        TeacherAttendance.teacher_id == teacher_id,
        TeacherAttendance.date >= start_date,
        TeacherAttendance.date < end_date
    ).all()
    
    # Format the result to match the original MongoDB structure for the template
    return [{"date": r.date.isoformat(), "session": r.session, "status": r.status} for r in records]

def get_teacher_attendance_stats(db_session, teacher_id_str):
    teacher_id = to_int(teacher_id_str)
    
    results = db_session.session.query(
        TeacherAttendance.status,
        func.count(TeacherAttendance.id).label('count')
    ).filter(
        TeacherAttendance.teacher_id == teacher_id
    ).group_by(TeacherAttendance.status).all()
    
    stats = {r.status: r.count for r in results}
    
    for status in ['Present', 'Absent', 'Late']:
        if status not in stats:
            stats[status] = 0
            
    return stats

# ---------------- CLUB TASKS ----------------

def create_club_task(db_session, data):
    assigned_by_id_value = to_int(data.get("assigned_by_id")) if data.get("assigned_by_id") != 'admin' else data.get("assigned_by_id")
    
    doc = ClubTask(
        title=clean_str(data.get("title")),
        description=clean_str(data.get("description")),
        due_date=parse_date(data.get("due_date")),
        assigned_by_id=str(assigned_by_id_value),
        assigned_by_name=clean_str(data.get("assigned_by_name")),
        target_type=clean_str(data.get("target_type")),
        target_campus_id=to_int(data.get("target_campus_id")),
        target_class_id=to_int(data.get("target_class_id")),
        target_section_id=to_int(data.get("target_section_id")),
    )
    
    db_session.session.add(doc)
    db_session.session.commit()
    return doc.id

def list_club_tasks(db_session, filter=None, teacher_access=None):
    query = db_session.session.query(ClubTask)
    
    if filter:
        if filter.get("target_campus_id"): query = query.filter(ClubTask.target_campus_id == filter["target_campus_id"])
        if filter.get("target_class_id"): query = query.filter(ClubTask.target_class_id == filter["target_class_id"])
        if filter.get("target_section_id"): query = query.filter(ClubTask.target_section_id == filter["target_section_id"])
        
        # Handle date range filter
        if filter.get("created_at"):
            date_query = filter["created_at"]
            if date_query.get("$gte"):
                query = query.filter(ClubTask.created_at >= date_query["$gte"])
            if date_query.get("$lte"):
                query = query.filter(ClubTask.created_at <= date_query["$lte"])

    if teacher_access and teacher_access.get("role") == "teacher":
        teacher_campus_id = teacher_access.get("campus_id")
        allowed_classes = teacher_access.get("allowed_classes", [])
        allowed_sections = teacher_access.get("allowed_sections", [])

        # Build OR clauses for teacher access scope
        or_clauses = [
            ClubTask.target_type == "all"
        ]
        
        if teacher_campus_id:
            or_clauses.append(and_(ClubTask.target_type == "campus", ClubTask.target_campus_id == teacher_campus_id))
            
            if allowed_classes:
                or_clauses.append(and_(
                    ClubTask.target_type == "class",
                    ClubTask.target_campus_id == teacher_campus_id,
                    ClubTask.target_class_id.in_(allowed_classes)
                ))
                
                if allowed_sections:
                    or_clauses.append(and_(
                        ClubTask.target_type == "section",
                        ClubTask.target_campus_id == teacher_campus_id,
                        ClubTask.target_class_id.in_(allowed_classes),
                        ClubTask.target_section_id.in_(allowed_sections)
                    ))
        
        # Combine existing filters with the new access control OR clauses
        query = query.filter(or_(*or_clauses))

    return query.order_by(ClubTask.created_at.desc()).all()


def get_club_task(db_session, id_str):
    _id = to_int(id_str)
    task = db_session.session.query(ClubTask).get(_id)
    
    if task:
        # Convert IDs back to string type to match original app expectations
        # NOTE: We are assigning string versions of the ID attributes here. 
        task.id = str(task.id)
        if task.target_campus_id: task.target_campus_id = str(task.target_campus_id)
        if task.target_class_id: task.target_class_id = str(task.target_class_id)
        if task.target_section_id: task.target_section_id = str(task.target_section_id)

    return task

def delete_club_task(db_session, id_str):
    _id = to_int(id_str)
    task = db_session.session.query(ClubTask).get(_id)
    if not task: return False
    
    try:
        # SQLAlchemy cascade='all, delete-orphan' handles deletion of ClubTaskStatus
        db_session.session.delete(task)
        db_session.session.commit()
        return True
    except:
        db_session.session.rollback()
        return False

# NEW FUNCTION: Get Summary Status for Club Tasks
def get_club_task_summary_stats(db_session, task_id_list):
    task_ids = [to_int(t_id) for t_id in task_id_list if to_int(t_id) is not None]
    if not task_ids:
        return {}

    # SQL Equivalent of MongoDB Aggregation
    results = db_session.session.query(
        ClubTaskStatus.task_id,
        ClubTaskStatus.status,
        func.count(ClubTaskStatus.id).label('count')
    ).filter(
        ClubTaskStatus.task_id.in_(task_ids)
    ).group_by(
        ClubTaskStatus.task_id, ClubTaskStatus.status
    ).all()

    summary_map = {}
    for task_id in task_ids:
        summary_map[str(task_id)] = {'Pending': 0, 'In Progress': 0, 'Completed': 0, 'Total': 0, 'Completion_Percent': 0}

    for task_id, status, count in results:
        task_id_str = str(task_id)
        summary_map[task_id_str][status] = count

    for stats in summary_map.values():
        stats["Total"] = sum(stats[status] for status in ['Pending', 'In Progress', 'Completed']) # Sum only the status counts
        total_finished = stats['Completed']
        total_tracked = stats['Total']
        stats['Completion_Percent'] = round((total_finished / total_tracked) * 100, 1) if total_tracked > 0 else 0
        
    return summary_map

# ---------------- CLUB TASK STATUS ----------------

def update_club_task_status_bulk(db_session, task_id_str, student_data_list):
    task_id = to_int(task_id_str)
    if not task_id: return None
    
    for record in student_data_list:
        student_id = to_int(record["student_id"])
        status = clean_str(record["status"])
        
        if not student_id or not status:
            continue
            
        teacher_id_value = to_int(record.get("teacher_id")) if record.get("teacher_id") != 'admin' else record.get("teacher_id")
        # Ensure date_completed is converted to a Python date object here
        date_completed_value = parse_date(record.get("date_completed"))

        task_status = db_session.session.query(ClubTaskStatus).filter_by(
            task_id=task_id, student_id=student_id
        ).first()

        if task_status:
            task_status.status = status
            task_status.updated_at = datetime.utcnow()
            task_status.teacher_id = str(teacher_id_value)
            task_status.date_completed = date_completed_value
        else:
            new_status = ClubTaskStatus(
                task_id=task_id,
                student_id=student_id,
                status=status,
                teacher_id=str(teacher_id_value),
                campus_id=to_int(record.get("campus_id")),
                class_id=to_int(record.get("class_id")),
                section_id=to_int(record.get("section_id")),
                date_completed=date_completed_value
            )
            db_session.session.add(new_status)

    try:
        db_session.session.commit()
        return True
    except Exception as e:
        db_session.session.rollback()
        print(f"Bulk task status update failed: {e}")
        return False


def get_club_task_status_map(db_session, task_id_str, student_ids_list):
    task_id = to_int(task_id_str)
    student_ids = [to_int(s_id) for s_id in student_ids_list if to_int(s_id) is not None]
    
    if not task_id or not student_ids:
        return {}

    records = db_session.session.query(ClubTaskStatus).filter(
        ClubTaskStatus.task_id == task_id,
        ClubTaskStatus.student_id.in_(student_ids)
    ).all()
    
    return {str(r.student_id): r.status for r in records}