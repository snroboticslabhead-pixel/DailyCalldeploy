import os
from dotenv import load_dotenv
from datetime import timedelta

load_dotenv()

# --- Application Configuration ---
SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-12345")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "password")

# --- SQLite Database Configuration (as requested) ---
# Use an environment variable, or fall back to a local SQLite file.
SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or 'sqlite:///dailycall.db'
SQLALCHEMY_TRACK_MODIFICATIONS = False

# --- Session Configuration ---
SESSION_PERMANENT = False
PERMANENT_SESSION_LIFETIME = timedelta(hours=2)

# Configure upload folder
UPLOAD_FOLDER = 'uploads'