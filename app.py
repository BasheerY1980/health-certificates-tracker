import sqlite3
from datetime import date, datetime
from flask import Flask, jsonify, request, send_from_directory

DB_PATH = "health_certificates.db"
SOON_DAYS = 30

app = Flask(__name__, static_folder=".")

def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn

def compute_status(expiry_str):
    today = date.today()
    exp = datetime.strptime(expiry_str, "%Y-%m-%d").date()
    days = (exp - today).days
    if days <= 0:
        return days, "منتهي", True
    elif days <= SOON_DAYS:
        return days, "قريب الانتهاء", True
    return days, "ساري", False

@app.route("/")
def index():
    return send_from_directory(".", "health_certificates_tracker.html")

@app.route("/api/records", methods=["GET"])
def list_records():
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM health_certificates ORDER BY id DESC").fetchall()
    result = []
    for r in rows:
        days, alert, note_req = compute_status(r["expiry_date"])
        result.append({
            "id": r["id"],
            "empId": r["emp_id"],
            "empName": r["emp_name"],
            "nationalId": r["national_id"],
            "department": r["department"],
            "certNumber": r["cert_number"],
            "expiryDate": r["expiry_date"],
            "remainingDays": days,
            "alert": alert,
            "note": r["note"] if note_req else ""
        })
    return jsonify(result)

@app.route("/api/records", methods=["POST"])
def create_record():
    d = request.json
    _, _, note_req = compute_status(d["expiryDate"])
    note_val = (d.get("note") or "تحت الاجراء") if note_req else ""
    with get_conn() as conn:
        cur = conn.execute("""
            INSERT INTO health_certificates
            (emp_id, emp_name, national_id, department, cert_number, expiry_date, note)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (d["empId"], d["empName"], d["nationalId"], d["department"], d["certNumber"], d["expiryDate"], note_val))
        conn.commit()
    return jsonify({"id": cur.lastrowid}), 201

@app.route("/api/records/<int:rec_id>", methods=["PUT"])
def update_record(rec_id):
    d = request.json
    _, _, note_req = compute_status(d["expiryDate"])
    note_val = (d.get("note") or "تحت الاجراء") if note_req else ""
    with get_conn() as conn:
        conn.execute("""
            UPDATE health_certificates
            SET emp_id=?, emp_name=?, national_id=?, department=?, cert_number=?, expiry_date=?, note=?
            WHERE id=?
        """, (d["empId"], d["empName"], d["nationalId"], d["department"], d["certNumber"], d["expiryDate"], note_val, rec_id))
        conn.commit()
    return jsonify({"ok": True})

@app.route("/api/records/<int:rec_id>", methods=["DELETE"])
def delete_record(rec_id):
    with get_conn() as conn:
        conn.execute("DELETE FROM health_certificates WHERE id=?", (rec_id,))
        conn.commit()
    return jsonify({"ok": True})

if __name__ == "__main__":
    with get_conn() as conn:
        with open("init_db.sql", encoding="utf-8") as f:
            conn.executescript(f.read())
    app.run(host="0.0.0.0", port=5000)
