import os
import sqlite3
from datetime import date, datetime
from flask import Flask, jsonify, request, send_from_directory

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

SOON_THRESHOLD_DAYS = 30


def is_postgres():
    return bool(DATABASE_URL)


def get_db_connection():
    if is_postgres():
        if psycopg2 is None:
            raise RuntimeError("psycopg2 is required when DATABASE_URL is set.")
        conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
        return conn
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


def calc_status(expiry_date_str):
    try:
        exp_date = datetime.strptime(expiry_date_str, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return {"days": "-", "alert": "-", "noteRequired": False}

    today = date.today()
    diff_days = (exp_date - today).days

    if diff_days <= 0:
        return {"days": diff_days, "alert": "منتهي", "noteRequired": True}
    elif diff_days <= SOON_THRESHOLD_DAYS:
        return {"days": diff_days, "alert": "قريب الانتهاء", "noteRequired": True}
    else:
        return {"days": diff_days, "alert": "ساري", "noteRequired": False}


def row_to_dict(row):
    d = dict(row)
    status = calc_status(d.get("expiry_date", ""))
    note_val = d.get("note") or ""
    if status["noteRequired"] and not note_val:
        note_val = "تحت الاجراء"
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
        "note": note_val,
    }


@app.route("/")
def index():
    return send_from_directory(".", "health_certificates_tracker.html")


@app.route("/api/records", methods=["GET"])
def list_records():
    init_db()
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM health_certificates ORDER BY id DESC")
        rows = cur.fetchall()
        return jsonify([row_to_dict(r) for r in rows])
    finally:
        conn.close()


@app.route("/api/records", methods=["POST"])
def create_record():
    init_db()
    data = request.get_json(force=True) or {}

    emp_id = str(data.get("empId", "")).strip()
    emp_name = str(data.get("empName", "")).strip()
    national_id = str(data.get("nationalId", "")).strip()
    department = str(data.get("department", "")).strip()
    cert_number = str(data.get("certNumber", "")).strip()
    expiry_date = str(data.get("expiryDate", "")).strip()

    if not all([emp_id, emp_name, national_id, department, cert_number, expiry_date]):
        return jsonify({"error": "جميع الحقول المطلوبة يجب تعبئتها"}), 400

    status = calc_status(expiry_date)
    note = str(data.get("note", "")).strip() if status["noteRequired"] else ""
    if status["noteRequired"] and not note:
        note = "تحت الاجراء"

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
            return jsonify(row_to_dict(created)), 201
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
            return jsonify(row_to_dict(created)), 201
    finally:
        conn.close()


@app.route("/api/records/<int:record_id>", methods=["PUT"])
def update_record(record_id):
    init_db()
    data = request.get_json(force=True) or {}

    emp_id = str(data.get("empId", "")).strip()
    emp_name = str(data.get("empName", "")).strip()
    national_id = str(data.get("nationalId", "")).strip()
    department = str(data.get("department", "")).strip()
    cert_number = str(data.get("certNumber", "")).strip()
    expiry_date = str(data.get("expiryDate", "")).strip()

    if not all([emp_id, emp_name, national_id, department, cert_number, expiry_date]):
        return jsonify({"error": "جميع الحقول المطلوبة يجب تعبئتها"}), 400

    status = calc_status(expiry_date)
    note = str(data.get("note", "")).strip() if status["noteRequired"] else ""
    if status["noteRequired"] and not note:
        note = "تحت الاجراء"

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
                return jsonify({"error": "السجل غير موجود"}), 404
            return jsonify(row_to_dict(updated))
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
                return jsonify({"error": "السجل غير موجود"}), 404
            return jsonify(row_to_dict(updated))
    finally:
        conn.close()


@app.route("/api/records/<int:record_id>", methods=["DELETE"])
def delete_record(record_id):
    init_db()
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        if is_postgres():
            cur.execute("DELETE FROM health_certificates WHERE id = %s RETURNING id", (record_id,))
            deleted = cur.fetchone()
            conn.commit()
            if not deleted:
                return jsonify({"error": "السجل غير موجود"}), 404
        else:
            cur.execute("DELETE FROM health_certificates WHERE id = ?", (record_id,))
            conn.commit()
            if cur.rowcount == 0:
                return jsonify({"error": "السجل غير موجود"}), 404
        return jsonify({"deleted": True, "id": record_id})
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
