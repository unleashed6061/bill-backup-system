
import os
import sqlite3
import shutil
import subprocess
import zipfile
from datetime import datetime
from functools import wraps

from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash, send_from_directory
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from apscheduler.schedulers.background import BackgroundScheduler

import config

app = Flask(__name__)
app.config["SECRET_KEY"] = config.SECRET_KEY
app.config["MAX_CONTENT_LENGTH"] = config.MAX_CONTENT_LENGTH

# Folders
os.makedirs(config.MAIN_STORAGE, exist_ok=True)
os.makedirs(config.REPLICA_STORAGE, exist_ok=True)
os.makedirs("backups", exist_ok=True)
os.makedirs("logs", exist_ok=True)

DB_PATH = "db.sqlite3"
LOG_FILE = os.path.join("logs", "backup.log")


# ---------------- Logging ----------------
def log_line(msg: str):
    ts = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    line = f"[{ts}] {msg}\n"
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        # If logging fails, don't crash the app
        pass


# ---------------- DB ----------------
def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """)
        con.execute("""
        CREATE TABLE IF NOT EXISTS bills (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            uploaded_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """)

        # Create default admin user if none exists
        cur = con.execute("SELECT COUNT(*) AS c FROM users")
        if cur.fetchone()["c"] == 0:
            con.execute(
                "INSERT INTO users(username, password_hash, created_at) VALUES (?,?,?)",
                ("admin", generate_password_hash("admin123"), datetime.utcnow().isoformat())
            )


init_db()


# ---------------- Auth ----------------
def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "user" not in session:
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper


# ---------------- Helpers ----------------
def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in config.ALLOWED_EXTENSIONS


def replicate_file(src_path: str, filename: str):
    # copy to replica folder
    try:
        shutil.copy2(src_path, os.path.join(config.REPLICA_STORAGE, filename))
    except Exception as e:
        app.logger.error(f"Replica copy failed: {e}")

    # copy to USB if mounted
    try:
        if getattr(config, "USB_STORAGE", None) and os.path.isdir(config.USB_STORAGE):
            shutil.copy2(src_path, os.path.join(config.USB_STORAGE, filename))
        else:
            app.logger.warning("USB not mounted/found; skipping USB copy.")
    except Exception as e:
        app.logger.error(f"USB copy failed: {e}")


# ---------------- Backup functions ----------------
def backup_to_gdrive():
    """
    Backup MAIN_STORAGE to Google Drive using rclone.
    Uses FULL PATH to rclone exe on Windows: config.RCLONE_EXE
    """
    mode = config.BACKUP_MODE.lower().strip()
    if mode not in ("copy", "sync"):
        mode = "copy"

    remote_target = f"{config.RCLONE_REMOTE}:{config.GDRIVE_FOLDER}"
    src = os.path.abspath(config.MAIN_STORAGE)

    # Use full path to avoid PATH issues on Windows
    cmd = [config.RCLONE_EXE, mode, src, remote_target]

    try:
        log_line(f"Backup START ({mode}) {src} -> {remote_target}")
        subprocess.check_call(cmd)
        log_line("Backup SUCCESS")
        app.logger.info("Google Drive backup OK.")
        return True, "Backup to Google Drive completed."
    except subprocess.CalledProcessError as e:
        log_line(f"Backup FAILED (exit {e.returncode})")
        app.logger.error(f"Google Drive backup failed: {e}")
        return False, f"Backup failed (exit {e.returncode}). Check logs."
    except Exception as e:
        log_line(f"Backup FAILED: {e}")
        app.logger.error(f"Google Drive backup failed: {e}")
        return False, "Backup failed. Check logs."


def make_backup_zip():
    """
    Creates a zip of MAIN_STORAGE for download.
    Returns zip name and path.
    """
    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    zip_name = f"bills_backup_{ts}.zip"
    zip_path = os.path.join("backups", zip_name)

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk(config.MAIN_STORAGE):
            for f in files:
                abs_path = os.path.join(root, f)
                rel_path = os.path.relpath(abs_path, config.MAIN_STORAGE)
                z.write(abs_path, arcname=rel_path)

    return zip_name, zip_path


# ---------------- Scheduler for auto backup ----------------
scheduler = BackgroundScheduler(daemon=True)


def start_scheduler_once():
    if scheduler.running:
        return
    scheduler.add_job(
        backup_to_gdrive,
        "interval",
        seconds=config.AUTO_BACKUP_SECONDS,
        id="gdrive_backup",
        replace_existing=True,
    )
    scheduler.start()
    log_line(f"Scheduler STARTED: auto-backup every {config.AUTO_BACKUP_SECONDS} seconds")
    app.logger.info(f"Auto-backup scheduler started: every {config.AUTO_BACKUP_SECONDS} seconds")


# Start scheduler only in the actual running process (prevents double-run in debug reloader)
if os.environ.get("WERKZEUG_RUN_MAIN") == "true" or not app.debug:
    start_scheduler_once()


# ---------------- Routes ----------------
@app.route("/")
def home():
    return redirect(url_for("dashboard") if "user" in session else url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        with db() as con:
            cur = con.execute("SELECT * FROM users WHERE username=?", (username,))
            user = cur.fetchone()

        if user and check_password_hash(user["password_hash"], password):
            session["user"] = username
            return redirect(url_for("dashboard"))

        flash("Invalid username or password", "error")
        return redirect(url_for("login"))

    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard", methods=["GET", "POST"])
@login_required
def dashboard():
    if request.method == "POST":
        # Upload file
        if "billfile" not in request.files:
            flash("No file selected", "error")
            return redirect(url_for("dashboard"))

        f = request.files["billfile"]
        if not f.filename:
            flash("No file selected", "error")
            return redirect(url_for("dashboard"))

        if not allowed_file(f.filename):
            flash("File type not allowed (pdf/jpg/png/doc/docx/xlsx)", "error")
            return redirect(url_for("dashboard"))

        filename = secure_filename(f.filename)
        ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        filename_final = f"{ts}_{filename}"

        save_path = os.path.join(config.MAIN_STORAGE, filename_final)
        f.save(save_path)

        replicate_file(save_path, filename_final)

        with db() as con:
            con.execute(
                "INSERT INTO bills(filename, stored_path, uploaded_by, created_at) VALUES (?,?,?,?)",
                (filename_final, save_path, session["user"], datetime.utcnow().isoformat())
            )

        flash("Uploaded and replicated (main + replica + USB if mounted).", "success")
        return redirect(url_for("dashboard"))

    with db() as con:
        bills = con.execute("SELECT * FROM bills ORDER BY id DESC LIMIT 50").fetchall()

    return render_template("dashboard.html", user=session["user"], bills=bills)


@app.route("/download/<path:filename>")
@login_required
def download(filename):
    return send_from_directory(config.MAIN_STORAGE, filename, as_attachment=True)


@app.route("/backup-now")
@login_required
def backup_now():
    ok, msg = backup_to_gdrive()
    flash(msg, "success" if ok else "error")
    return redirect(url_for("dashboard"))


@app.route("/download-backup-zip")
@login_required
def download_backup_zip():
    zip_name, _zip_path = make_backup_zip()
    return send_from_directory("backups", zip_name, as_attachment=True)


@app.route("/backup-logs")
@login_required
def backup_logs():
    if not os.path.exists(LOG_FILE):
        return "<pre>No backup logs yet.</pre>"
    with open(LOG_FILE, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()[-300:]
    return "<pre>" + "".join(lines) + "</pre>"


@app.route("/download-backup-log")
@login_required
def download_backup_log():
    if not os.path.exists(LOG_FILE):
        flash("No backup log file found yet.", "error")
        return redirect(url_for("dashboard"))
    return send_from_directory("logs", os.path.basename(LOG_FILE), as_attachment=True)


if __name__ == "__main__":
    # Debug is OK for class project; scheduler is protected from double-start.
    app.run(host="0.0.0.0", port=5000, debug=True, use_reloader=True)

