CREATE TABLE IF NOT EXISTS health_certificates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    emp_id TEXT NOT NULL,
    emp_name TEXT NOT NULL,
    national_id TEXT NOT NULL,
    department TEXT NOT NULL CHECK(department IN (
        'مطبخ', 'نظافة المطبخ', 'مقدمو الطعام', 'المغسلة', 'المستودع'
    )),
    cert_number TEXT NOT NULL,
    expiry_date TEXT NOT NULL,
    note TEXT CHECK(note IN (
        '', 'تحت الاجراء', 'فحص طبي', 'تدريب', 'اختبار', 'تحت السداد'
    )) DEFAULT ''
);
