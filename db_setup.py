# db_setup.py: Complete SQLAlchemy Model Definitions and Setup (Final Robust Version)

from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, date
import os
from sqlalchemy.engine import Engine
from sqlalchemy import event, UniqueConstraint
from sqlalchemy import func
import sqlite3 # Import the sqlite3 module
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy.orm import relationship # Import relationship

# Initialize SQLAlchemy
db = SQLAlchemy()

# Custom helper function to ensure string cleaning is consistent
def clean_str(v):
    if v is None:
        return ""
    if not isinstance(v, str):
        v = str(v)
    return v.strip()

# --- SQLite Configuration Fix ---

# Enable foreign key constraint for SQLite upon connection
# This ensures cascade deletes and foreign key checks work correctly for SQLite.
@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    # Check if the connection object is an instance of the sqlite3 library connection.
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

# --- Models ---

class Campus(db.Model):
    __tablename__ = 'campuses'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    address = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Relationships (lazy='dynamic' for query-level access)
    classes = db.relationship('Class', backref='campus', lazy='dynamic')
    sections = db.relationship('Section', backref='campus', lazy='dynamic')
    students = db.relationship('Student', backref='campus', lazy='dynamic')
    teachers = db.relationship('Teacher', backref='campus', lazy='dynamic')

class Class(db.Model):
    __tablename__ = 'classes'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    campus_id = db.Column(db.Integer, db.ForeignKey('campuses.id', ondelete='SET NULL'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Relationships
    sections = db.relationship('Section', backref='class', lazy='dynamic')
    # Student relationship is explicitly defined in the Student model as `class_obj`
    
    __table_args__ = (
        UniqueConstraint('name', 'campus_id', name='_class_campus_uc'),
    )


class Section(db.Model):
    __tablename__ = 'sections'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    campus_id = db.Column(db.Integer, db.ForeignKey('campuses.id', ondelete='SET NULL'), nullable=True)
    class_id = db.Column(db.Integer, db.ForeignKey('classes.id', ondelete='CASCADE'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Relationships
    students = db.relationship('Student', backref='section', lazy='dynamic')
    
    __table_args__ = (
        UniqueConstraint('name', 'class_id', 'campus_id', name='_section_class_campus_uc'),
    )


class Teacher(db.Model):
    __tablename__ = 'teachers'
    id = db.Column(db.Integer, primary_key=True)
    first_name = db.Column(db.String(100), nullable=False)
    last_name = db.Column(db.String(100))
    employee_id = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)
    campus_id = db.Column(db.Integer, db.ForeignKey('campuses.id', ondelete='SET NULL'), nullable=True)
    subject = db.Column(db.String(100))
    qualification = db.Column(db.String(100))
    experience = db.Column(db.String(100))
    notes = db.Column(db.Text)
    photo_url = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Contact Info
    phone = db.Column(db.String(20))
    email = db.Column(db.String(100))

    # Access Control (Stored as comma-separated strings to hold multiple IDs)
    allowed_classes_str = db.Column(db.String(500), default="")
    allowed_sections_str = db.Column(db.String(500), default="")
    
    # Relationships
    attendance = db.relationship('TeacherAttendance', backref='teacher', lazy='dynamic', cascade='all, delete-orphan')


class Student(db.Model):
    __tablename__ = 'students'
    id = db.Column(db.Integer, primary_key=True)
    first_name = db.Column(db.String(100), nullable=False)
    last_name = db.Column(db.String(100))
    admission_no = db.Column(db.String(50), unique=True, nullable=False)
    dob = db.Column(db.Date)
    notes = db.Column(db.Text)
    photo_url = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Foreign Keys
    campus_id = db.Column(db.Integer, db.ForeignKey('campuses.id', ondelete='SET NULL'), nullable=True)
    class_id = db.Column(db.Integer, db.ForeignKey('classes.id', ondelete='SET NULL'), nullable=True)
    section_id = db.Column(db.Integer, db.ForeignKey('sections.id', ondelete='SET NULL'), nullable=True)
    
    # Contact Info
    phone = db.Column(db.String(20))
    email = db.Column(db.String(100))

    # Relationships (cascade deletion for dependent records)
    attendance = db.relationship('StudentAttendance', backref='student', lazy='dynamic', cascade='all, delete-orphan')
    task_statuses = db.relationship('ClubTaskStatus', backref='student', lazy='dynamic', cascade='all, delete-orphan')

    # Explicit relationship for class, named 'class_obj' to avoid conflict with Python's 'class' keyword
    class_obj = relationship('Class', foreign_keys=[class_id], primaryjoin="Student.class_id == Class.id")


class StudentAttendance(db.Model):
    __tablename__ = 'student_attendance'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('students.id', ondelete='CASCADE'), nullable=False)
    campus_id = db.Column(db.Integer, db.ForeignKey('campuses.id', ondelete='SET NULL'), nullable=True)
    class_id = db.Column(db.Integer, db.ForeignKey('classes.id', ondelete='SET NULL'), nullable=True)
    section_id = db.Column(db.Integer, db.ForeignKey('sections.id', ondelete='SET NULL'), nullable=True)
    date = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(20), nullable=False) # Present, Absent, Late
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    __table_args__ = (
        UniqueConstraint('student_id', 'date', name='_student_date_uc'),
    )


class TeacherAttendance(db.Model):
    __tablename__ = 'teacher_attendance'
    id = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey('teachers.id', ondelete='CASCADE'), nullable=False)
    campus_id = db.Column(db.Integer, db.ForeignKey('campuses.id', ondelete='SET NULL'), nullable=True)
    date = db.Column(db.Date, nullable=False)
    session = db.Column(db.String(20), nullable=False) # morning, afternoon
    status = db.Column(db.String(20), nullable=False) # Present, Absent, Late
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    __table_args__ = (
        UniqueConstraint('teacher_id', 'date', 'session', name='_teacher_date_session_uc'),
    )


class ClubTask(db.Model):
    __tablename__ = 'club_tasks'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text)
    due_date = db.Column(db.Date)
    assigned_by_id = db.Column(db.String(50)) # Teacher ID (int) or 'admin' (str)
    assigned_by_name = db.Column(db.String(100))
    target_type = db.Column(db.String(20), default='all') # 'all', 'campus', 'class', 'section'
    
    # Target Foreign Keys (Nullable)
    target_campus_id = db.Column(db.Integer, db.ForeignKey('campuses.id', ondelete='SET NULL'), nullable=True)
    target_class_id = db.Column(db.Integer, db.ForeignKey('classes.id', ondelete='SET NULL'), nullable=True)
    target_section_id = db.Column(db.Integer, db.ForeignKey('sections.id', ondelete='SET NULL'), nullable=True)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Relationships
    statuses = db.relationship('ClubTaskStatus', backref='task', lazy='dynamic', cascade='all, delete-orphan')


class ClubTaskStatus(db.Model):
    __tablename__ = 'club_task_status'
    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey('club_tasks.id', ondelete='CASCADE'), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey('students.id', ondelete='CASCADE'), nullable=False)
    status = db.Column(db.String(20), default='Pending') # Pending, In Progress, Completed
    
    # Metadata for filtering/history
    teacher_id = db.Column(db.String(50)) # Teacher ID (int) or 'admin' (str)
    campus_id = db.Column(db.Integer, db.ForeignKey('campuses.id', ondelete='SET NULL'), nullable=True)
    class_id = db.Column(db.Integer, db.ForeignKey('classes.id', ondelete='SET NULL'), nullable=True)
    section_id = db.Column(db.Integer, db.ForeignKey('sections.id', ondelete='SET NULL'), nullable=True)
    
    date_completed = db.Column(db.Date)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint('task_id', 'student_id', name='_task_student_uc'),
    )


# --- Initialization Function ---
def init_db(app):
    """Initializes the Flask-SQLAlchemy database instance."""
    db.init_app(app)
    with app.app_context():
        # Create tables if they don't exist
        db.create_all()
        print("Database initialized and tables created.")