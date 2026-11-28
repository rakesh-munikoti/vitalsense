import os
import sys
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')
import shutil
import sqlite3
import random
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash

DB_PATH = os.path.join('instance', 'vital_sense.db')
BAK_PATH = os.path.join('instance', 'vital_sense.db.bak')

def run_migration_and_seed():
    print("🚀 Starting OPD cleanup and appointment generation...")
    if os.path.exists(DB_PATH) and not os.path.exists(BAK_PATH):
        shutil.copy2(DB_PATH, BAK_PATH)
        print("💾 Backup created at vital_sense.db.bak")

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # 1. Add gender column to users if not present
    cursor.execute("PRAGMA table_info(users)")
    cols = [c[1] for c in cursor.fetchall()]
    if 'gender' not in cols:
        cursor.execute("ALTER TABLE users ADD COLUMN gender VARCHAR(20) DEFAULT 'Male'")
        print("✅ Added 'gender' column to users table")

    # 2. Update existing patient profiles
    patients_update = [
        ('srinu', 'Srinu Maruvada', '+91 98480 22334', 32, 'Male', '91-0003-1928-4920'),
        ('aditya', 'Aditya Maruvada', '+91 99890 33445', 29, 'Male', '91-0004-1928-4920'),
        ('hasini', 'Hasini Salihundam', '+91 97000 44556', 27, 'Female', '91-0005-1928-4920'),
        ('ram', 'Ram Kumar', '+91 98491 55667', 45, 'Male', '91-0006-1928-4920'),
        ('saketh_bikkina', 'Saketh Bikkina', '+91 94401 66778', 25, 'Male', '91-0002-1928-4920'),
        ('testuser', 'Test User', '+91 90000 12345', 30, 'Male', '91-0011-1928-4920'),
        ('rakeshmunikoti', 'Rakesh Munikoti', '+91 98765 43210', 24, 'Male', '91-0001-1928-4920'),
        ('priya_sharma', 'Priya Sharma', '+91 94333 44556', 30, 'Female', '91-0007-1928-4920'),
        ('vikram_reddy', 'Vikram Reddy', '+91 93444 55667', 38, 'Male', '91-0008-1928-4920'),
        ('ananya_deshmukh', 'Ananya Deshmukh', '+91 92555 66778', 28, 'Female', '91-0009-1928-4920'),
        ('karthik_varma', 'Karthik Varma', '+91 91666 77889', 35, 'Male', '91-0010-1928-4920'),
    ]
    for username, name, phone, age, gender, abha in patients_update:
        cursor.execute("""
            UPDATE users 
            SET full_name = ?, phone = ?, age = ?, gender = ?, abha_number = ?
            WHERE username = ?
        """, (name, phone, age, gender, abha, username))
    conn.commit()

    # 3. Add more patient users for variety
    new_patients = [
        ('sneha_patel', 'sneha.patel@gmail.com', 'Sneha Patel', '+91 98221 44332', 31, 'Female', '91-0012-1928-4920'),
        ('rajesh_challa', 'rajesh.challa@gmail.com', 'Rajesh Challa', '+91 94412 88776', 48, 'Male', '91-0013-1928-4920'),
        ('kavitha_s', 'kavitha.s@gmail.com', 'Kavitha Sundaram', '+91 98402 33441', 52, 'Female', '91-0014-1928-4920'),
        ('manoj_nambiar', 'manoj.n@gmail.com', 'Manoj Nambiar', '+91 99611 22558', 40, 'Male', '91-0015-1928-4920'),
        ('divya_krishnan', 'divya.k@gmail.com', 'Divya Krishnan', '+91 98844 55667', 26, 'Female', '91-0016-1928-4920'),
        ('arvind_swamy', 'arvind.s@gmail.com', 'Arvind Swamy', '+91 98410 77889', 56, 'Male', '91-0017-1928-4920'),
        ('meera_nair', 'meera.nair@gmail.com', 'Meera Nair', '+91 94471 22334', 33, 'Female', '91-0018-1928-4920'),
        ('suresh_konda', 'suresh.konda@gmail.com', 'Suresh Konda', '+91 99850 66778', 41, 'Male', '91-0019-1928-4920'),
        ('pooja_hegde', 'pooja.hegde@gmail.com', 'Pooja Hegde', '+91 97401 55443', 29, 'Female', '91-0020-1928-4920'),
    ]
    pwd_hash = generate_password_hash('password123')
    for u, em, fn, ph, ag, gn, ab in new_patients:
        cursor.execute("SELECT id FROM users WHERE username = ?", (u,))
        if not cursor.fetchone():
            cursor.execute("""
                INSERT INTO users (username, email, password_hash, full_name, phone, age, gender, role, abha_number, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'patient', ?, ?)
            """, (u, em, pwd_hash, fn, ph, ag, gn, ab, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
    conn.commit()

    # Get all patient IDs
    cursor.execute("SELECT id FROM users WHERE role = 'patient'")
    patient_ids = [row[0] for row in cursor.fetchall()]
    print(f"👥 Total Patient Users available: {len(patient_ids)}")

    # 4. Remove all appointments before 2026-10-12
    cursor.execute("SELECT id FROM appointments WHERE appointment_date < '2026-10-12'")
    old_apt_ids = [r[0] for r in cursor.fetchall()]
    print(f"🗑️ Found {len(old_apt_ids)} appointments before 2026-10-12 to remove")

    if old_apt_ids:
        # Delete linked consultations
        cursor.execute(f"DELETE FROM consultations WHERE appointment_id IN ({','.join(map(str, old_apt_ids))})")
        # Delete appointments
        cursor.execute("DELETE FROM appointments WHERE appointment_date < '2026-10-12'")
        print("✅ Removed old appointments and orphan consultations before 2026-10-12")

    # 5. Remove old token queues before 2026-10-12
    cursor.execute("DELETE FROM token_queues WHERE queue_date < '2026-10-12'")
    print("✅ Removed old token queues before 2026-10-12")
    conn.commit()

    # 6. Retrieve all doctors
    cursor.execute("SELECT id, name, specialization, hospital_id, department_id FROM doctors")
    doctors = cursor.fetchall()
    print(f"🩺 Total Doctors: {len(doctors)}")

    # Date range: 2026-10-12 to 2026-10-18 (7 days)
    base_date = datetime(2026, 10, 12)
    dates = [(base_date + timedelta(days=i)).strftime('%Y-%m-%d') for i in range(7)]
    print(f"📅 Target Dates: {dates}")

    # Standard clinical slots
    all_time_slots = [
        "08:30 AM", "09:00 AM", "09:30 AM", "10:00 AM", "10:30 AM", "11:00 AM",
        "11:30 AM", "12:00 PM", "02:00 PM", "02:30 PM", "03:00 PM", "03:30 PM",
        "04:00 PM", "04:30 PM", "05:00 PM", "05:30 PM", "06:00 PM"
    ]

    # Specialty symptoms mapping
    specialty_complaints = {
        "Cardiology": [
            "Chest tightness during morning walks and elevated blood pressure",
            "Post-CABG routine ECG and echocardiogram review",
            "Hypertension titration and lipid profile checkup",
            "Shortness of breath on mild exertion with occasional palpitations",
            "Routine annual cardiac wellness check and treadmill evaluation",
            "Atypical chest discomfort and fatigue"
        ],
        "Orthopedics": [
            "Acute right knee joint pain and swelling on walking",
            "Lumbar spine stiffness after prolonged sitting",
            "Follow-up for hairline wrist fracture and cast review",
            "Bilateral shoulder rotator cuff soreness and limited range",
            "Post-trauma ankle sprain examination and weight-bearing assessment",
            "Cervical neck stiffness with upper back muscle spasm"
        ],
        "Neurology": [
            "Persistent unilateral throbbing migraine with light sensitivity",
            "Tingling sensation in fingertips and episodic mild dizziness",
            "Follow-up for sleep disturbance and restless legs syndrome",
            "Post-concussion tension headache checkup",
            "Mild vertigo upon waking in the morning",
            "Neuropathy screening and nerve conduction follow-up"
        ],
        "General Medicine": [
            "Intermittent low-grade viral fever with chills for 3 days",
            "Seasonal dry cough, throat irritation, and mild fatigue",
            "Comprehensive executive health wellness review",
            "Post-typhoid recovery consultation and complete blood count review",
            "Dyspepsia, acid reflux, and morning nausea",
            "Type-2 diabetes HbA1c review and insulin adjustment"
        ],
        "Dermatology": [
            "Contact dermatitis and itchy erythematous patch on forearms",
            "Severe cystic facial acne flare-up requiring prescription renewal",
            "Dry eczema patch evaluation and topical barrier cream review",
            "Psoriasis plaque monitoring and follow-up",
            "Scalp itching and seborrheic dermatitis assessment"
        ],
        "Pediatrics": [
            "Mild pediatric fever, runny nose, and decreased appetite",
            "Routine developmental milestone check and vaccination clearance",
            "Childhood nocturnal cough and wheezing review",
            "Pediatric ear pain and mild congestion",
            "Seasonal allergy and dietary review"
        ],
        "Gastroenterology": [
            "Abdominal cramping, bloating, and irregular bowel habits",
            "Persistent GERD and heartburn after spicy meals",
            "Grade-1 fatty liver lifestyle and dietary consultation",
            "Chronic gastritis follow-up and endoscopy report review",
            "Post-cholecystectomy digestive enzyme management"
        ],
        "Urology": [
            "Recurrent mild dysuria and lower abdominal discomfort",
            "Kidney stone follow-up (3mm right renal calculus)",
            "Prostate health evaluation and urinary flow checkup",
            "Hydration protocol and uric acid assessment"
        ],
        "ENT": [
            "Recurrent sinus congestion with frontal headache",
            "Tinnitus and slight hearing fullness in right ear",
            "Allergic rhinitis and post-nasal drip",
            "Tonsillitis evaluation and throat swab review"
        ],
        "Ophthalmology": [
            "Blurry vision when viewing digital monitors and eye strain",
            "Dry eye syndrome and burning sensation",
            "Diabetic retinopathy routine screening examination",
            "Post-cataract surgery routine follow-up"
        ],
        "Gynecology": [
            "Routine second-trimester antenatal scan consultation",
            "Irregular menstrual cycles and hormonal blood panel review",
            "PCOS management, weight optimization, and dietary plan",
            "Pelvic pain evaluation and ultrasound review"
        ]
    }
    default_complaints = [
        "Routine health checkup and vital signs assessment",
        "Follow-up consultation and medication refill review",
        "Mild fatigue, headache, and general malaise",
        "Preventive health consultation and lab review"
    ]

    def parse_time(ts):
        clean = ts.strip().upper()
        for fmt in ('%I:%M %p', '%I:%M%p', '%H:%M'):
            try:
                dt = datetime.strptime(clean, fmt)
                return dt.hour * 60 + dt.minute
            except ValueError:
                pass
        return 0

    total_created = 0
    rng = random.Random(42)

    for doc_id, doc_name, spec, hosp_id, dept_id in doctors:
        # Determine specialty complaints list
        complaints_list = default_complaints
        for k, v in specialty_complaints.items():
            if k.lower() in (spec or '').lower():
                complaints_list = v
                break

        for date_str in dates:
            is_today = (date_str == '2026-10-12')

            # Fetch existing appointments for this doctor on this date
            cursor.execute("""
                SELECT id, slot_time, status, token_number 
                FROM appointments 
                WHERE doctor_id = ? AND appointment_date = ?
            """, (doc_id, date_str))
            existing_apts = cursor.fetchall()
            existing_slots = {r[1] for r in existing_apts if r[1]}

            # Desired count: today -> 4 to 6, upcoming -> 3 to 5
            desired_count = rng.randint(4, 6) if is_today else rng.randint(3, 5)
            needed = max(0, desired_count - len(existing_apts))

            # Available slots not already booked
            available_slots = [s for s in all_time_slots if s not in existing_slots]
            rng.shuffle(available_slots)
            chosen_slots = available_slots[:needed]

            # Insert new appointments
            for slot in chosen_slots:
                pat_id = rng.choice(patient_ids)
                issue = rng.choice(complaints_list)
                # Today: 'accepted' so tokens are active; upcoming: mostly 'accepted' with some 'pending'
                status = 'accepted' if is_today else rng.choice(['accepted', 'accepted', 'accepted', 'pending'])
                
                cursor.execute("""
                    INSERT INTO appointments (
                        patient_id, hospital_id, doctor_id, department_id,
                        slot_time, appointment_date, issue_description,
                        status, token_number, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
                """, (
                    pat_id, hosp_id, doc_id, dept_id,
                    slot, date_str, issue,
                    status, '2026-10-11 10:00:00'
                ))
                total_created += 1

            # Now reindex all appointments for this (doc_id, date_str) chronologically!
            cursor.execute("""
                SELECT id, slot_time, status 
                FROM appointments 
                WHERE doctor_id = ? AND appointment_date = ? 
                  AND status NOT IN ('cancelled', 'rejected')
            """, (doc_id, date_str))
            day_apts = cursor.fetchall()

            # Sort by time minutes
            day_apts_sorted = sorted(day_apts, key=lambda a: (parse_time(a[1]), a[0]))

            # Assign sequential token numbers
            for idx, a in enumerate(day_apts_sorted, start=1):
                cursor.execute("UPDATE appointments SET token_number = ? WHERE id = ?", (idx, a[0]))

            # Sync or create TokenQueue
            total_tokens = max(len(day_apts_sorted), 1)
            now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            cursor.execute("""
                SELECT id, current_token FROM token_queues 
                WHERE doctor_id = ? AND queue_date = ?
            """, (doc_id, date_str))
            tq_row = cursor.fetchone()

            if not tq_row:
                cursor.execute("""
                    INSERT INTO token_queues (
                        hospital_id, doctor_id, queue_date,
                        current_token, total_tokens, status, updated_at
                    ) VALUES (?, ?, ?, 1, ?, 'active', ?)
                """, (hosp_id, doc_id, date_str, total_tokens, now_str))
            else:
                cursor.execute("""
                    UPDATE token_queues 
                    SET total_tokens = ?, status = 'active', updated_at = ?
                    WHERE id = ?
                """, (total_tokens, now_str, tq_row[0]))

    conn.commit()
    print(f"🎉 Created {total_created} new upcoming appointments!")

    # Verify counts
    cursor.execute("SELECT COUNT(*) FROM appointments WHERE appointment_date >= '2026-10-12'")
    active_cnt = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM token_queues WHERE queue_date >= '2026-10-12'")
    tq_cnt = cursor.fetchone()[0]
    cursor.execute("SELECT appointment_date, COUNT(*) FROM appointments GROUP BY appointment_date ORDER BY appointment_date")
    date_breakdown = cursor.fetchall()

    print(f"📊 Active Appointments >= 2026-10-12: {active_cnt}")
    print(f"📊 Active TokenQueues >= 2026-10-12: {tq_cnt}")
    print("📅 Appointments breakdown by date:")
    for d, c in date_breakdown:
        print(f"   {d}: {c} appointments")

    conn.close()
    print("✅ Database migration and seeding successfully finished!")

if __name__ == '__main__':
    run_migration_and_seed()
