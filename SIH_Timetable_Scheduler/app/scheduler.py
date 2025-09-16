import time, math, random
from collections import Counter
import pandas as pd
from app.database import get_db_connection, fetch_all_data
from app.database import get_subject_selection

def split_hours(total):
    lec = math.floor(total * 0.6)
    lab = math.floor(total * 0.3)
    tut = total - lec - lab
    return max(0, lec), max(0, lab), max(0, tut)

def find_column(df, candidates):
    if df is None or df.empty:
        return None
    cols = {c.lower(): c for c in df.columns}
    for cand in candidates:
        if cand.lower() in cols:
            return cols[cand.lower()]
    for cand in candidates:
        for c in df.columns:
            if cand.lower() in c.lower():
                return c
    return None

def ensure_table():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS timetable_assignments (
        id INT AUTO_INCREMENT PRIMARY KEY,
        department VARCHAR(64),
        class_name VARCHAR(128),
        day VARCHAR(8),
        slot INT,
        subject VARCHAR(255),
        subject_type VARCHAR(64),
        teacher VARCHAR(255),
        room VARCHAR(255)
    )""")
    conn.commit()
    cur.close()
    conn.close()

def load_existing_busy():
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT day, slot, LOWER(teacher) AS teacher, LOWER(room) AS room FROM timetable_assignments")
        rows = cur.fetchall()
    except Exception:
        rows = []
    cur.close()
    conn.close()
    tbusy, rbusy = set(), set()
    for r in rows:
        tbusy.add((r["day"], int(r["slot"]), r["teacher"]))
        rbusy.add((r["day"], int(r["slot"]), r["room"]))
    return tbusy, rbusy

def generate_timetable(department, timeout_seconds=120):
    start = time.time()
    dept = department.lower()
    ensure_table()

    # --- Load data ---
    data = fetch_all_data(dept)
    teachers_df, subjects_df, rooms_df = data["teachers"], data["subjects"], data["rooms"]
    tsm_df, config = data["teacher_subject_map"], data["config"]

    days_per_week = int(config.get("days_per_week", 5))
    periods_per_day = int(config.get("periods_per_day", 6))
    num_batches = int(config.get("num_batches", 1))
    days = ["Mon","Tue","Wed","Thu","Fri","Sat"][:days_per_week]
    periods = [f"P{p}" for p in range(1, periods_per_day+1)]

    if subjects_df.empty or rooms_df.empty or teachers_df.empty:
        return {"status":"error","message":"Missing input data (teachers, subjects, or rooms)."}

    # --- Build batches ---
    batches = [f"{dept.upper()}-{i}" for i in range(1, num_batches+1)]
    batch_sessions = {b: [] for b in batches}

    # --- Subject columns ---
    sub_code = find_column(subjects_df, ["SubjectCode"])
    sub_name = find_column(subjects_df, ["SubjectName","Name"])
    sub_dept = find_column(subjects_df, ["Department"])
    sub_hours = find_column(subjects_df, ["WeeklyHours"])
    sub_pref = find_column(subjects_df, ["PreferredRoomType"])

    user_subjects = set(get_subject_selection(dept))
    for _, r in subjects_df.iterrows():
        if r.get(sub_dept) and str(r[sub_dept]).lower() != dept:
            continue
        code = str(r.get(sub_code,"")).strip()

        if user_subjects and code not in user_subjects:
            continue
        
        name = str(r.get(sub_name,"") or code)
        hours = int(float(r.get(sub_hours,0) or 0))
        pref = str(r.get(sub_pref,"") or "")
        lec, lab, tut = split_hours(hours)

        for b in batches:
            batch_sessions[b] += [{"subject_code": code,"subject_name": name,"type":"Lecture","preferred_room":pref}]*lec
            batch_sessions[b] += [{"subject_code": code,"subject_name": name,"type":"Lab","preferred_room":pref}]*lab
            batch_sessions[b] += [{"subject_code": code,"subject_name": name,"type":"Tutorial","preferred_room":pref}]*tut

    # --- Teacher columns ---
    teacher_id = find_column(teachers_df, ["TeacherID"])
    teacher_name = find_column(teachers_df, ["TeacherName","Name"])
    teacher_list = teachers_df[teacher_id].dropna().astype(str).tolist()

    total_sessions = sum(len(v) for v in batch_sessions.values())
    per_teacher_max = max(10, math.ceil(total_sessions / max(1,len(teacher_list))))
    teacher_load = Counter()
    mem_teacher_busy, mem_room_busy = load_existing_busy()

    # --- Precompute teacher-subject mapping ---
    sub_teacher_map = {}
    if not tsm_df.empty:
        for _, row in tsm_df.iterrows():
            sc = str(row["SubjectCode"]).lower()
            tid = str(row["TeacherID"])
            sub_teacher_map.setdefault(sc, []).append(tid)

    # --- Precompute room availability ---
    room_ids = rooms_df[find_column(rooms_df, ["RoomID"])].astype(str).tolist()
    room_types = {}
    type_col = find_column(rooms_df, ["RoomType"])
    for _, r in rooms_df.iterrows():
        rid = str(r[find_column(rooms_df, ["RoomID"])])
        room_types[rid] = str(r.get(type_col,""))

    room_free = {(day, slot): set(room_ids) for day in days for slot in range(1, periods_per_day+1)}

    # --- Initialize grids ---
    grids = {b: pd.DataFrame("Free", index=days, columns=periods) for b in batches}
    free_slots = {b: [(d, s) for d in days for s in range(1, periods_per_day+1)] for b in batches}
    assignments = []

    # --- Helper functions ---
    def candidates(sub_code):
        return sub_teacher_map.get(sub_code.lower(), teacher_list)

    def find_room(pref, day, slot):
        for rid in list(room_free.get((day, slot), [])):
            if pref and pref.lower() not in room_types.get(rid,"").lower():
                continue
            return rid
        # fallback: take any available room
        if room_free.get((day, slot)):
            return next(iter(room_free[(day, slot)]))
        return None

    # --- Assign sessions ---
    for b in batches:
        sessions = batch_sessions[b]
        random.shuffle(sessions)
        random.shuffle(free_slots[b])
        for s in sessions:
            placed = False
            cand_teachers = candidates(s["subject_code"])
            random.shuffle(cand_teachers)

            for day, slot in free_slots[b]:
                room = find_room(s["preferred_room"], day, slot)
                if not room: continue
                for t in cand_teachers:
                    if teacher_load[t] >= per_teacher_max: continue
                    if (day, slot, t.lower()) in mem_teacher_busy: continue

                    # --- Assign ---
                    entry = f"{s['subject_name']} ({t}, {room})"
                    grids[b].at[day,f"P{slot}"] = entry
                    mem_teacher_busy.add((day, slot, t.lower()))
                    mem_room_busy.add((day, slot, room.lower()))
                    room_free[(day, slot)].remove(room)
                    teacher_load[t]+=1
                    assignments.append({"department":dept,"class_name":b,"day":day,"slot":slot,
                                        "subject":s["subject_name"],"subject_type":s["type"],
                                        "teacher":t,"room":room})
                    free_slots[b].remove((day, slot))
                    placed=True
                    break
                if placed: break

            # --- Safe fallback assignment ---
            if not placed and free_slots[b]:
                day, slot = free_slots[b][0]

                available_rooms = list(room_free.get((day, slot), []))
                if not available_rooms:
                    continue  # skip if no room is available

                room = random.choice(available_rooms)
                available_teachers = [t for t in teacher_list if teacher_load[t] < per_teacher_max]
                if not available_teachers:
                    available_teachers = teacher_list
                t = random.choice(available_teachers)

                entry = f"{s['subject_name']} ({t}, {room})"
                grids[b].at[day,f"P{slot}"] = entry
                mem_teacher_busy.add((day, slot, t.lower()))
                mem_room_busy.add((day, slot, room.lower()))
                room_free[(day, slot)].remove(room)
                teacher_load[t]+=1
                assignments.append({"department":dept,"class_name":b,"day":day,"slot":slot,
                                    "subject":s["subject_name"],"subject_type":s["type"],
                                    "teacher":t,"room":room})
                free_slots[b].remove((day, slot))

            if time.time() - start > timeout_seconds:
                return {"status":"fail","message":"Timeout reached during scheduling."}

    # --- Save to DB ---
    conn = get_db_connection()
    cur = conn.cursor()
    for a in assignments:
        cur.execute("""INSERT INTO timetable_assignments
                       (department,class_name,day,slot,subject,subject_type,teacher,room)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                       (a["department"],a["class_name"],a["day"],a["slot"],a["subject"],
                        a["subject_type"],a["teacher"],a["room"]))
    conn.commit(); cur.close(); conn.close()

    # --- Save to Excel ---
    out = f"data/timetable_{dept}.xlsx"
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        for b,grid in grids.items():
            grid.to_excel(writer, sheet_name=b[:31])

    return {"status":"ok","message":f"Timetable generated for {dept}. Excel: {out}",
            "num_assignments":len(assignments),"excel":out}
