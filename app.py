import os
import sqlite3
from datetime import date, datetime
from functools import wraps
from flask import Flask, jsonify, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    psycopg2 = None
    RealDictCursor = None

app = Flask(__name__, static_folder=".", static_url_path="")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "health_certificates.db")
SCHEMA_PATH = os.path.join(BASE_DIR, "init_db.sql")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

APP_USERNAME = os.environ.get("APP_USERNAME", "admin").strip()
_raw_password = os.environ.get("APP_PASSWORD", "admin123")
_password_hash = os.environ.get("APP_PASSWORD_HASH", "").strip() or generate_password_hash(_raw_password)

SOON_THRESHOLD_DAYS = 30

STATUS_LABELS = {
    "ar": {
        "expired": "منتهي",
        "soon": "قريب الانتهاء",
        "valid": "ساري",
        "default_note": "تحت الاجراء",
        "missing_fields": "جميع الحقول المطلوبة يجب تعبئتها",
        "not_found": "السجل غير موجود",
        "unauthorized": "يرجى تسجيل الدخول أولاً",
    },
    "en": {
        "expired": "Expired",
        "soon": "Expiring Soon",
        "valid": "Valid",
        "default_note": "In Progress",
        "missing_fields": "All required fields must be filled",
        "not_found": "Record not found",
        "unauthorized": "Please sign in first",
    },
}


def get_lang():
    lang = session.get("lang", "ar")
    return lang if lang in ("ar", "en") else "ar"


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("authenticated"):
            msg = STATUS_LABELS[get_lang()]["unauthorized"]
            return jsonify({"error": msg, "authenticated": False}), 401
        return fn(*args, **kwargs)
    return wrapper


def is_postgres():
    return bool(DATABASE_URL)


def get_db_connection():
    if is_postgres():
        if psycopg2 is None:
            raise RuntimeError("psycopg2 is required when DATABASE_URL is set.")
        return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        if is_postgres():
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS health_certificates (
                    id SERIAL PRIMARY KEY,
                    emp_id TEXT NOT NULL,
                    emp_name TEXT NOT NULL,
                    national_id TEXT NOT NULL,
                    department TEXT NOT NULL,
                    cert_number TEXT NOT NULL,
                    expiry_date TEXT NOT NULL,
                    note TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.commit()
        else:
            if os.path.exists(SCHEMA_PATH):
                with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
                    cur.executescript(f.read())
            else:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS health_certificates (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        emp_id TEXT NOT NULL,
                        emp_name TEXT NOT NULL,
                        national_id TEXT NOT NULL,
                        department TEXT NOT NULL,
                        cert_number TEXT NOT NULL,
                        expiry_date TEXT NOT NULL,
                        note TEXT DEFAULT '',
                        created_at TEXT DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            conn.commit()
    finally:
        conn.close()


def calc_status(expiry_date_str, lang="ar"):
    labels = STATUS_LABELS.get(lang, STATUS_LABELS["ar"])
    try:
        exp_date = datetime.strptime(expiry_date_str, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return {"days": "-", "alert": "-", "alertCode": "unknown", "noteRequired": False}

    today = date.today()
    diff_days = (exp_date - today).days

    if diff_days <= 0:
        return {"days": diff_days, "alert": labels["expired"], "alertCode": "expired", "noteRequired": True}
    elif diff_days <= SOON_THRESHOLD_DAYS:
        return {"days": diff_days, "alert": labels["soon"], "alertCode": "soon", "noteRequired": True}
    else:
        return {"days": diff_days, "alert": labels["valid"], "alertCode": "valid", "noteRequired": False}


def row_to_dict(row, lang="ar"):
    d = dict(row)
    labels = STATUS_LABELS.get(lang, STATUS_LABELS["ar"])
    status = calc_status(d.get("expiry_date", ""), lang)
    note_val = d.get("note") or ""
    if status["noteRequired"] and not note_val:
        note_val = labels["default_note"]
    elif not status["noteRequired"]:
        note_val = ""

    return {
        "id": d.get("id"),
        "empId": d.get("emp_id", ""),
        "empName": d.get("emp_name", ""),
        "nationalId": d.get("national_id", ""),
        "department": d.get("department", ""),
        "certNumber": d.get("cert_number", ""),
        "expiryDate": d.get("expiry_date", ""),
        "remainingDays": status["days"],
        "alert": status["alert"],
        "alertCode": status["alertCode"],
        "note": note_val,
    }


@app.route("/")
def index():
    return send_from_directory(".", "health_certificates_tracker.html")


@app.route("/api/auth/status", methods=["GET"])
def auth_status():
    lang = get_lang()
    authenticated = bool(session.get("authenticated"))
    return jsonify({
        "authenticated": authenticated,
        "username": session.get("username", "") if authenticated else "",
        "lang": lang,
    })


@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json(force=True) or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    lang = get_lang()

    if username == APP_USERNAME and check_password_hash(_password_hash, password):
        session["authenticated"] = True
        session["username"] = username
        return jsonify({"authenticated": True, "username": username, "lang": lang})

    msg = "اسم المستخدم أو كلمة المرور غير صحيحة" if lang == "ar" else "Invalid username or password"
    return jsonify({"error": msg, "authenticated": False}), 401


@app.route("/api/logout", methods=["POST"])
def logout():
    session.pop("authenticated", None)
    session.pop("username", None)
    return jsonify({"authenticated": False, "lang": get_lang()})


@app.route("/api/lang", methods=["POST"])
def set_lang():
    data = request.get_json(force=True) or {}
    lang = str(data.get("lang", "ar")).strip().lower()
    if lang not in ("ar", "en"):
        lang = "ar"
    session["lang"] = lang
    return jsonify({"lang": lang})


@app.route("/api/records", methods=["GET"])
@login_required
def list_records():
    lang = get_lang()
    init_db()
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM health_certificates ORDER BY id DESC")
        rows = cur.fetchall()
        return jsonify([row_to_dict(r, lang) for r in rows])
    finally:
        conn.close()


@app.route("/api/records", methods=["POST"])
@login_required
def create_record():
    lang = get_lang()
    labels = STATUS_LABELS[lang]
    init_db()
    data = request.get_json(force=True) or {}

    emp_id = str(data.get("empId", "")).strip()
    emp_name = str(data.get("empName", "")).strip()
    national_id = str(data.get("nationalId", "")).strip()
    department = str(data.get("department", "")).strip()
    cert_number = str(data.get("certNumber", "")).strip()
    expiry_date = str(data.get("expiryDate", "")).strip()

    if not all([emp_id, emp_name, national_id, department, cert_number, expiry_date]):
        return jsonify({"error": labels["missing_fields"]}), 400

    status = calc_status(expiry_date, lang)
    note = str(data.get("note", "")).strip() if status["noteRequired"] else ""
    if status["noteRequired"] and not note:
        note = labels["default_note"]

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        if is_postgres():
            cur.execute(
                """
                INSERT INTO health_certificates
                (emp_id, emp_name, national_id, department, cert_number, expiry_date, note)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (emp_id, emp_name, national_id, department, cert_number, expiry_date, note),
            )
            created = cur.fetchone()
            conn.commit()
            return jsonify(row_to_dict(created, lang)), 201
        else:
            cur.execute(
                """
                INSERT INTO health_certificates
                (emp_id, emp_name, national_id, department, cert_number, expiry_date, note)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (emp_id, emp_name, national_id, department, cert_number, expiry_date, note),
            )
            conn.commit()
            new_id = cur.lastrowid
            cur.execute("SELECT * FROM health_certificates WHERE id = ?", (new_id,))
            created = cur.fetchone()
            return jsonify(row_to_dict(created, lang)), 201
    finally:
        conn.close()


@app.route("/api/records/<int:record_id>", methods=["PUT"])
@login_required
def update_record(record_id):
    lang = get_lang()
    labels = STATUS_LABELS[lang]
    init_db()
    data = request.get_json(force=True) or {}

    emp_id = str(data.get("empId", "")).strip()
    emp_name = str(data.get("empName", "")).strip()
    national_id = str(data.get("nationalId", "")).strip()
    department = str(data.get("department", "")).strip()
    cert_number = str(data.get("certNumber", "")).strip()
    expiry_date = str(data.get("expiryDate", "")).strip()

    if not all([emp_id, emp_name, national_id, department, cert_number, expiry_date]):
        return jsonify({"error": labels["missing_fields"]}), 400

    status = calc_status(expiry_date, lang)
    note = str(data.get("note", "")).strip() if status["noteRequired"] else ""
    if status["noteRequired"] and not note:
        note = labels["default_note"]

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        if is_postgres():
            cur.execute(
                """
                UPDATE health_certificates
                SET emp_id = %s, emp_name = %s, national_id = %s,
                    department = %s, cert_number = %s, expiry_date = %s, note = %s
                WHERE id = %s
                RETURNING *
                """,
                (emp_id, emp_name, national_id, department, cert_number, expiry_date, note, record_id),
            )
            updated = cur.fetchone()
            conn.commit()
            if not updated:
                return jsonify({"error": labels["not_found"]}), 404
            return jsonify(row_to_dict(updated, lang))
        else:
            cur.execute(
                """
                UPDATE health_certificates
                SET emp_id = ?, emp_name = ?, national_id = ?,
                    department = ?, cert_number = ?, expiry_date = ?, note = ?
                WHERE id = ?
                """,
                (emp_id, emp_name, national_id, department, cert_number, expiry_date, note, record_id),
            )
            conn.commit()
            cur.execute("SELECT * FROM health_certificates WHERE id = ?", (record_id,))
            updated = cur.fetchone()
            if not updated:
                return jsonify({"error": labels["not_found"]}), 404
            return jsonify(row_to_dict(updated, lang))
    finally:
        conn.close()


@app.route("/api/records/<int:record_id>", methods=["DELETE"])
@login_required
def delete_record(record_id):
    lang = get_lang()
    labels = STATUS_LABELS[lang]
    init_db()
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        if is_postgres():
            cur.execute("DELETE FROM health_certificates WHERE id = %s RETURNING id", (record_id,))
            deleted = cur.fetchone()
            conn.commit()
            if not deleted:
                return jsonify({"error": labels["not_found"]}), 404
        else:
            cur.execute("DELETE FROM health_certificates WHERE id = ?", (record_id,))
            conn.commit()
            if cur.rowcount == 0:
                return jsonify({"error": labels["not_found"]}), 404
        return jsonify({"deleted": True, "id": record_id})
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
