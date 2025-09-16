import mysql.connector
import pandas as pd

import mysql.connector

DB_NAME = "timetable_db"   # change this if you want a different name

def get_db_connection():
    # First connect to MySQL without specifying a database
    conn = mysql.connector.connect(
        host="localhost",
        user="root",         # or 'flaskuser'
        password="Jubail@123"  # replace with your MySQL password
    )
    cursor = conn.cursor()

    # Create database if it doesn’t exist
    cursor.execute(f"CREATE DATABASE IF NOT EXISTS {DB_NAME}")
    cursor.close()
    conn.close()

    # Now connect again, but this time to the specific database
    conn = mysql.connector.connect(
        host="localhost",
        user="root",
        password="Jubail@123",
        database=DB_NAME
    )
    return conn

def save_subject_selection(department, selections):
    """
    selections = ['SUB101', 'SUB102']  # list of subject codes
    """
    table_name = f"subject_config_{department.lower()}"
    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS {table_name} (
            SubjectCode VARCHAR(50) PRIMARY KEY
        )
    """)

    cur.execute(f"TRUNCATE TABLE {table_name}")

    for sub_code in selections:
        cur.execute(f"INSERT INTO {table_name} (SubjectCode) VALUES (%s)", (sub_code,))

    conn.commit()
    cur.close()
    conn.close()


def get_subject_selection(department):
    """Fetch saved subject selections"""
    table_name = f"subject_config_{department.lower()}"
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)

    try:
        cur.execute(f"SELECT SubjectCode FROM {table_name}")
        rows = cur.fetchall()
    except Exception:
        rows = []

    cur.close()
    conn.close()
    return [row["SubjectCode"] for row in rows]



def save_config(key, value, department):
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute(f"""
        CREATE TABLE IF NOT EXISTS timetable_config_{department.lower()} (
            id INT AUTO_INCREMENT PRIMARY KEY,
            config_key VARCHAR(100) UNIQUE,
            config_value VARCHAR(255)
        )
    """)

    cursor.execute(f"""
        INSERT INTO timetable_config_{department.lower()} (config_key, config_value)
        VALUES (%s, %s)
        ON DUPLICATE KEY UPDATE config_value = VALUES(config_value)
    """, (key, str(value)))

    conn.commit()
    cursor.close()
    conn.close()

import pandas as pd
def build_teacher_subject_map(department):
    """
    Parse Teachers table (teachers_raw_<dept>) and create teacher_subject_map_<dept>
    with TeacherID → SubjectCode rows.
    """
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)

    t_table = f"teachers_raw_{department.lower()}"
    map_table = f"teacher_subject_map_{department.lower()}"

    # create mapping table if not exists
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS {map_table} (
            id INT AUTO_INCREMENT PRIMARY KEY,
            TeacherID VARCHAR(100),
            SubjectCode VARCHAR(100)
        )
    """)
    cur.execute(f"TRUNCATE TABLE {map_table}")

    import pandas as pd
    df = pd.read_sql(f"SELECT * FROM {t_table}", conn)

    # find TeacherID column
    tid_col = next((c for c in df.columns if "teacher" in c.lower()), None)
    subs_col = next((c for c in df.columns if "subject" in c.lower()), None)

    for _, r in df.iterrows():
        teacher_id = str(r.get(tid_col) or "").strip()
        subs = str(r.get(subs_col) or "")
        if not teacher_id or not subs:
            continue
        parts = [p.strip() for p in subs.replace(";", ",").split(",") if p.strip()]
        for sub in parts:
            cur.execute(f"INSERT INTO {map_table} (TeacherID, SubjectCode) VALUES (%s,%s)", (teacher_id, sub))

    conn.commit()
    cur.close()
    conn.close()


def fetch_all_data(department):
    """
    Return dict with DataFrames:
      'teachers', 'subjects', 'rooms', 'teacher_subject_map', 'config'
    """
    conn = get_db_connection()
    dept = department.lower()

    def safe_read(tbl):
        try:
            return pd.read_sql(f"SELECT * FROM {tbl}", conn)
        except Exception:
            return pd.DataFrame()

    teachers = safe_read(f"teachers_raw_{dept}")
    subjects = safe_read(f"subjects_raw_{dept}")
    rooms = safe_read(f"rooms_raw_{dept}")
    tsm = safe_read(f"teacher_subject_map_{dept}")

    # load config (days_per_week, periods_per_day, num_batches, etc.)
    config = {}
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(f"SELECT config_key, config_value FROM timetable_config_{dept}")
        rows = cur.fetchall()
        config = {r["config_key"]: r["config_value"] for r in rows}
        cur.close()
    except Exception:
        config = {}

    conn.close()
    return {"teachers": teachers, "subjects": subjects, "rooms": rooms,
            "teacher_subject_map": tsm, "config": config}
