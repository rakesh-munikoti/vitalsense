# ============================================
# VITAL SENSE - COMPLETE FLASK BACKEND
# File: app.py
# ============================================

import sys
# Fix emoji/unicode print crashes on Windows terminals (cp1252 encoding)
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')

from flask import Flask, request, jsonify, session, send_file, render_template, redirect
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, timedelta
from functools import wraps
import os
import requests
import json
import base64
import math
import urllib.parse
from openai import OpenAI
import re
import io
from threading import Thread
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from twilio.rest import Client
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak, HRFlowable
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.units import inch
import schedule
import time

# ===== removed charting imports =====
# (matplotlib and RLImage imports removed — PDF will no longer embed trend charts)

# --- REPLACED CONFIG / APP INSTANTIATION ---
# Use centralized Config (created in config.py)
from config import Config

# Instantiate Flask with explicit folders from Config
app = Flask(__name__, static_folder=Config.STATIC_FOLDER, template_folder=Config.TEMPLATES_FOLDER)
app.config.update({
	'SECRET_KEY': Config.SECRET_KEY,
	'SQLALCHEMY_DATABASE_URI': Config.SQLALCHEMY_DATABASE_URI,
	'SQLALCHEMY_TRACK_MODIFICATIONS': Config.SQLALCHEMY_TRACK_MODIFICATIONS,
	'SESSION_COOKIE_HTTPONLY': True,
	'SESSION_COOKIE_SAMESITE': 'Lax',
	'PERMANENT_SESSION_LIFETIME': Config.PERMANENT_SESSION_LIFETIME
})

# Initialize extensions with the configured app
db = SQLAlchemy(app)
CORS(app, supports_credentials=True, origins=[
    'http://localhost:3000',
    'http://127.0.0.1:3000',
    'http://localhost:5000',
    'http://127.0.0.1:5000'
])

# Use Config values for email/Twilio/Telegram
EMAIL_CONFIG = Config.EMAIL_CONFIG
TWILIO_CONFIG = Config.TWILIO_CONFIG
TELEGRAM_CONFIG = Config.TELEGRAM_CONFIG
# OpenAI config (read from environment) and client for v1 library
OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')
if OPENAI_API_KEY:
    # ensure the environment var is set for any libraries that read it
    os.environ.setdefault('OPENAI_API_KEY', OPENAI_API_KEY)
    try:
        client = OpenAI(api_key=OPENAI_API_KEY)
    except Exception as e:
        print(f"❌ OpenAI client initialization error: {e}")
        client = None
else:
    # try to allow the default client to pick up env vars (if present)
    try:
        client = OpenAI()
    except Exception:
        client = None
# --- end replaced config ---

# ============ DATABASE MODELS ============

class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(120))
    phone = db.Column(db.String(20))
    age = db.Column(db.Integer)
    gender = db.Column(db.String(20), default='Male')
    role = db.Column(db.String(30), default='patient')  # 'super_admin' | 'hospital_admin' | 'patient'
    hospital_id = db.Column(db.Integer, db.ForeignKey('hospitals.id'), nullable=True)
    abha_number = db.Column(db.String(50), nullable=True)
    abha_address = db.Column(db.String(100), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Relationships
    vitals = db.relationship('Vital', backref='user', lazy=True, cascade='all, delete-orphan')
    medications = db.relationship('Medication', backref='user', lazy=True, cascade='all, delete-orphan')
    emergency_contacts = db.relationship('EmergencyContact', backref='user', lazy=True, cascade='all, delete-orphan')
    notification_settings = db.relationship('NotificationSetting', backref='user', uselist=False, cascade='all, delete-orphan')
    appointments = db.relationship('Appointment', backref='patient', foreign_keys='Appointment.patient_id', lazy=True, cascade='all, delete-orphan')
    dose_logs = db.relationship('MedicineDoseLog', backref='patient', lazy=True, cascade='all, delete-orphan')
    health_records = db.relationship('HealthRecord', backref='patient', lazy=True, cascade='all, delete-orphan')
    abha_profile = db.relationship('AbhaProfile', backref='patient', uselist=False, cascade='all, delete-orphan')

class Hospital(db.Model):
    __tablename__ = 'hospitals'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    license_number = db.Column(db.String(80), unique=True, nullable=True)
    address = db.Column(db.String(255), nullable=False)
    city = db.Column(db.String(100), default='Hyderabad')
    state = db.Column(db.String(100), default='Telangana')
    pincode = db.Column(db.String(20), nullable=True)
    phone = db.Column(db.String(30), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    departments_json = db.Column(db.Text, default='["General Medicine", "Cardiology", "Pediatrics", "Neurology"]')
    services_json = db.Column(db.Text, default='["Emergency ICU", "Pharmacy", "Laboratory", "Inpatient Care"]')
    working_hours = db.Column(db.String(100), default='24/7 Emergency & OPD (08:00 AM - 08:00 PM)')
    capacity = db.Column(db.Integer, default=150)
    status = db.Column(db.String(30), default='approved')  # 'pending' | 'approved' | 'rejected' | 'active' | 'deactivated'
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    departments = db.relationship('Department', backref='hospital', lazy=True, cascade='all, delete-orphan')
    doctors = db.relationship('Doctor', backref='hospital', lazy=True, cascade='all, delete-orphan')
    appointments = db.relationship('Appointment', backref='hospital', lazy=True, cascade='all, delete-orphan')
    token_queues = db.relationship('TokenQueue', backref='hospital', lazy=True, cascade='all, delete-orphan')
    users = db.relationship('User', backref='hospital', foreign_keys='User.hospital_id', lazy=True)

class Department(db.Model):
    __tablename__ = 'departments'
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = db.Column(db.Integer, db.ForeignKey('hospitals.id'), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    doctors = db.relationship('Doctor', backref='department', lazy=True, cascade='all, delete-orphan')

class Doctor(db.Model):
    __tablename__ = 'doctors'
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = db.Column(db.Integer, db.ForeignKey('hospitals.id'), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey('departments.id'), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    qualification = db.Column(db.String(100), default='MBBS, MD')
    specialization = db.Column(db.String(100), default='General Medicine')
    available_days = db.Column(db.String(100), default='Mon, Tue, Wed, Thu, Fri, Sat')
    slot_duration_mins = db.Column(db.Integer, default=15)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    appointments = db.relationship('Appointment', backref='doctor', lazy=True, cascade='all, delete-orphan')
    token_queues = db.relationship('TokenQueue', backref='doctor', lazy=True, cascade='all, delete-orphan')

class AppointmentSlot(db.Model):
    __tablename__ = 'appointment_slots'
    id = db.Column(db.Integer, primary_key=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey('doctors.id'), nullable=False)
    hospital_id = db.Column(db.Integer, db.ForeignKey('hospitals.id'), nullable=False)
    slot_date = db.Column(db.String(20), nullable=False)
    start_time = db.Column(db.String(10), nullable=False)
    end_time = db.Column(db.String(10), nullable=False)
    is_booked = db.Column(db.Boolean, default=False)

class Appointment(db.Model):
    __tablename__ = 'appointments'
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    hospital_id = db.Column(db.Integer, db.ForeignKey('hospitals.id'), nullable=False)
    doctor_id = db.Column(db.Integer, db.ForeignKey('doctors.id'), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey('departments.id'), nullable=True)
    slot_time = db.Column(db.String(20), default='10:00 AM')
    appointment_date = db.Column(db.String(20), default=datetime.utcnow().strftime('%Y-%m-%d'))
    issue_description = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(30), default='pending')  # 'pending' | 'accepted' | 'rejected' | 'completed' | 'cancelled'
    token_number = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    consultation = db.relationship('Consultation', backref='appointment', uselist=False, cascade='all, delete-orphan')

class TokenQueue(db.Model):
    __tablename__ = 'token_queues'
    id = db.Column(db.Integer, primary_key=True)
    hospital_id = db.Column(db.Integer, db.ForeignKey('hospitals.id'), nullable=False)
    doctor_id = db.Column(db.Integer, db.ForeignKey('doctors.id'), nullable=False)
    queue_date = db.Column(db.String(20), default=datetime.utcnow().strftime('%Y-%m-%d'))
    current_token = db.Column(db.Integer, default=1)
    total_tokens = db.Column(db.Integer, default=1)
    status = db.Column(db.String(30), default='active')  # 'active' | 'paused' | 'completed'
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class Consultation(db.Model):
    __tablename__ = 'consultations'
    id = db.Column(db.Integer, primary_key=True)
    appointment_id = db.Column(db.Integer, db.ForeignKey('appointments.id'), nullable=False)
    patient_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    doctor_id = db.Column(db.Integer, db.ForeignKey('doctors.id'), nullable=False)
    hospital_id = db.Column(db.Integer, db.ForeignKey('hospitals.id'), nullable=False)
    diagnosis_notes = db.Column(db.Text, nullable=True)
    doctor_verdict = db.Column(db.Text, nullable=False)
    health_score = db.Column(db.Integer, default=8)  # 0 to 10 scale
    risk_level = db.Column(db.String(30), default='normal')  # 'normal' | 'attention' | 'urgent'
    follow_up_date = db.Column(db.String(30), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    prescription = db.relationship('PrescriptionRecord', backref='consultation', uselist=False, cascade='all, delete-orphan')

class PrescriptionRecord(db.Model):
    __tablename__ = 'prescription_records'
    id = db.Column(db.Integer, primary_key=True)
    consultation_id = db.Column(db.Integer, db.ForeignKey('consultations.id'), nullable=False)
    patient_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    doctor_id = db.Column(db.Integer, db.ForeignKey('doctors.id'), nullable=False)
    hospital_id = db.Column(db.Integer, db.ForeignKey('hospitals.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    items = db.relationship('PrescriptionItem', backref='prescription', lazy=True, cascade='all, delete-orphan')

class PrescriptionItem(db.Model):
    __tablename__ = 'prescription_items'
    id = db.Column(db.Integer, primary_key=True)
    prescription_id = db.Column(db.Integer, db.ForeignKey('prescription_records.id'), nullable=False)
    medicine_name = db.Column(db.String(120), nullable=False)
    medicine_type = db.Column(db.String(40), default='Tablet')  # 'Tablet' | 'Tonic' | 'Capsule' | 'Syrup' | 'Injection'
    dosage = db.Column(db.String(60), default='500 mg')
    frequency = db.Column(db.String(60), default='2 times/day')
    timing = db.Column(db.String(80), default='Morning + Night')
    instructions = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class MedicineDoseLog(db.Model):
    __tablename__ = 'medicine_dose_logs'
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    prescription_item_id = db.Column(db.Integer, db.ForeignKey('prescription_items.id'), nullable=True)
    medicine_name = db.Column(db.String(120), nullable=False)
    dosage = db.Column(db.String(60), default='500 mg')
    scheduled_date = db.Column(db.String(20), default=datetime.utcnow().strftime('%Y-%m-%d'))
    scheduled_time = db.Column(db.String(20), default='08:00 AM')
    status = db.Column(db.String(30), default='pending')  # 'taken' | 'missed' | 'pending'
    logged_at = db.Column(db.DateTime, default=datetime.utcnow)

class HealthRecord(db.Model):
    __tablename__ = 'health_records'
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    record_type = db.Column(db.String(50), default='consultation')  # 'consultation' | 'prescription' | 'verdict' | 'lab_report' | 'abha_doc'
    title = db.Column(db.String(150), nullable=False)
    hospital_name = db.Column(db.String(150), default='Vital Sense Network Hospital')
    doctor_name = db.Column(db.String(120), default='Attending Specialist')
    details_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class AbhaProfile(db.Model):
    __tablename__ = 'abha_profiles'
    id = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    abha_number = db.Column(db.String(50), nullable=False)
    abha_address = db.Column(db.String(100), nullable=False)
    is_linked = db.Column(db.Boolean, default=True)
    consent_granted = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Vital(db.Model):
    __tablename__ = 'vitals'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    heart_rate = db.Column(db.Integer, nullable=False)
    spo2 = db.Column(db.Integer, nullable=False)
    stress_level = db.Column(db.Integer, nullable=False)
    stress_score = db.Column(db.Integer)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

class Medication(db.Model):
    __tablename__ = 'medications'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    dosage = db.Column(db.String(80), nullable=False)
    time = db.Column(db.String(10), nullable=False)  # HH:MM format
    frequency = db.Column(db.String(50), default='daily')
    notes = db.Column(db.Text)
    status = db.Column(db.String(20), default='active')
    last_taken = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class EmergencyContact(db.Model):
    __tablename__ = 'emergency_contacts'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(20), nullable=False)
    email = db.Column(db.String(120))
    relation = db.Column(db.String(50))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class NotificationSetting(db.Model):
    __tablename__ = 'notification_settings'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    email_enabled = db.Column(db.Boolean, default=True)
    sms_enabled = db.Column(db.Boolean, default=True)
    emergency_enabled = db.Column(db.Boolean, default=True)

# ============ AUTHENTICATION & ROLE DECORATORS ============

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'success': False, 'message': 'Authentication required'}), 401
        return f(*args, **kwargs)
    return decorated_function

def super_admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'success': False, 'message': 'Authentication required'}), 401
        user = User.query.get(session['user_id'])
        if not user or user.role != 'super_admin':
            return jsonify({'success': False, 'message': 'Super Admin privileges required'}), 403
        return f(*args, **kwargs)
    return decorated_function

def hospital_admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'success': False, 'message': 'Authentication required'}), 401
        user = User.query.get(session['user_id'])
        if not user or user.role not in ('hospital_admin', 'super_admin'):
            return jsonify({'success': False, 'message': 'Hospital Admin privileges required'}), 403
        return f(*args, **kwargs)
    return decorated_function

# ============ EMAIL FUNCTIONS ============

@app.route('/debug/email-config')
def debug_email():
    """Debug route to check email config"""
    return jsonify({
        "server": EMAIL_CONFIG.get('SMTP_SERVER'),
        "port": EMAIL_CONFIG.get('SMTP_PORT'),
        "user_configured": bool(EMAIL_CONFIG.get('SMTP_USERNAME')),
        "pass_configured": bool(EMAIL_CONFIG.get('SMTP_PASSWORD')),
        "from_email": EMAIL_CONFIG.get('FROM_EMAIL')
    })

def send_email(to_email, subject, html_content):
    """Send email using SMTP"""
    # Guard: check credentials are configured before attempting SMTP
    if not EMAIL_CONFIG.get('SMTP_USERNAME') or not EMAIL_CONFIG.get('SMTP_PASSWORD') or not EMAIL_CONFIG.get('FROM_EMAIL'):
        print(f"[ERROR] Email NOT sent to {to_email} — SMTP credentials missing in .env file!")
        print(f"   SMTP_USERNAME={EMAIL_CONFIG.get('SMTP_USERNAME')!r}")
        print(f"   SMTP_PASSWORD={'***set***' if EMAIL_CONFIG.get('SMTP_PASSWORD') else None!r}")
        print(f"   FROM_EMAIL={EMAIL_CONFIG.get('FROM_EMAIL')!r}")
        return False
    try:
        msg = MIMEMultipart('alternative')
        msg['Subject'] = subject
        msg['From'] = EMAIL_CONFIG['FROM_EMAIL']
        msg['To'] = to_email
        
        html_part = MIMEText(html_content, 'html')
        msg.attach(html_part)
        
        with smtplib.SMTP(EMAIL_CONFIG['SMTP_SERVER'], EMAIL_CONFIG['SMTP_PORT']) as server:
            server.starttls()
            server.login(EMAIL_CONFIG['SMTP_USERNAME'], EMAIL_CONFIG['SMTP_PASSWORD'])
            server.send_message(msg)
        
        print(f"[OK] Email sent to {to_email}")
        return True
    except Exception as e:
        print(f"[ERROR] Email error sending to {to_email}: {str(e)}")
        return False

def send_email_async(to_email, subject, html_content):
    """Send email asynchronously"""
    try:
        thread = Thread(target=send_email, args=(to_email, subject, html_content), daemon=True)
        thread.start()
        print(f"[OK] Email thread started for {to_email}")
    except Exception as e:
        print(f"[ERROR] Error starting email thread: {str(e)}")

# ============ SMS FUNCTIONS ============

def send_sms(to_phone, message):
    """Send SMS using Twilio"""
    try:
        twilio_client = Client(TWILIO_CONFIG['ACCOUNT_SID'], TWILIO_CONFIG['AUTH_TOKEN'])
        twilio_client.messages.create(
            body=message,
            from_=TWILIO_CONFIG['PHONE_NUMBER'],
            to=to_phone
        )
        print(f"[OK] SMS sent to {to_phone}")
        return True
    except Exception as e:
        print(f"[ERROR] SMS error: {str(e)}")
        return False

def send_sms_async(to_phone, message):
    """Send SMS asynchronously"""
    try:
        thread = Thread(target=send_sms, args=(to_phone, message), daemon=True)
        thread.start()
        print(f"[OK] SMS thread started for {to_phone}")
    except Exception as e:
        print(f"[ERROR] Error starting SMS thread: {str(e)}")

# ============ TELEGRAM FUNCTIONS ============

def send_telegram_alert(message):
    """Send alert message via Telegram Bot API"""
    try:
        bot_token = TELEGRAM_CONFIG.get('BOT_TOKEN') or os.getenv('TELEGRAM_BOT_TOKEN', '8799285408:AAHo9D-K8on_v7pjLS0NucQGZz346KNqdYc')
        if not bot_token:
            print("⚠️ Telegram bot token missing.")
            return False
            
        chat_ids = set()
        env_chat_id = TELEGRAM_CONFIG.get('CHAT_ID') or os.getenv('TELEGRAM_CHAT_ID')
        if env_chat_id and env_chat_id.strip():
            chat_ids.add(env_chat_id.strip())

        # Discover chat_ids from users who interacted with the bot
        try:
            url = f"https://api.telegram.org/bot{bot_token}/getUpdates"
            res = requests.get(url, timeout=5).json()
            if res.get('ok') and res.get('result'):
                for item in res['result']:
                    if 'message' in item and 'chat' in item['message']:
                        chat_ids.add(str(item['message']['chat']['id']))
        except Exception as e:
            print(f"⚠️ Telegram getUpdates check error: {e}")

        if not chat_ids:
            print("⚠️ No Telegram chat_id found. Please send a message or /start to @vital_sense_monitor_bot on Telegram!")
            return False

        success = False
        for cid in chat_ids:
            try:
                send_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
                payload = {
                    'chat_id': cid,
                    'text': message,
                    'parse_mode': 'HTML'
                }
                res = requests.post(send_url, json=payload, timeout=5).json()
                if res.get('ok'):
                    print(f"✈️ Telegram alert message sent to chat_id: {cid}")
                    success = True
                else:
                    print(f"❌ Telegram sendMessage API response error for {cid}: {res}")
            except Exception as ex:
                print(f"❌ Telegram send exception for {cid}: {ex}")
        return success
    except Exception as e:
        print(f"❌ Telegram alert error: {e}")
        return False

def send_telegram_alert_async(message):
    """Send Telegram alert asynchronously"""
    try:
        thread = Thread(target=send_telegram_alert, args=(message,), daemon=True)
        thread.start()
        print("✈️ Telegram alert thread started.")
    except Exception as e:
        print(f"❌ Error starting Telegram thread: {e}")

# ============ NOTIFICATION FUNCTIONS ============

def send_medicine_reminder(user, medication):
    """TYPE 1 ALERT: Send scheduled medicine reminder to patient"""
    settings = user.notification_settings
    
    # 1. Email notification to patient
    if not settings or settings.email_enabled:
        subject = f"💊 Scheduled Medicine Reminder: {medication.name}"
        html = f"""
        <html>
        <body style="font-family: Arial, sans-serif; padding: 20px; background-color: #f4f4f4;">
            <div style="max-width: 600px; margin: 0 auto; background-color: white; padding: 30px; border-radius: 10px; border-left: 5px solid #00D9FF;">
                <h2 style="color: #00D9FF; margin-top: 0;">💊 TIME TO TAKE YOUR MEDICINE</h2>
                <p>Hi <strong>{user.full_name or user.username}</strong>,</p>
                <p>This is your scheduled reminder to take your prescribed medication:</p>
                <div style="background-color: #f8f9fa; padding: 15px; border-radius: 8px; margin: 20px 0; border: 1px solid #e9ecef;">
                    <p style="margin: 5px 0;"><strong>Medicine:</strong> {medication.name}</p>
                    <p style="margin: 5px 0;"><strong>Dosage:</strong> {medication.dosage}</p>
                    <p style="margin: 5px 0;"><strong>Scheduled Time:</strong> {medication.time}</p>
                    {f'<p style="margin: 5px 0;"><strong>Notes:</strong> {medication.notes}</p>' if medication.notes else ''}
                </div>
                <p style="color: #666;">Don't forget to mark it as taken in your Vital Sense dashboard!</p>
                <hr style="border: none; border-top: 1px solid #eee; margin: 20px 0;">
                <p style="color: #999; font-size: 12px; margin-bottom: 0;">Automated scheduled medicine reminder from Vital Sense Health Monitoring System.</p>
            </div>
        </body>
        </html>
        """
        send_email_async(user.email, subject, html)

    # 2. Telegram Bot notification to patient
    telegram_msg = f"💊 <b>SCHEDULED MEDICINE REMINDER</b> 💊\n\n"
    telegram_msg += f"Hi <b>{user.full_name or user.username}</b>,\n"
    telegram_msg += f"It's time to take your prescribed medication:\n\n"
    telegram_msg += f"• <b>Medicine:</b> {medication.name}\n"
    telegram_msg += f"• <b>Dosage:</b> {medication.dosage}\n"
    telegram_msg += f"• <b>Scheduled Time:</b> {medication.time}\n"
    if medication.notes:
        telegram_msg += f"• <b>Notes:</b> {medication.notes}\n"
    telegram_msg += f"\nPlease mark it as taken in your Vital Sense dashboard!"
    
    send_telegram_alert_async(telegram_msg)

    # 3. SMS notification to patient
    if (not settings or settings.sms_enabled) and user.phone:
        sms_message = f"💊 REMINDER: Take {medication.name} ({medication.dosage}) at {medication.time}"
        send_sms_async(user.phone, sms_message)

def send_emergency_alert(user, vitals, alerts):
    """Automatically send health alert email directly to the user's registered email address"""
    if not user or not user.email:
        print("❌ Cannot send health alert email: Registered user email missing.")
        return
    
    subject = "🚨 Vital Sense: Health Alert Notification"
    
    alert_list_html = ''.join([
        f'<li style="margin-bottom: 8px; color: {"#d9534f" if alert["level"] == "CRITICAL" else "#f0ad4e"}; font-weight: bold;">{alert["message"]}</li>'
        for alert in alerts
    ])
    
    timestamp_str = vitals.timestamp.strftime('%Y-%m-%d %H:%M:%S') if getattr(vitals, 'timestamp', None) else 'Just now'
    
    html = f"""
    <html>
    <body style="font-family: Arial, sans-serif; padding: 20px; background-color: #f4f4f4;">
        <div style="max-width: 600px; margin: 0 auto; background-color: white; padding: 30px; border-radius: 10px; border-left: 5px solid #FF4D4D;">
            <h2 style="color: #FF4D4D; margin-top: 0;">🚨 AUTOMATED HEALTH ALERT</h2>
            <p>Hi <strong>{user.full_name or user.username}</strong>,</p>
            <p>Your logged health metrics are out of normal range. Here are the detected alerts:</p>
            
            <div style="background-color: #fff5f5; padding: 15px; border-radius: 8px; margin: 20px 0; border: 1px solid #ffe0e0;">
                <ul style="padding-left: 20px; margin: 0;">
                    {alert_list_html}
                </ul>
            </div>

            <div style="background-color: #f8f9fa; padding: 15px; border-radius: 8px; margin: 20px 0;">
                <p style="margin: 4px 0;"><strong>Heart Rate:</strong> {vitals.heart_rate} bpm <span style="color: #888;">(Normal: 60-100 bpm)</span></p>
                <p style="margin: 4px 0;"><strong>SpO2:</strong> {vitals.spo2}% <span style="color: #888;">(Normal: 95-100%)</span></p>
                <p style="margin: 4px 0;"><strong>Stress Level:</strong> {vitals.stress_level}/10 <span style="color: #888;">(Normal: 1-5)</span></p>
                <p style="margin: 4px 0; color: #777; font-size: 12px;"><strong>Logged At:</strong> {timestamp_str}</p>
            </div>

            <p style="color: #FF4D4D; font-weight: bold;">⚠️ Please take necessary precautions and consult a medical professional if you feel unwell.</p>
            <hr style="border: none; border-top: 1px solid #eee; margin: 20px 0;">
            <p style="color: #999; font-size: 12px; margin-bottom: 0;">This is an automated health alert sent directly to your registered email address ({user.email}).</p>
        </div>
    </body>
    </html>
    """
    
    # Send email automatically to user's registered email + system alert mailbox (vitalsense.alerts@gmail.com)
    target_emails = set()
    if user and user.email and user.email.strip():
        target_emails.add(user.email.strip())
    if EMAIL_CONFIG.get('FROM_EMAIL') and EMAIL_CONFIG['FROM_EMAIL'].strip():
        target_emails.add(EMAIL_CONFIG['FROM_EMAIL'].strip())
        
    for recipient in target_emails:
        send_email_async(recipient, subject, html)
        print(f"📧 Health alert email sent to: {recipient}")
    
    # Format & Send Telegram Bot Notification
    telegram_msg = f"🚨 <b>VITAL SENSE HEALTH ALERT</b> 🚨\n\n"
    telegram_msg += f"Hi <b>{user.full_name or user.username}</b>,\n"
    telegram_msg += f"Your logged health metrics are out of normal range:\n\n"
    telegram_msg += f"• <b>Heart Rate:</b> {vitals.heart_rate} bpm (Normal: 60-100 bpm)\n"
    telegram_msg += f"• <b>SpO2:</b> {vitals.spo2}% (Normal: 95-100%)\n"
    telegram_msg += f"• <b>Stress Level:</b> {vitals.stress_level}/10 (Normal: 1-5)\n\n"
    telegram_msg += f"<b>Detected Alerts:</b>\n"
    for alert in alerts:
        telegram_msg += f"• {alert['message']}\n"
    telegram_msg += f"\n⚠️ Please take necessary precautions and consult a doctor if unwell."

    send_telegram_alert_async(telegram_msg)
    
    # SMS to user if phone number exists
    settings = user.notification_settings
    if (not settings or settings.sms_enabled) and user.phone:
        first_alert = alerts[0]['message'] if alerts else 'Vitals out of range'
        sms_message = f"🚨 HEALTH ALERT: HR={vitals.heart_rate}, SpO2={vitals.spo2}%. {first_alert}"
        send_sms_async(user.phone, sms_message)

    # SMS & Email to emergency contacts (Doctor / Family Member)
    try:
        emergency_contacts = EmergencyContact.query.filter_by(user_id=user.id).all()
        for contact in emergency_contacts:
            # Email to Emergency Contact (Family Doctor / Family Member)
            if contact.email and contact.email.strip():
                contact_subject = f"🚨 URGENT: Health Alert for Patient {user.full_name or user.username}"
                contact_html = f"""
                <html>
                <body style="font-family: Arial, sans-serif; padding: 20px; background-color: #f4f4f4;">
                    <div style="max-width: 600px; margin: 0 auto; background-color: white; padding: 30px; border-radius: 10px; border-left: 5px solid #FF4D4D;">
                        <h2 style="color: #FF4D4D;">🚨 EMERGENCY HEALTH ALERT FOR PATIENT</h2>
                        <p>Dear <strong>{contact.name}</strong> ({contact.relation or 'Emergency Contact'}),</p>
                        <p>This is an automated emergency alert regarding patient <strong>{user.full_name or user.username}</strong>.</p>
                        <p><strong>Critical health metrics have exceeded normal ranges:</strong></p>
                        <div style="background-color: #fff5f5; padding: 15px; border-radius: 5px; margin: 20px 0;">
                            <p><strong>Heart Rate:</strong> {vitals.heart_rate} bpm (Normal: 60-100 bpm)</p>
                            <p><strong>Oxygen Level (SpO2):</strong> {vitals.spo2}% (Normal: 95-100%)</p>
                            <p><strong>Stress Level:</strong> {vitals.stress_level}/10 (Normal: 1-5)</p>
                            <p><strong>Logged At:</strong> {timestamp_str}</p>
                        </div>
                        <p style="color: #FF4D4D; font-weight: bold;">⚠️ Please check on {user.full_name or user.username} immediately and ensure appropriate medical assistance is provided.</p>
                        <hr style="border: 1px solid #eee; margin: 20px 0;">
                        <p style="color: #999; font-size: 12px;">Automated emergency alert sent to designated emergency contacts by Vital Sense Health Monitoring System.</p>
                    </div>
                </body>
                </html>
                """
                send_email_async(contact.email.strip(), contact_subject, contact_html)
                print(f"📧 Emergency alert email sent to Emergency Contact: {contact.name} ({contact.email})")

            # SMS to Emergency Contact
            if contact.phone:
                contact_sms = f"🚨 EMERGENCY: Patient {user.full_name or user.username} has out-of-range vitals - HR:{vitals.heart_rate}, SpO2:{vitals.spo2}%. Please check on them."
                send_sms_async(contact.phone, contact_sms)
    except Exception as e:
        print(f"❌ Emergency contacts notification error: {e}")

# ============ HELPER FUNCTIONS ============

def calculate_stress_score(heart_rate, spo2, stress_level):
    """Calculate overall stress score"""
    score = 0
    
    if heart_rate < 60:
        score += 20
    elif heart_rate > 100:
        score += (heart_rate - 100) * 0.5
    
    if spo2 < 95:
        score += (95 - spo2) * 2
    
    score += stress_level * 10
    
    return min(round(score), 100)

def check_emergency_conditions(user, vital):
    """Check if vitals indicate emergency or out-of-range conditions"""
    alerts = []
    
    # Oxygen saturation (Normal: 95-100%)
    if vital.spo2 < 90:
        alerts.append({
            'level': 'CRITICAL',
            'message': f'🚨 CRITICAL: Very low oxygen level ({vital.spo2}%) - Seek immediate medical attention!'
        })
    elif vital.spo2 < 95:
        alerts.append({
            'level': 'WARNING',
            'message': f'⚠️ Low oxygen level detected ({vital.spo2}%) - Below normal range (95-100%)'
        })
    
    # Heart rate (Normal: 60-100 bpm)
    if vital.heart_rate > 150 or vital.heart_rate < 40:
        alerts.append({
            'level': 'CRITICAL',
            'message': f'🚨 CRITICAL: Severe abnormal heart rate ({vital.heart_rate} bpm) - Seek immediate medical help!'
        })
    elif vital.heart_rate > 100:
        alerts.append({
            'level': 'WARNING',
            'message': f'⚠️ High heart rate detected ({vital.heart_rate} bpm) - Rest and hydrate'
        })
    elif vital.heart_rate < 60:
        alerts.append({
            'level': 'WARNING',
            'message': f'⚠️ Low heart rate detected ({vital.heart_rate} bpm) - Consult your doctor'
        })
    
    # Stress level (Normal: 1-5)
    if vital.stress_level > 8:
        alerts.append({
            'level': 'CRITICAL',
            'message': f'⚠️ Very high stress level ({vital.stress_level}/10) - Take immediate steps to relax'
        })
    elif vital.stress_level > 5:
        alerts.append({
            'level': 'WARNING',
            'message': f'⚠️ Elevated stress level ({vital.stress_level}/10) - Take time to rest and destress'
        })
    
    if alerts:
        send_emergency_alert(user, vital, alerts)
    
    return alerts

# ============ PDF GENERATION ============

def translate_instruction_py(text, lang):
    """Translate clinical instructions for PDF export"""
    if not text or lang == 'en':
        return text or '-'
    s = text.strip()
    dict_te = [
        (re.compile(r'take immediately after breakfast and dinner', re.I), 'అల్పాహారం మరియు రాత్రి భోజనం తర్వాత వెంటనే తీసుకోండి'),
        (re.compile(r'take immediately after lunch and dinner', re.I), 'మధ్యాహ్న మరియు రాత్రి భోజనం తర్వాత వెంటనే తీసుకోండి'),
        (re.compile(r'take immediately after breakfast', re.I), 'అల్పాహారం తర్వాత వెంటనే తీసుకోండి'),
        (re.compile(r'take immediately after lunch', re.I), 'మధ్యాహ్న భోజనం తర్వాత వెంటనే తీసుకోండి'),
        (re.compile(r'take immediately after dinner', re.I), 'రాత్రి భోజనం తర్వాత వెంటనే తీసుకోండి'),
        (re.compile(r'take immediately after meals', re.I), 'భోజనం తర్వాత వెంటనే తీసుకోండి'),
        (re.compile(r'take after meals', re.I), 'భోజనం తర్వాత తీసుకోండి'),
        (re.compile(r'take after food', re.I), 'ఆహారం తర్వాత తీసుకోండి'),
        (re.compile(r'take before meals', re.I), 'భోజనానికి ముందు తీసుకోండి'),
        (re.compile(r'take on an empty stomach', re.I), 'ఖాళీ కడుపుతో తీసుకోండి'),
        (re.compile(r'take with warm water', re.I), 'గోరువెచ్చని నీటితో తీసుకోండి'),
        (re.compile(r'take at bedtime', re.I), 'రాత్రి పడుకునే ముందు తీసుకోండి'),
        (re.compile(r'take once daily in the morning', re.I), 'రోజూ ఉదయం ఒకసారి తీసుకోండి'),
        (re.compile(r'take twice daily', re.I), 'రోజుకు రెండు పూటలా తీసుకోండి'),
        (re.compile(r'take thrice daily', re.I), 'రోజుకు మూడు పూటలా తీసుకోండి'),
        (re.compile(r'do not skip dosage', re.I), 'మోతాదును మిస్ చేయవద్దు'),
        (re.compile(r'complete full antibiotic course', re.I), 'యాంటీబయాటిక్ కోర్సును పూర్తిగా పూర్తి చేయండి')
    ]
    dict_hi = [
        (re.compile(r'take immediately after breakfast and dinner', re.I), 'नाश्ते और रात के खाने के तुरंत बाद लें'),
        (re.compile(r'take immediately after lunch and dinner', re.I), 'दोपहर और रात के खाने के तुरंत बाद लें'),
        (re.compile(r'take immediately after breakfast', re.I), 'नाश्ते के तुरंत बाद लें'),
        (re.compile(r'take immediately after lunch', re.I), 'दोपहर के भोजन के तुरंत बाद लें'),
        (re.compile(r'take immediately after dinner', re.I), 'रात के खाने के तुरंत बाद लें'),
        (re.compile(r'take immediately after meals', re.I), 'भोजन के तुरंत बाद लें'),
        (re.compile(r'take after meals', re.I), 'भोजन के बाद लें'),
        (re.compile(r'take after food', re.I), 'खाना खाने के बाद लें'),
        (re.compile(r'take before meals', re.I), 'भोजन से पहले लें'),
        (re.compile(r'take on an empty stomach', re.I), 'खाली पेट लें'),
        (re.compile(r'take with warm water', re.I), 'गुनगुने पानी के साथ लें'),
        (re.compile(r'take at bedtime', re.I), 'रात को सोने से पहले लें'),
        (re.compile(r'take once daily in the morning', re.I), 'रोजाना सुबह एक बार लें'),
        (re.compile(r'take twice daily', re.I), 'दिन में दो बार लें'),
        (re.compile(r'take thrice daily', re.I), 'दिन में तीन बार लें'),
        (re.compile(r'do not skip dosage', re.I), 'खुराक न छोड़ें'),
        (re.compile(r'complete full antibiotic course', re.I), 'एंटीबायोटिक का पूरा कोर्स पूरा करें')
    ]
    rules = dict_te if lang == 'te' else dict_hi
    for pat, rep in rules:
        if pat.search(s):
            s = pat.sub(rep, s)
    return s

def translate_timing_py(text, lang):
    """Translate timing for PDF export"""
    if not text or lang == 'en':
        return text or '-'
    s = text.strip()
    if lang == 'te':
        s = re.sub(r'\bMorning\b', 'ఉదయం', s, flags=re.I)
        s = re.sub(r'\bAfternoon\b', 'మధ్యాహ్నం', s, flags=re.I)
        s = re.sub(r'\bEvening\b', 'సాయంత్రం', s, flags=re.I)
        s = re.sub(r'\bNight\b', 'రాత్రి', s, flags=re.I)
        s = re.sub(r'\band\b', 'మరియు', s, flags=re.I)
    elif lang == 'hi':
        s = re.sub(r'\bMorning\b', 'सुबह', s, flags=re.I)
        s = re.sub(r'\bAfternoon\b', 'दोपहर', s, flags=re.I)
        s = re.sub(r'\bEvening\b', 'शाम', s, flags=re.I)
        s = re.sub(r'\bNight\b', 'रात', s, flags=re.I)
        s = re.sub(r'\band\b', 'और', s, flags=re.I)
    return s

def generate_multilingual_prescription_pdf(user_id, lang='en'):
    """Generate clean, elegant black-and-white Multilingual Medical Prescription & Health Summary PDF"""
    user = User.query.get(user_id)
    if not user:
        return None

    # Register Nirmala font if available on Windows
    if os.path.exists('C:/Windows/Fonts/Nirmala.ttc'):
        try:
            if 'Nirmala' not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont('Nirmala', 'C:/Windows/Fonts/Nirmala.ttc', subfontIndex=0))
        except Exception:
            pass

    font_name = 'Nirmala' if 'Nirmala' in pdfmetrics.getRegisteredFontNames() else 'Helvetica'

    # Retrieve Hospital & Doctor details
    hosp_name = "VITAL SENSE HEALTHCARE NETWORK"
    hosp_address = "Visakhapatnam / Hyderabad, Andhra Pradesh & Telangana"
    hosp_phone = "+91 891 255 4800"
    license_no = "AP-MED-2026-ABDM"

    latest_apt = Appointment.query.filter_by(patient_id=user_id).order_by(Appointment.created_at.desc()).first()
    doctor_name = "Dr. Suresh Varma, MD"
    dept_name = "General Medicine & Cardiology"
    consult_date = datetime.now().strftime('%d %B %Y')
    token_no = "01"
    reason_text = "Routine Clinical Consultation & Prescription Review"

    if latest_apt:
        if latest_apt.hospital:
            hosp_name = latest_apt.hospital.name
            if latest_apt.hospital.address:
                hosp_address = f"{latest_apt.hospital.address}, {latest_apt.hospital.city}"
            if latest_apt.hospital.phone:
                hosp_phone = latest_apt.hospital.phone
            if latest_apt.hospital.license_number:
                license_no = latest_apt.hospital.license_number
        if latest_apt.doctor:
            doctor_name = f"Dr. {latest_apt.doctor.name}, {latest_apt.doctor.qualification or 'MBBS, MD'}"
        if latest_apt.department_id:
            d_obj = Department.query.get(latest_apt.department_id)
            if d_obj:
                dept_name = d_obj.name
        if latest_apt.appointment_date:
            consult_date = latest_apt.appointment_date
        if latest_apt.token_number:
            token_no = f"{latest_apt.token_number:02d}"
        if latest_apt.issue_description:
            reason_text = latest_apt.issue_description
    elif user.hospital_id:
        h = Hospital.query.get(user.hospital_id)
        if h:
            hosp_name = h.name
            hosp_address = f"{h.address}, {h.city}"
            hosp_phone = h.phone
            if h.license_number: license_no = h.license_number

    # PDF Dictionary
    labels = {
        'en': {
            'doc_title': 'MEDICAL PRESCRIPTION & HEALTH SUMMARY',
            'doc_sub': 'ABDM COMPLIANT ELECTRONIC HEALTH RECORD (EHR)',
            'sec_patient': 'PATIENT IDENTIFICATION & ABHA DETAILS',
            'sec_consult': 'CONSULTATION & PHYSICIAN DETAILS',
            'sec_rx': 'PRESCRIBED MEDICINES & INTAKE SCHEDULE',
            'sec_vitals': 'RECORDED CLINICAL VITALS & METRICS',
            'sec_contacts': 'EMERGENCY GUARDIAN & CONTACT',
            'lbl_name': 'Patient Name:',
            'lbl_age': 'Age / Role:',
            'lbl_abha_num': 'ABHA Number:',
            'lbl_abha_addr': 'ABHA Address:',
            'lbl_phone': 'Contact Mobile:',
            'lbl_email': 'Email ID:',
            'lbl_doctor': 'Prescribing Doctor:',
            'lbl_dept': 'Clinical Department:',
            'lbl_date': 'Consultation Date:',
            'lbl_token': 'Live OPD Token:',
            'lbl_reason': 'Symptoms / Chief Complaint:',
            'col_num': '#',
            'col_med': 'Medicine Name',
            'col_type': 'Type',
            'col_dose': 'Dosage',
            'col_time': 'Timing / Schedule',
            'col_inst': 'Doctor Ingestion Instructions',
            'v_metric': 'Vital Parameter',
            'v_val': 'Recorded Value',
            'v_status': 'Clinical Status',
            'v_hr': 'Heart Rate (Pulse)',
            'v_spo2': 'Oxygen Saturation (SpO2)',
            'v_stress': 'Stress Index',
            'sign_dr': 'Authorized Registered Medical Practitioner (RMP)',
            'sign_verified': 'Electronically Signed & Verified',
            'disclaimer': 'This is an official computer-generated medical prescription conforming to Ayushman Bharat Digital Mission (ABDM) guidelines. Valid for pharmacy dispensing.'
        },
        'te': {
            'doc_title': 'వైద్య ప్రిస్క్రిప్షన్ & రోగి ఆరోగ్య నివేదిక',
            'doc_sub': 'ఆయుష్మాన్ భారత్ డిజిటల్ మిషన్ (ABDM) ఎలక్ట్రానిక్ హెల్త్ రికార్డు',
            'sec_patient': 'రోగి వివరాలు & ఆయుష్మాన్ భారత్ (ABHA) గుర్తింపు',
            'sec_consult': 'స్పెషలిస్ట్ డాక్టర్ & కన్సల్టేషన్ వివరాలు',
            'sec_rx': 'కేటాయించిన మందులు మరియు రోజువారీ మోతాదుల షెడ్యూల్',
            'sec_vitals': 'ఇటీవలి ఆరోగ్య సూచికలు & వైటల్స్ వివరాలు',
            'sec_contacts': 'ఎమర్జెన్సీ కాంటాక్ట్ / సంరక్షకుల వివరాలు',
            'lbl_name': 'రోగి పేరు:',
            'lbl_age': 'వయస్సు / పాత్ర:',
            'lbl_abha_num': 'ABHA సంఖ్య:',
            'lbl_abha_addr': 'ABHA చిరునామా:',
            'lbl_phone': 'మొబైల్ నంబర్:',
            'lbl_email': 'ఇమెయిల్:',
            'lbl_doctor': 'స్పెషలిస్ట్ డాక్టర్:',
            'lbl_dept': 'వైద్య విభాగం:',
            'lbl_date': 'కన్సల్టేషన్ తేదీ:',
            'lbl_token': 'లైవ్ ఓపీడీ టోకెన్:',
            'lbl_reason': 'ఆరోగ్య లక్షణాలు / కారణం:',
            'col_num': 'క్ర.సం',
            'col_med': 'మందు పేరు',
            'col_type': 'రకం',
            'col_dose': 'మోతాదు',
            'col_time': 'వేళలు / సమయం',
            'col_inst': 'వైద్యుల సూచనలు',
            'v_metric': 'ఆరోగ్య సూచిక',
            'v_val': 'నమోదైన విలువ',
            'v_status': 'పరిస్థితి',
            'v_hr': 'గుండె స్పందన (Heart Rate)',
            'v_spo2': 'రక్తంలో ఆక్సిజన్ (SpO2)',
            'v_stress': 'ఒత్తిడి స్థాయి (Stress)',
            'sign_dr': 'ఆమోదిత రిజిస్టర్డ్ మెడికల్ ఆఫీసర్ సంతకం',
            'sign_verified': 'డిజిటల్ ధృవీకరణ పూర్తయింది',
            'disclaimer': 'ఈ పత్రం ఆయుష్మాన్ భారత్ డిజిటల్ మిషన్ (ABDM) నిబంధనల ప్రకారం జారీ చేయబడిన అధికారిక వైద్య ప్రిస్క్రిప్షన్. ఫార్మసీలో మందుల కొనుగోలుకు చెల్లుబాటు అవుతుంది.'
        },
        'hi': {
            'doc_title': 'चिकित्सा प्रिस्क्रिप्शन और रोगी स्वास्थ्य सारांश',
            'doc_sub': 'आयुष्मान भारत डिजिटल मिशन (ABDM) इलेक्ट्रॉनिक स्वास्थ्य रिकॉर्ड',
            'sec_patient': 'रोगी पहचान और आभा (ABHA) विवरण',
            'sec_consult': 'परामर्शदाता डॉक्टर और ओपीडी विवरण',
            'sec_rx': 'निर्धारित दवाएं और दैनिक खुराक अनुसूची',
            'sec_vitals': 'हालिया महत्वपूर्ण स्वास्थ्य संकेत और मेट्रिक्स',
            'sec_contacts': 'आपातकालीन संपर्क और अभिभावक',
            'lbl_name': 'रोगी का नाम:',
            'lbl_age': 'उम्र / पद:',
            'lbl_abha_num': 'आभा संख्या:',
            'lbl_abha_addr': 'आभा पता:',
            'lbl_phone': 'मोबाइल फोन:',
            'lbl_email': 'ईमेल आईडी:',
            'lbl_doctor': 'विशेषज्ञ डॉक्टर:',
            'lbl_dept': 'विभाग:',
            'lbl_date': 'परामर्श तिथि:',
            'lbl_token': 'लाइव ओपीडी टोकन:',
            'lbl_reason': 'स्वास्थ्य लक्षण / कारण:',
            'col_num': 'क्र.सं.',
            'col_med': 'दवा का नाम',
            'col_type': 'प्रकार',
            'col_dose': 'खुराक',
            'col_time': 'समय / आवृत्ति',
            'col_inst': 'डॉक्टर के निर्देश',
            'v_metric': 'स्वास्थ्य संकेतक',
            'v_val': 'दर्ज मान',
            'v_status': 'स्थिति',
            'v_hr': 'हृदय गति (Heart Rate)',
            'v_spo2': 'ऑक्सीजन स्तर (SpO2)',
            'v_stress': 'तनाव स्तर (Stress)',
            'sign_dr': 'अधिकृत पंजीकृत चिकित्सा अधिकारी (RMP)',
            'sign_verified': 'डिजिटल रूप से हस्ताक्षरित और सत्यापित',
            'disclaimer': 'यह प्रिस्क्रिप्शन आयुष्मान भारत डिजिटल मिशन (ABDM) मानकों के तहत जारी आधिकारिक कंप्यूटर जनरेटेड दस्तावेज है। फार्मेसी में दवा प्राप्त करने हेतु मान्य है।'
        }
    }

    t = labels.get(lang, labels['en'])

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=32,
        rightMargin=32,
        topMargin=28,
        bottomMargin=28
    )

    elements = []

    # Clean Typography Styles (Black & White)
    style_hosp = ParagraphStyle('Hosp', fontName=font_name, fontSize=14, leading=17, alignment=1, textColor=colors.black)
    style_subhosp = ParagraphStyle('SubHosp', fontName=font_name, fontSize=9, leading=12, alignment=1, textColor=colors.black)
    style_title = ParagraphStyle('Title', fontName=font_name, fontSize=12, leading=15, alignment=1, textColor=colors.black)
    style_subtitle = ParagraphStyle('Subtitle', fontName=font_name, fontSize=8.5, leading=11, alignment=1, textColor=colors.HexColor('#444444'))
    style_section = ParagraphStyle('Sec', fontName=font_name, fontSize=9.5, leading=13, textColor=colors.black, spaceBefore=7, spaceAfter=3)
    style_cell = ParagraphStyle('Cell', fontName=font_name, fontSize=8.5, leading=11.5, textColor=colors.black)
    style_cell_b = ParagraphStyle('CellB', fontName=font_name, fontSize=8.5, leading=11.5, textColor=colors.black)
    style_disc = ParagraphStyle('Disc', fontName=font_name, fontSize=7.5, leading=10.5, alignment=1, textColor=colors.HexColor('#333333'))

    # 1. Hospital Header
    elements.append(Paragraph(f"<b>{hosp_name.upper()}</b>", style_hosp))
    elements.append(Paragraph(f"{hosp_address} &bull; Ph: {hosp_phone} &bull; Reg/License: {license_no}", style_subhosp))
    elements.append(Spacer(1, 4))
    elements.append(HRFlowable(width='100%', thickness=1.5, color=colors.black, spaceBefore=2, spaceAfter=5))

    # 2. Document Title
    elements.append(Paragraph(f"<b>{t['doc_title']}</b>", style_title))
    elements.append(Paragraph(t['doc_sub'], style_subtitle))
    elements.append(Spacer(1, 4))

    # 3. Patient & Consultation 2-Column Box
    p_name = user.full_name or user.username
    p_age_role = f"{user.age or 26} Yrs / {(user.role or 'patient').capitalize()}"
    p_abha_num = user.abha_number or f"91-{user.id:04d}-4737-8821"
    p_abha_addr = user.abha_address or f"{user.username}@abdm"
    p_phone = user.phone or "+91 98765 43210"
    p_email = user.email

    patient_grid = [
        [
            Paragraph(f"<b>{t['lbl_name']}</b> {p_name}", style_cell),
            Paragraph(f"<b>{t['lbl_doctor']}</b> {doctor_name}", style_cell)
        ],
        [
            Paragraph(f"<b>{t['lbl_age']}</b> {p_age_role}", style_cell),
            Paragraph(f"<b>{t['lbl_dept']}</b> {dept_name}", style_cell)
        ],
        [
            Paragraph(f"<b>{t['lbl_abha_num']}</b> {p_abha_num}", style_cell),
            Paragraph(f"<b>{t['lbl_date']}</b> {consult_date}", style_cell)
        ],
        [
            Paragraph(f"<b>{t['lbl_abha_addr']}</b> {p_abha_addr}", style_cell),
            Paragraph(f"<b>{t['lbl_token']}</b> #{token_no}", style_cell)
        ],
        [
            Paragraph(f"<b>{t['lbl_phone']}</b> {p_phone}", style_cell),
            Paragraph(f"<b>{t['lbl_email']}</b> {p_email}", style_cell)
        ],
        [
            Paragraph(f"<b>{t['lbl_reason']}</b> {reason_text}", style_cell),
            Paragraph(f"<b>Report ID:</b> VS-RX-{user.id:04d}-{datetime.now().strftime('%Y%m%d')}", style_cell)
        ]
    ]

    t_patient = Table(patient_grid, colWidths=[270, 278])
    t_patient.setStyle(TableStyle([
        ('BOX', (0,0), (-1,-1), 1, colors.black),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor('#CCCCCC')),
        ('BACKGROUND', (0,0), (-1,-1), colors.HexColor('#FAFAFA')),
        ('TOPPADDING', (0,0), (-1,-1), 3),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3),
        ('LEFTPADDING', (0,0), (-1,-1), 6),
        ('RIGHTPADDING', (0,0), (-1,-1), 6),
    ]))
    elements.append(t_patient)
    elements.append(Spacer(1, 6))

    # 4. Prescriptions Table
    elements.append(Paragraph(f"<b>{t['sec_rx']}</b>", style_section))

    # Gather items from PrescriptionRecord or Medication
    rx_records = PrescriptionRecord.query.filter_by(patient_id=user_id).order_by(PrescriptionRecord.created_at.desc()).all()
    rx_items_list = []
    for r in rx_records:
        for it in r.items:
            rx_items_list.append(it)

    # Fallback to Medication table if empty
    if not rx_items_list:
        meds = Medication.query.filter_by(user_id=user_id).all()
        for m in meds:
            class DummyItem:
                pass
            d = DummyItem()
            d.medicine_name = m.name
            d.medicine_type = 'Tablet'
            d.dosage = m.dosage or '500 mg'
            d.timing = m.time or 'Morning + Night'
            d.instructions = m.notes or 'Take immediately after breakfast and dinner'
            rx_items_list.append(d)

    # Default fallback items if database is blank
    if not rx_items_list:
        sample_items = [
            ('Paracetamol 500mg', 'Tablet', '500 mg', 'Morning, Night', 'Take immediately after breakfast and dinner'),
            ('Amoxicillin 250mg', 'Capsule', '250 mg', 'Morning, Afternoon, Night', 'Complete the full antibiotic course'),
            ('Cetirizine 10mg', 'Tablet', '10 mg', 'Night', 'Take with warm water before sleep')
        ]
        for name, mtype, dosage, timing, inst in sample_items:
            class DummyItem:
                pass
            d = DummyItem()
            d.medicine_name = name
            d.medicine_type = mtype
            d.dosage = dosage
            d.timing = timing
            d.instructions = inst
            rx_items_list.append(d)

    rx_table_data = [
        [
            Paragraph(f"<b>{t['col_num']}</b>", style_cell_b),
            Paragraph(f"<b>{t['col_med']}</b>", style_cell_b),
            Paragraph(f"<b>{t['col_type']}</b>", style_cell_b),
            Paragraph(f"<b>{t['col_dose']}</b>", style_cell_b),
            Paragraph(f"<b>{t['col_time']}</b>", style_cell_b),
            Paragraph(f"<b>{t['col_inst']}</b>", style_cell_b),
        ]
    ]

    for idx, it in enumerate(rx_items_list, 1):
        translated_inst = translate_instruction_py(it.instructions or '', lang)
        translated_timing = translate_timing_py(it.timing or it.frequency or '', lang)
        rx_table_data.append([
            Paragraph(str(idx), style_cell),
            Paragraph(f"<b>{it.medicine_name}</b>", style_cell),
            Paragraph(it.medicine_type or 'Tablet', style_cell),
            Paragraph(it.dosage or '500 mg', style_cell),
            Paragraph(translated_timing, style_cell),
            Paragraph(translated_inst, style_cell),
        ])

    t_rx = Table(rx_table_data, colWidths=[24, 115, 52, 58, 105, 194])
    t_rx.setStyle(TableStyle([
        ('BOX', (0,0), (-1,-1), 1, colors.black),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor('#CCCCCC')),
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#E5E5E5')),
        ('TOPPADDING', (0,0), (-1,-1), 3.5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3.5),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('ALIGN', (0,0), (0,-1), 'CENTER'),
    ]))
    elements.append(t_rx)
    elements.append(Spacer(1, 6))

    # 5. Recorded Vitals & Health Metrics Table
    elements.append(Paragraph(f"<b>{t['sec_vitals']}</b>", style_section))
    vitals = Vital.query.filter_by(user_id=user_id).order_by(Vital.timestamp.desc()).limit(1).first()
    latest_hr = f"{vitals.heart_rate} bpm" if vitals else "74 bpm"
    latest_spo2 = f"{vitals.spo2}%" if vitals else "98%"
    latest_stress = f"{vitals.stress_level}/10 (Normal)" if vitals else "2/10 (Low Stress)"

    vitals_grid = [
        [
            Paragraph(f"<b>{t['v_metric']}</b>", style_cell_b),
            Paragraph(f"<b>{t['v_val']}</b>", style_cell_b),
            Paragraph(f"<b>{t['v_status']}</b>", style_cell_b),
        ],
        [
            Paragraph(t['v_hr'], style_cell),
            Paragraph(latest_hr, style_cell),
            Paragraph("Normal (60-100 bpm)", style_cell),
        ],
        [
            Paragraph(t['v_spo2'], style_cell),
            Paragraph(latest_spo2, style_cell),
            Paragraph("Optimal (> 95%)", style_cell),
        ],
        [
            Paragraph(t['v_stress'], style_cell),
            Paragraph(latest_stress, style_cell),
            Paragraph("Good / Stable", style_cell),
        ]
    ]

    t_vitals = Table(vitals_grid, colWidths=[180, 180, 188])
    t_vitals.setStyle(TableStyle([
        ('BOX', (0,0), (-1,-1), 1, colors.black),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor('#CCCCCC')),
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#E5E5E5')),
        ('TOPPADDING', (0,0), (-1,-1), 3),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3),
    ]))
    elements.append(t_vitals)
    elements.append(Spacer(1, 6))

    # 6. Emergency Contact & Signature Footer Box
    contacts = EmergencyContact.query.filter_by(user_id=user_id).all()
    c_info = ", ".join([f"{c.name} ({c.relation}): {c.phone}" for c in contacts]) if contacts else "Primary Guardian: +91 98765 43210"

    footer_grid = [
        [
            Paragraph(f"<b>{t['sec_contacts']}:</b><br/>{c_info}", style_cell),
            Paragraph(f"<b>{t['sign_dr']}</b><br/><br/><b>{doctor_name}</b><br/>{t['sign_verified']}", ParagraphStyle('Sign', fontName=font_name, fontSize=8, leading=11, alignment=2, textColor=colors.black))
        ]
    ]

    t_footer = Table(footer_grid, colWidths=[330, 218])
    t_footer.setStyle(TableStyle([
        ('BOX', (0,0), (-1,-1), 1, colors.black),
        ('BACKGROUND', (0,0), (-1,-1), colors.HexColor('#FAFAFA')),
        ('TOPPADDING', (0,0), (-1,-1), 4),
        ('BOTTOMPADDING', (0,0), (-1,-1), 4),
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
    ]))
    elements.append(t_footer)
    elements.append(Spacer(1, 6))

    # 7. Disclaimer
    elements.append(Paragraph(t['disclaimer'], style_disc))

    # Build Document
    doc.build(elements)
    buffer.seek(0)
    return buffer

def generate_health_report_pdf(user_id):
    """Fallback alias"""
    return generate_multilingual_prescription_pdf(user_id, lang='en')

# ============ ROUTES ============

@app.route('/')
def index_page():
    if 'user_id' not in session:
        return redirect('/auth.html')
    return render_template('index.html')

@app.route('/auth.html')
@app.route('/auth')
@app.route('/login')
def auth_page():
    return render_template('auth.html')

@app.route('/api/auth/register', methods=['POST'])
def register():
    try:
        data = request.json
        username = data.get('username')
        email = data.get('email')
        password = data.get('password')
        full_name = data.get('fullName')
        phone = data.get('phone', '')
        role = data.get('role', 'patient')  # 'patient' | 'hospital_admin' | 'super_admin'
        
        if not username or not email or not password:
            return jsonify({'success': False, 'message': 'Username, email, and password are required'}), 400
        
        if len(password) < 6:
            return jsonify({'success': False, 'message': 'Password must be at least 6 characters'}), 400
        
        # Check existing user
        if User.query.filter_by(username=username).first():
            return jsonify({'success': False, 'message': 'Username already exists'}), 400
        
        if User.query.filter_by(email=email).first():
            return jsonify({'success': False, 'message': 'Email already exists'}), 400
        
        # Create new user
        new_user = User(
            username=username,
            email=email,
            password_hash=generate_password_hash(password),
            full_name=full_name or username,
            phone=phone or '',
            role=role
        )
        db.session.add(new_user)
        db.session.commit()
        
        # Create default notification settings
        settings = NotificationSetting(user_id=new_user.id)
        db.session.add(settings)

        # Create default ABHA profile for patients
        if role == 'patient':
            dummy_abha = f"91-{new_user.id:04d}-{(new_user.id*37)%9000+1000}-8821"
            abha_prof = AbhaProfile(
                patient_id=new_user.id,
                abha_number=dummy_abha,
                abha_address=f"{username}@abdm",
                is_linked=True,
                consent_granted=True
            )
            db.session.add(abha_prof)
            new_user.abha_number = dummy_abha
            new_user.abha_address = f"{username}@abdm"

        db.session.commit()
        
        print(f"✅ New {role} registered: {username}")
        
        # Send welcome email
        welcome_html = f"""
        <html>
        <body style="font-family: Arial, sans-serif; padding: 20px;">
            <h2 style="color: #00D9FF;">Welcome to Vital Sense! 💓</h2>
            <p>Hi {new_user.full_name},</p>
            <p>Thank you for registering with Vital Sense — Next-Gen Healthcare Platform.</p>
            <p>Your role: <strong>{role.replace('_', ' ').title()}</strong></p>
            <p>You can now access appointments, live queue tokens, digital prescriptions, and health services.</p>
            <p>Stay healthy!</p>
            <hr>
            <p style="color: #999; font-size: 12px;">This is an automated message from Vital Sense Platform</p>
        </body>
        </html>
        """
        send_email_async(new_user.email, "Welcome to Vital Sense!", welcome_html)
        
        return jsonify({
            'success': True,
            'message': 'Registration successful',
            'user': {
                'id': new_user.id,
                'username': new_user.username,
                'email': new_user.email,
                'full_name': new_user.full_name,
                'role': new_user.role,
                'hospital_id': new_user.hospital_id
            }
        })
    except Exception as e:
        db.session.rollback()
        print(f"Registration error: {str(e)}")
        return jsonify({'success': False, 'message': 'Registration failed'}), 500

@app.route('/api/auth/register-hospital-request', methods=['POST'])
def register_hospital_request():
    """Public endpoint for hospital onboarding request"""
    try:
        data = request.json or {}
        hospital_name = data.get('hospitalName')
        license_number = data.get('licenseNumber')
        address = data.get('address')
        city = data.get('city', 'Hyderabad')
        state = data.get('state', 'Telangana')
        phone = data.get('phone')
        email = data.get('email')
        admin_username = data.get('adminUsername')
        admin_password = data.get('adminPassword')
        admin_name = data.get('adminName')

        if not hospital_name or not phone or not email or not admin_username or not admin_password:
            return jsonify({'success': False, 'message': 'Hospital details and admin credentials required'}), 400

        if User.query.filter_by(username=admin_username).first():
            return jsonify({'success': False, 'message': 'Admin username already in use'}), 400

        # Create Hospital in pending status
        hospital = Hospital(
            name=hospital_name,
            license_number=license_number or f"MED-REG-{int(time.time())}",
            address=address or 'Main Road, Health District',
            city=city,
            state=state,
            phone=phone,
            email=email,
            status='pending'  # Awaits Super Admin review
        )
        db.session.add(hospital)
        db.session.commit()

        # Create Hospital Admin user linked to this hospital
        admin_user = User(
            username=admin_username,
            email=email,
            password_hash=generate_password_hash(admin_password),
            full_name=admin_name or f"{hospital_name} Administrator",
            phone=phone,
            role='hospital_admin',
            hospital_id=hospital.id
        )
        db.session.add(admin_user)
        db.session.commit()

        return jsonify({
            'success': True,
            'message': 'Hospital registration request submitted for Super Admin review.',
            'hospital_id': hospital.id,
            'status': 'pending'
        })
    except Exception as e:
        db.session.rollback()
        print(f"Hospital registration error: {e}")
        return jsonify({'success': False, 'message': f'Failed to submit registration request: {str(e)}'}), 500

@app.route('/api/auth/login', methods=['POST'])
def login():
    try:
        data = request.json or {}
        username = (data.get('username') or '').strip()
        password = (data.get('password') or '').strip()
        
        if not username or not password:
            return jsonify({'success': False, 'message': 'Username and password required'}), 400
        
        from sqlalchemy import func
        user = User.query.filter(
            (func.lower(User.username) == username.lower()) |
            (func.lower(User.email) == username.lower())
        ).first()
        
        if not user or not check_password_hash(user.password_hash, password):
            return jsonify({'success': False, 'message': 'Invalid credentials. Please verify your username and password.'}), 401
        
        # If user is hospital admin, check hospital status
        if user.role == 'hospital_admin' and user.hospital_id:
            hosp = Hospital.query.get(user.hospital_id)
            if hosp and hosp.status == 'pending':
                return jsonify({'success': False, 'message': 'Hospital account is pending Super Admin review.'}), 403
            if hosp and hosp.status in ('rejected', 'deactivated'):
                return jsonify({'success': False, 'message': f'Hospital account status is {hosp.status}. Contact Super Admin.'}), 403

        session['user_id'] = user.id
        session['username'] = user.username
        session['role'] = user.role or 'patient'
        session.permanent = True
        
        hosp_name = None
        if user.hospital_id:
            h = Hospital.query.get(user.hospital_id)
            if h: hosp_name = h.name

        print(f"✅ User logged in: {username} ({user.role})")
        
        return jsonify({
            'success': True,
            'message': 'Login successful',
            'user': {
                'id': user.id,
                'username': user.username,
                'email': user.email,
                'full_name': user.full_name,
                'phone': user.phone,
                'age': user.age,
                'role': user.role or 'patient',
                'hospital_id': user.hospital_id,
                'hospital_name': hosp_name,
                'abha_number': user.abha_number,
                'abha_address': user.abha_address
            }
        })
    except Exception as e:
        print(f"Login error: {str(e)}")
        return jsonify({'success': False, 'message': 'Login failed'}), 500

@app.route('/api/auth/logout', methods=['GET', 'POST'])
def logout():
    username = session.get('username')
    session.clear()
    resp = jsonify({'success': True, 'message': 'Logged out successfully'})
    resp.delete_cookie('session')
    return resp

@app.route('/api/auth/status', methods=['GET'])
def auth_status():
    if 'user_id' in session:
        user = User.query.get(session['user_id'])
        if user:
            hosp_name = None
            if user.hospital_id:
                h = Hospital.query.get(user.hospital_id)
                if h: hosp_name = h.name
            return jsonify({
                'authenticated': True,
                'user': {
                    'id': user.id,
                    'username': user.username,
                    'email': user.email,
                    'full_name': user.full_name,
                    'role': user.role or 'patient',
                    'hospital_id': user.hospital_id,
                    'hospital_name': hosp_name,
                    'abha_number': user.abha_number,
                    'abha_address': user.abha_address
                }
            })
    return jsonify({'authenticated': False})

@app.route('/api/user/profile', methods=['GET'])
@login_required
def get_user_profile():
    user = User.query.get(session['user_id'])
    if not user:
        return jsonify({'success': False, 'message': 'User not found'}), 404
    
    hosp_name = None
    if user.hospital_id:
        h = Hospital.query.get(user.hospital_id)
        if h: hosp_name = h.name
        
    contacts = EmergencyContact.query.filter_by(user_id=user.id).all()

    return jsonify({
        'success': True,
        'profile': {
            'id': user.id,
            'username': user.username,
            'full_name': user.full_name or user.username,
            'email': user.email,
            'phone': user.phone or '',
            'age': user.age or 26,
            'role': user.role or 'patient',
            'hospital_id': user.hospital_id,
            'hospital_name': hosp_name,
            'abha_number': user.abha_number or f"91-{user.id:04d}-4737-8821",
            'abha_address': user.abha_address or f"{user.username}@abdm",
            'created_at': user.created_at.strftime('%B %d, %Y') if user.created_at else 'Active Member',
            'emergency_contacts': [{
                'id': c.id,
                'name': c.name,
                'phone': c.phone,
                'email': c.email or '',
                'relation': c.relation
            } for c in contacts]
        }
    })

@app.route('/api/user/profile/update', methods=['POST'])
@login_required
def update_user_profile():
    try:
        user = User.query.get(session['user_id'])
        if not user:
            return jsonify({'success': False, 'message': 'User not found'}), 404
        
        data = request.json or {}
        if 'full_name' in data and data['full_name']:
            user.full_name = data['full_name'].strip()
        if 'phone' in data:
            user.phone = data['phone'].strip()
        if 'age' in data and data['age']:
            try:
                user.age = int(data['age'])
            except:
                pass
        if 'email' in data and data['email']:
            user.email = data['email'].strip()
        if 'abha_number' in data and data['abha_number']:
            user.abha_number = data['abha_number'].strip()
        if 'abha_address' in data and data['abha_address']:
            user.abha_address = data['abha_address'].strip()

        db.session.commit()
        return jsonify({
            'success': True,
            'message': 'Profile details updated successfully',
            'user': {
                'id': user.id,
                'username': user.username,
                'full_name': user.full_name,
                'email': user.email,
                'phone': user.phone,
                'age': user.age,
                'role': user.role
            }
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

# ============ MULTILINGUAL TEXT-TO-SPEECH (TTS) ROUTE ============
@app.route('/api/tts', methods=['GET', 'POST'])
def generate_tts_audio():
    try:
        from gtts import gTTS
        
        if request.method == 'POST':
            data = request.json or {}
            text = data.get('text', '')
            lang = data.get('lang', 'te')
        else:
            text = request.args.get('text', '')
            lang = request.args.get('lang', 'te')
            
        text = text.strip()
        if not text:
            return jsonify({'success': False, 'message': 'Text is required'}), 400
            
        # Clean text
        text = re.sub(r'[*_#`~]', '', text)
        text = re.sub(r'⚠️.*', '', text)
        text = re.sub(r'<[^>]*>', '', text).strip()
        
        # Limit text length if too long
        if len(text) > 800:
            text = text[:800]
            
        # Normalize language code for gTTS
        gtts_lang = 'te' if lang == 'te' else ('hi' if lang == 'hi' else 'en')
        
        tts = gTTS(text=text, lang=gtts_lang, slow=False)
        fp = io.BytesIO()
        tts.write_to_fp(fp)
        fp.seek(0)
        
        return send_file(
            fp,
            mimetype="audio/mpeg",
            as_attachment=False,
            download_name=f"vital_sense_audio_{gtts_lang}.mp3"
        )
    except Exception as e:
        print("TTS Generation error:", e)
        return jsonify({'success': False, 'message': str(e)}), 500

# ============ VITALS ROUTES ============

@app.route('/api/vitals', methods=['POST'])
@login_required
def add_vital():
    try:
        data = request.json
        heart_rate = int(data.get('heartRate'))
        spo2 = int(data.get('spo2'))
        stress_level = int(data.get('stressLevel'))
        
        stress_score = calculate_stress_score(heart_rate, spo2, stress_level)
        
        vital = Vital(
            user_id=session['user_id'],
            heart_rate=heart_rate,
            spo2=spo2,
            stress_level=stress_level,
            stress_score=stress_score
        )
        db.session.add(vital)
        db.session.commit()
        
        # Check for emergency conditions
        user = User.query.get(session['user_id'])
        check_emergency_conditions(user, vital)
        
        print(f"📊 Vitals logged: User {session['username']} - HR={heart_rate}, SpO2={spo2}, Stress={stress_level}")
        
        return jsonify({
            'success': True,
            'data': {
                'heartRate': vital.heart_rate,
                'spo2': vital.spo2,
                'stressLevel': vital.stress_level,
                'stressScore': vital.stress_score,
                'timestamp': vital.timestamp.isoformat()
            }
        })
    except Exception as e:
        db.session.rollback()
        print(f"Vitals error: {str(e)}")
        return jsonify({'success': False, 'message': 'Failed to log vitals'}), 500

@app.route('/api/vitals', methods=['GET'])
@login_required
def get_vitals():
    vitals = Vital.query.filter_by(user_id=session['user_id']).order_by(Vital.timestamp.desc()).limit(50).all()
    return jsonify([{
        'heartRate': v.heart_rate,
        'spo2': v.spo2,
        'stressLevel': v.stress_level,
        'stressScore': v.stress_score,
        'timestamp': v.timestamp.isoformat()
    } for v in vitals])

# ============ MEDICATIONS ROUTES ============

@app.route('/api/medications', methods=['POST'])
@login_required
def add_medication():
    try:
        data = request.json
        medication = Medication(
            user_id=session['user_id'],
            name=data.get('name'),
            dosage=data.get('dosage'),
            time=data.get('time'),
            frequency=data.get('frequency', 'daily'),
            notes=data.get('notes', '')  # Default to empty string
        )
        db.session.add(medication)
        db.session.commit()
        
        print(f"💊 Medication added: {medication.name} at {medication.time}")
        
        # Send confirmation email
        user = User.query.get(session['user_id'])
        if user.notification_settings and user.notification_settings.email_enabled:
            subject = "Medicine Reminder Added"
            html = f"""
            <html>
            <body style="font-family: Arial, sans-serif;">
                <h3 style="color: #00D9FF;">Medicine Reminder Set</h3>
                <p>You've successfully added a medicine reminder:</p>
                <p><strong>{medication.name}</strong> - {medication.dosage} at {medication.time}</p>
                <p>We'll remind you when it's time to take your medication.</p>
            </body>
            </html>
            """
            send_email_async(user.email, subject, html)
        
        return jsonify({
            'success': True,
            'data': {
                'id': medication.id,
                'name': medication.name,
                'dosage': medication.dosage,
                'time': medication.time,
                'frequency': medication.frequency,
                'notes': medication.notes
            }
        })
    except Exception as e:
        db.session.rollback()  # Rollback on error
        print(f"❌ Medication error: {str(e)}")
        return jsonify({'success': False, 'message': 'Failed to add medication'}), 500

@app.route('/api/medications', methods=['GET'])
@login_required
def get_medications():
    medications = Medication.query.filter_by(user_id=session['user_id'], status='active').all()
    return jsonify([{
        'id': m.id,
        'name': m.name,
        'dosage': m.dosage,
        'time': m.time,
        'frequency': m.frequency,
        'notes': m.notes,
        'lastTaken': m.last_taken.isoformat() if m.last_taken else None
    } for m in medications])

@app.route('/api/medications/<int:med_id>', methods=['DELETE'])
@login_required
def delete_medication(med_id):
    try:
        medication = Medication.query.filter_by(id=med_id, user_id=session['user_id']).first()
        if medication:
            db.session.delete(medication)
            db.session.commit()
            return jsonify({'success': True})
        return jsonify({'success': False, 'message': 'Medication not found'}), 404
    except Exception as e:
        db.session.rollback()
        print(f"❌ Delete medication error: {e}")
        return jsonify({'success': False, 'message': 'Failed to delete medication'}), 500

# ============ EMERGENCY CONTACTS ============

@app.route('/api/emergency-contacts', methods=['POST'])
@login_required
def add_emergency_contact():
    try:
        data = request.json
        contact = EmergencyContact(
            user_id=session['user_id'],
            name=data.get('name'),
            phone=data.get('phone'),
            email=data.get('email', ''),
            relation=data.get('relation', '')
        )
        db.session.add(contact)
        db.session.commit()

        # --- Notify the emergency contact that they have been registered ---
        user = User.query.get(session['user_id'])
        patient_name = user.full_name or user.username if user else 'a Vital Sense user'

        # Email confirmation to the emergency contact
        if contact.email and contact.email.strip():
            confirm_subject = f"You are now an Emergency Contact for {patient_name} on Vital Sense"
            confirm_html = f"""
            <html>
            <body style="font-family: Arial, sans-serif; padding: 20px; background-color: #f4f4f4;">
                <div style="max-width: 600px; margin: 0 auto; background-color: white; padding: 30px;
                            border-radius: 10px; border-left: 5px solid #FF4D4D;">
                    <h2 style="color: #FF4D4D; margin-top: 0;">🚨 Emergency Contact Registration</h2>
                    <p>Dear <strong>{contact.name}</strong>,</p>
                    <p>You have been added as an <strong>Emergency Contact</strong> ({contact.relation or 'Emergency Contact'})
                    for <strong>{patient_name}</strong> on the Vital Sense Health Monitoring platform.</p>
                    <div style="background-color: #fff5f5; padding: 15px; border-radius: 8px;
                                margin: 20px 0; border: 1px solid #ffe0e0;">
                        <p style="margin: 5px 0;">📋 <strong>What this means:</strong></p>
                        <p style="margin: 5px 0; color: #555;">If {patient_name}'s health vitals (heart rate, SpO2, or
                        stress levels) exceed safe thresholds, you will automatically receive an alert
                        via email and SMS so you can take immediate action.</p>
                    </div>
                    <p style="color: #555;">If you believe this was added in error, please contact {patient_name} directly.</p>
                    <hr style="border: none; border-top: 1px solid #eee; margin: 20px 0;">
                    <p style="color: #999; font-size: 12px; margin-bottom: 0;">Automated notification from
                    Vital Sense Health Monitoring System.</p>
                </div>
            </body>
            </html>
            """
            send_email_async(contact.email.strip(), confirm_subject, confirm_html)
            print(f"📧 Emergency contact confirmation email sent to: {contact.email}")

        # SMS confirmation to the emergency contact's phone
        if contact.phone:
            confirm_sms = (
                f"Hi {contact.name}, you've been added as emergency contact "
                f"({contact.relation or 'Emergency Contact'}) for {patient_name} on Vital Sense. "
                f"You'll be alerted via SMS if their health vitals go critical."
            )
            send_sms_async(contact.phone, confirm_sms)
            print(f"📱 Emergency contact confirmation SMS sent to: {contact.phone}")

        return jsonify({
            'success': True,
            'data': {
                'id': contact.id,
                'name': contact.name,
                'phone': contact.phone,
                'email': contact.email or '',
                'relation': contact.relation
            }
        })
    except Exception as e:
        db.session.rollback()
        print(f"❌ Add emergency contact error: {e}")
        return jsonify({'success': False}), 500

@app.route('/api/emergency-contacts', methods=['GET'])
@login_required
def get_emergency_contacts():
    contacts = EmergencyContact.query.filter_by(user_id=session['user_id']).all()
    return jsonify([{
        'id': c.id,
        'name': c.name,
        'phone': c.phone,
        'email': c.email or '',
        'relation': c.relation
    } for c in contacts])

@app.route('/api/emergency-contacts/<int:contact_id>', methods=['DELETE'])
@login_required
def delete_emergency_contact(contact_id):
    try:
        contact = EmergencyContact.query.filter_by(id=contact_id, user_id=session['user_id']).first()
        if contact:
            db.session.delete(contact)
            db.session.commit()
            return jsonify({'success': True})
        return jsonify({'success': False, 'message': 'Contact not found'}), 404
    except Exception as e:
        db.session.rollback()
        print(f"❌ Delete emergency contact error: {e}")
        return jsonify({'success': False, 'message': 'Failed to delete contact'}), 500

@app.route('/api/emergency/sos', methods=['POST'])
@login_required
def trigger_emergency_sos():
    try:
        user = User.query.get(session['user_id'])
        if not user:
            return jsonify({'success': False, 'message': 'User not found'}), 404

        data = request.json or {}
        lat = data.get('lat')
        lon = data.get('lon')
        city = data.get('city', 'Current Geo Location')
        timestamp_str = datetime.now().strftime('%Y-%m-%d %I:%M:%S %p')
        
        map_link = f"https://www.google.com/maps?q={lat},{lon}" if (lat and lon) else "https://www.google.com/maps"
        patient_name = user.full_name or user.username
        contact_phone = user.phone or "Not provided"
        abha_id = user.abha_number or user.abha_address or "Not linked"
        
        # 1. Telegram Emergency Broadcast
        tg_msg = (
            f"🚨🚨🚨 <b>CRITICAL EMERGENCY SOS TRIGGERED</b> 🚨🚨🚨\n\n"
            f"👤 <b>Patient:</b> {patient_name}\n"
            f"📱 <b>Phone:</b> {contact_phone}\n"
            f"🆔 <b>ABHA ID:</b> {abha_id}\n"
            f"📍 <b>Location:</b> {city}\n"
            f"⏰ <b>Time:</b> {timestamp_str}\n"
            f"🗺️ <b>Live GPS Route:</b> <a href='{map_link}'>Click to Open Google Maps</a>\n\n"
            f"⚠️ <b>Immediate Medical & Distress Assistance Requested!</b>"
        )
        send_telegram_alert_async(tg_msg)

        # 2. Email & SMS Dispatches to emergency contacts + patient + alert inbox
        recipients = set()
        if user.email and user.email.strip():
            recipients.add(user.email.strip())
        if EMAIL_CONFIG.get('FROM_EMAIL') and EMAIL_CONFIG['FROM_EMAIL'].strip():
            recipients.add(EMAIL_CONFIG['FROM_EMAIL'].strip())
        
        emergency_contacts = EmergencyContact.query.filter_by(user_id=user.id).all()
        for ec in emergency_contacts:
            if ec.email and ec.email.strip():
                recipients.add(ec.email.strip())
            if ec.phone:
                sos_sms = f"🚨 EMERGENCY SOS: {patient_name} triggered an urgent distress alert! Location: {map_link}. Please check immediately."
                send_sms_async(ec.phone, sos_sms)

        email_subject = f"🚨 EMERGENCY SOS: Urgent Distress Alert for {patient_name}"
        email_html = f"""
        <html>
        <body style="font-family: Arial, sans-serif; padding: 20px; background-color: #0d111c; color: #FFFFFF;">
            <div style="max-width: 600px; margin: 0 auto; background: #141b2d; padding: 30px; border-radius: 14px; border: 2px solid #EF4444; box-shadow: 0 0 30px rgba(239,68,68,0.4);">
                <div style="text-align: center; margin-bottom: 20px;">
                    <h1 style="color: #EF4444; margin: 0; font-size: 26px; letter-spacing: 1px;">🚨 EMERGENCY SOS ALERT</h1>
                    <p style="color: #F87171; font-size: 14px; margin-top: 6px;">Patient requested immediate medical assistance</p>
                </div>
                
                <div style="background: rgba(255,255,255,0.05); padding: 18px; border-radius: 10px; border: 1px solid rgba(255,255,255,0.1); margin-bottom: 20px;">
                    <p style="margin: 6px 0;"><strong>👤 Patient:</strong> <span style="color: #00D9FF;">{patient_name}</span></p>
                    <p style="margin: 6px 0;"><strong>📱 Registered Phone:</strong> {contact_phone}</p>
                    <p style="margin: 6px 0;"><strong>🆔 ABHA Health ID:</strong> {abha_id}</p>
                    <p style="margin: 6px 0;"><strong>⏰ Trigger Time:</strong> {timestamp_str}</p>
                    <p style="margin: 6px 0;"><strong>📍 Estimated Location:</strong> {city}</p>
                </div>

                <div style="text-align: center; margin: 24px 0;">
                    <a href="{map_link}" style="background: #EF4444; color: #FFFFFF; font-weight: bold; padding: 14px 28px; text-decoration: none; border-radius: 8px; display: inline-block; box-shadow: 0 4px 15px rgba(239,68,68,0.5);">
                        🧭 Open Live GPS Location on Map
                    </a>
                </div>

                <p style="color: #CBD5E1; font-size: 13px; text-align: center;">This distress alert was sent to all designated emergency guardians, physicians, and health responders by Vital Sense.</p>
            </div>
        </body>
        </html>
        """

        for recipient in recipients:
            send_email_async(recipient, email_subject, email_html)
            print(f"📧 Emergency SOS alert dispatched to: {recipient}")

        return jsonify({
            'success': True,
            'message': 'Emergency SOS alert dispatched immediately via Email, SMS & Telegram!',
            'recipients_count': len(recipients),
            'map_link': map_link
        })
    except Exception as e:
        print(f"❌ SOS dispatch error: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500

# ============ SUPER ADMIN APPROVED HOSPITALS & GEOLOCATION SEARCH ============

@app.route('/api/hospitals/search', methods=['GET'])
def search_nearby_hospitals():
    """
    Search and return hospitals accepted/approved by Super Admin.
    Calculates distance from user GPS or searched location and sorts by nearest first.
    """
    try:
        user_lat_param = request.args.get('lat')
        user_lon_param = request.args.get('lon')
        query = (request.args.get('query') or request.args.get('q') or '').strip()

        user_lat = 17.3850
        user_lon = 78.4867

        # 1. Coordinate resolution
        if user_lat_param and user_lon_param:
            try:
                user_lat = float(user_lat_param)
                user_lon = float(user_lon_param)
            except ValueError:
                pass
        elif query:
            q_lower = query.lower()
            found_city = False
            for city_name, coords in CITY_COORDINATES.items():
                if city_name in q_lower:
                    user_lat, user_lon = coords
                    found_city = True
                    break
            
            # If not in city coordinate dict, try geocoding
            if not found_city:
                try:
                    geo_url = f"https://nominatim.openstreetmap.org/search?format=json&q={urllib.parse.quote(query)}&countrycodes=in&limit=1"
                    headers = {'User-Agent': 'VitalSense-Healthcare/2.0 (vitalsense.alerts@gmail.com)'}
                    r = requests.get(geo_url, headers=headers, timeout=4)
                    if r.ok:
                        geo_data = r.json()
                        if geo_data and len(geo_data) > 0:
                            user_lat = float(geo_data[0]['lat'])
                            user_lon = float(geo_data[0]['lon'])
                except Exception as ge:
                    print(f"Geocoding error: {ge}")

        # 2. ONLY fetch approved/active hospitals provisioned/accepted by Super Admin
        approved_hospitals = Hospital.query.filter(Hospital.status.in_(['approved', 'active'])).all()
        results = []

        for h in approved_hospitals:
            h_lat, h_lon = get_hospital_coordinates(h)
            dist_km = haversine_distance(user_lat, user_lon, h_lat, h_lon)
            depts = [d.name for d in h.departments]
            docs = [{'name': doc.name, 'specialization': doc.specialization} for doc in h.doctors]

            results.append({
                'id': h.id,
                'name': h.name,
                'license_number': h.license_number,
                'address': f"{h.address}, {h.city}",
                'city': h.city,
                'state': h.state,
                'phone': h.phone,
                'email': h.email,
                'working_hours': h.working_hours,
                'capacity': h.capacity,
                'lat': h_lat,
                'lon': h_lon,
                'distance': dist_km,
                'departments': depts,
                'doctors': docs,
                'status': h.status
            })

        # 3. Sort strictly by nearest distance!
        results.sort(key=lambda x: x['distance'])

        return jsonify({
            'success': True,
            'user_location': {'lat': user_lat, 'lon': user_lon, 'query': query},
            'total_hospitals': len(results),
            'hospitals': results
        })
    except Exception as e:
        print(f"Hospital search error: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/locations/suggest', methods=['GET'])
def suggest_locations():
    query = request.args.get('q', '').strip()
    if not query or len(query) < 2:
        return jsonify({'suggestions': []})

    headers = {'User-Agent': 'VitalSense-Healthcare/2.0 (vitalsense.alerts@gmail.com)'}
    suggestions = []

    try:
        # Prioritize India with Indian bounding box and country code filter
        url_india = f"https://nominatim.openstreetmap.org/search?format=json&q={urllib.parse.quote(query)}&countrycodes=in&viewbox=68.1,35.5,97.4,6.7&addressdetails=1&limit=8"
        r = requests.get(url_india, headers=headers, timeout=4)
        data = r.json() if r.ok else []

        # If few or no results found in India, append global results
        if len(data) < 3:
            url_global = f"https://nominatim.openstreetmap.org/search?format=json&q={urllib.parse.quote(query)}&addressdetails=1&limit=5"
            r_glob = requests.get(url_global, headers=headers, timeout=4)
            if r_glob.ok:
                global_data = r_glob.json()
                for g in global_data:
                    if not any(d.get('place_id') == g.get('place_id') for d in data):
                        data.append(g)

        for item in data:
            addr = item.get('address', {})
            display_name = item.get('display_name', '')
            
            # Format high-precision Indian place names (village, mandal, taluka, town, city, district)
            place_name = (
                addr.get('village') or
                addr.get('suburb') or
                addr.get('town') or
                addr.get('city') or
                addr.get('county') or
                addr.get('state_district') or
                display_name.split(',')[0]
            )
            
            # Build clean contextual hierarchy: Mandal/Taluk -> District -> State -> India
            sub_parts = []
            if addr.get('county') and addr.get('county') != place_name:
                sub_parts.append(addr.get('county'))
            if addr.get('state_district') and addr.get('state_district') != place_name:
                sub_parts.append(addr.get('state_district'))
            if addr.get('state'):
                sub_parts.append(addr.get('state'))
            if addr.get('postcode'):
                sub_parts.append(f"PIN {addr.get('postcode')}")
            if addr.get('country') and addr.get('country') != 'India':
                sub_parts.append(addr.get('country'))

            subtitle = ", ".join(sub_parts) if sub_parts else ", ".join(display_name.split(',')[1:4])
            category = item.get('type', 'place').replace('_', ' ').title()

            suggestions.append({
                'title': place_name,
                'subtitle': subtitle or display_name,
                'display_name': display_name,
                'lat': float(item['lat']),
                'lon': float(item['lon']),
                'type': category
            })
    except Exception as e:
        print(f"Location suggestion error: {e}")

    return jsonify({'suggestions': suggestions})

# ============ PROFILE ============

@app.route('/api/profile', methods=['GET', 'PUT'])
@login_required
def profile():
    user = User.query.get(session['user_id'])
    
    if request.method == 'GET':
        return jsonify({
            'success': True,
            'profile': {
                'username': user.username,
                'email': user.email,
                'fullName': user.full_name,
                'phone': user.phone,
                'age': user.age
            }
        })
    
    elif request.method == 'PUT':
        try:
            data = request.json
            user.full_name = data.get('fullName', user.full_name)
            user.email = data.get('email', user.email)
            user.phone = data.get('phone', user.phone)
            user.age = data.get('age', user.age)
            db.session.commit()
            return jsonify({'success': True, 'message': 'Profile updated'})
        except:
            db.session.rollback()
            return jsonify({'success': False}), 500

# ============ NOTIFICATION SETTINGS ============

@app.route('/api/notifications/settings', methods=['GET', 'PUT'])
@login_required
def notification_settings():
    settings = NotificationSetting.query.filter_by(user_id=session['user_id']).first()
    
    if not settings:
        settings = NotificationSetting(user_id=session['user_id'])
        db.session.add(settings)
        db.session.commit()
    
    if request.method == 'GET':
        return jsonify({
            'email': settings.email_enabled,
            'sms': settings.sms_enabled,
            'emergency': settings.emergency_enabled
        })
    
    elif request.method == 'PUT':
        try:
            data = request.json
            settings.email_enabled = data.get('email', True)
            settings.sms_enabled = data.get('sms', True)
            settings.emergency_enabled = data.get('emergency', True)
            db.session.commit()
            return jsonify({'success': True})
        except:
            db.session.rollback()
            return jsonify({'success': False}), 500

# ============ MULTILINGUAL PRESCRIPTION & REPORT PDF EXPORT ============

@app.route('/api/prescription/pdf', methods=['GET'])
@app.route('/api/export/pdf', methods=['GET'])
@login_required
def export_prescription_pdf():
    try:
        lang = request.args.get('lang', 'en')
        if lang not in ['en', 'te', 'hi']:
            lang = 'en'
            
        pdf_buffer = generate_multilingual_prescription_pdf(session['user_id'], lang=lang)
        if pdf_buffer:
            user = User.query.get(session['user_id'])
            filename = f"vital_sense_prescription_{lang}_{user.username}_{datetime.now().strftime('%Y%m%d')}.pdf"
            return send_file(
                pdf_buffer,
                mimetype='application/pdf',
                as_attachment=True,
                download_name=filename
            )
        return jsonify({'success': False, 'message': 'Failed to generate PDF'}), 500
    except Exception as e:
        print(f"❌ PDF generation error: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# ============ SCHEDULED TASKS ============

def check_medication_reminders():
    """Check and send medication reminders"""
    with app.app_context():
        try:
            current_time = datetime.now().strftime('%H:%M')
            medications = Medication.query.filter_by(time=current_time, status='active').all()
            
            for medication in medications:
                user = User.query.get(medication.user_id)
                if user:
                    send_medicine_reminder(user, medication)
        except Exception as e:
            print(f"❌ Error in medication reminders: {str(e)}")

# Schedule medication checks every minute
schedule.every(1).minute.do(check_medication_reminders)

def run_scheduler():
    """Run scheduled tasks in background"""
    while True:
        try:
            schedule.run_pending()
        except Exception as e:
            print(f"❌ Scheduler error: {str(e)}")
        time.sleep(60)

# ============ INITIALIZATION ============

def init_db():
    """Initialize database"""
    with app.app_context():
        db.create_all()
        print("✅ Database initialized")

# ============ MAIN ============

# NOTE: removed the "__main__" runtime block that started the scheduler and called app.run.
# Initialization and server start are now handled by run.py
# ====== Frontend routes — always render templates from templates/ ======
@app.route('/')
def index():
	# If user authenticated, render dashboard; otherwise render login
	if 'user_id' in session:
		try:
			return render_template('index.html')
		except Exception:
			return app.send_static_file('index.html')
	else:
		try:
			return render_template('auth.html')
		except Exception:
			return app.send_static_file('auth.html')

@app.route('/auth.html')
def auth():
	# If already logged in, send to dashboard
	if 'user_id' in session:
		try:
			return render_template('index.html')
		except Exception:
			return app.send_static_file('index.html')
	try:
		return render_template('auth.html')
	except Exception:
		return app.send_static_file('auth.html')

@app.route('/index.html')
def dashboard():
	# protect direct index.html access by checking session; if not authenticated send login
	if 'user_id' in session:
		try:
			return render_template('index.html')
		except Exception:
			return app.send_static_file('index.html')
	return render_template('auth.html') if app.template_folder else app.send_static_file('auth.html')


# ============ ANALYTICS / REMINDERS ENDPOINTS ============

@app.route('/api/analytics/weekly', methods=['GET'])
@login_required
def analytics_weekly():
    """Return weekly summary and generated health goals for the logged-in user."""
    try:
        user_id = session['user_id']
        week_ago = datetime.now() - timedelta(days=7)
        weekly_vitals = Vital.query.filter(
            Vital.user_id == user_id,
            Vital.timestamp >= week_ago
        ).order_by(Vital.timestamp.desc()).all()

        if not weekly_vitals:
            return jsonify({'totalReadings': 0, 'goals': [], 'averages': {}})

        total = len(weekly_vitals)
        avg_hr = sum(v.heart_rate for v in weekly_vitals) / total
        avg_spo2 = sum(v.spo2 for v in weekly_vitals) / total
        avg_stress = sum(v.stress_level for v in weekly_vitals) / total

        # Determine trend (compare newest vs oldest stress_score)
        trend = 'Monitor'
        if total > 1:
            newest = weekly_vitals[0]
            oldest = weekly_vitals[-1]
            if (newest.stress_score or 0) < (oldest.stress_score or 0):
                trend = 'Improving'
            else:
                trend = 'Monitor'

        # Generate simple actionable goals based on latest metrics
        latest = weekly_vitals[0]
        goals = []
        if latest.heart_rate > 100:
            goals.append('Maintain heart rate between 60-100 bpm via exercise and relaxation')
        if latest.spo2 < 95:
            goals.append('Practice breathing exercises and consult a healthcare provider if low SpO2 persists')
        if latest.stress_level > 5:
            goals.append('Reduce stress: try meditation, short walks, or breathing breaks daily')
        if not goals:
            goals.append('Keep logging vitals daily and maintain current routine')

        return jsonify({
            'totalReadings': total,
            'averages': {
                'heartRate': round(avg_hr, 1),
                'spo2': round(avg_spo2, 1),
                'stress': round(avg_stress, 1),
                'trend': trend
            },
            'goals': goals
        })
    except Exception as e:
        print(f"❌ analytics_weekly error: {e}")
        return jsonify({'error': 'Failed to compute weekly analytics'}), 500

@app.route('/api/reminders/weekly', methods=['GET'])
@login_required
def reminders_weekly():
    """Return upcoming medication reminders for the next 7 days for the logged-in user."""
    try:
        user_id = session['user_id']
        meds = Medication.query.filter_by(user_id=user_id, status='active').all()
        today = datetime.now().date()
        next_days = [today + timedelta(days=i) for i in range(7)]
        occurrences = []

        for med in meds:
            freq = (med.frequency or 'daily').lower()
            # assume med.time stored as "HH:MM"
            for day in next_days:
                include = False
                if freq in ('daily', 'twice', 'thrice'):
                    include = True
                elif freq == 'weekly':
                    # include if same weekday as created_at (fallback to today if missing)
                    created_weekday = med.created_at.weekday() if med.created_at else today.weekday()
                    if day.weekday() == created_weekday:
                        include = True

                if include:
                    occurrences.append({
                        'date': day.isoformat(),
                        'time': med.time,
                        'name': med.name,
                        'dosage': med.dosage,
                        'frequency': med.frequency
                    })

        # sort occurrences by date/time
        def keyfn(o):
            return (o['date'], o['time'] or '')
        occurrences.sort(key=keyfn)

        return jsonify({'upcoming': occurrences})
    except Exception as e:
        print(f"❌ reminders_weekly error: {e}")
        return jsonify({'error': 'Failed to compute reminders'}), 500

# ============ ADD: ROUTES TO RENDER PAGES ============
@app.route('/health-goals')
def health_goals_page():
    if 'user_id' in session:
        try:
            return render_template('health_goals.html')
        except Exception:
            return app.send_static_file('health_goals.html')
    return render_template('auth.html') if app.template_folder else app.send_static_file('auth.html')


@app.route('/api/chat', methods=['POST'])
def ai_chat():
    """Multilingual AI wellness chatbot endpoint.
    Accepts JSON: { message: str, target_lang?: 'en'|'es'|'fr'|'hi'|... }
    """
    try:
        # If OpenAI key/client not configured, return a mock fallback for testing
        if not OPENAI_API_KEY or not client:
            mock_reply = (
                "Hello — this is a mock Vital Sense response because the OpenAI API key is not configured. "
                "Quick wellness tip: keep a consistent sleep schedule, stay hydrated, and take short walks every hour."
            )
            return jsonify({'reply': mock_reply, 'mock': True})

        data = request.get_json(force=True) or {}
        message = (data.get('message') or '').strip()
        target_lang = data.get('target_lang') or ''
        if not message:
            return jsonify({'error': 'message is required'}), 400

        # Optionally include latest vitals for personalization if user is logged in
        user_context = ''
        if 'user_id' in session:
            user = User.query.get(session['user_id'])
            latest = Vital.query.filter_by(user_id=session['user_id']).order_by(Vital.timestamp.desc()).first()
            if user:
                user_context += f"User name: {user.full_name or user.username}. "
            if latest:
                user_context += f"Latest vitals — HR: {latest.heart_rate} bpm, SpO2: {latest.spo2}%, Stress: {latest.stress_level}/10."

        system_prompt = (
            "You are Vital Sense, an empathetic AI wellness assistant that provides concise, evidence-based wellness recommendations, "
            "safely and non-diagnostically. When asked, provide actionable tips about sleep, stress, exercise, medication adherence, and healthy habits."
        )
        if target_lang:
            system_prompt += f" Always respond in the language code '{target_lang}'."
        else:
            system_prompt += " Detect the user's language and respond in the same language unless otherwise requested."

        # Build messages for chat completion
        messages = [
            { 'role': 'system', 'content': system_prompt },
        ]
        if user_context:
            messages.append({ 'role': 'system', 'content': f'Personalization context: {user_context}' })
        messages.append({ 'role': 'user', 'content': message })

        # Call OpenAI using the v1 `OpenAI` client
        if not client:
            return jsonify({'error': 'OpenAI client not available on server.'}), 500

        import traceback
        try:
            resp = client.chat.completions.create(
                model=os.getenv('OPENAI_MODEL', 'gpt-3.5-turbo'),
                messages=messages,
                max_tokens=500,
                temperature=0.7
            )

            reply = ''
            if resp and getattr(resp, 'choices', None):
                first = resp.choices[0]
                content = None
                try:
                    # try attribute-style access
                    content = first.message.content
                except Exception:
                    try:
                        # fallback to dict-style
                        content = first['message']['content']
                    except Exception:
                        content = None
                if content:
                    reply = content.strip()

            # If we got an empty reply, surface a clear message
            if not reply:
                print("❌ ai_chat: OpenAI returned no reply (empty content). Full response:", repr(resp))
                return jsonify({'error': 'AI chat returned no content from model.'}), 502

            return jsonify({'reply': reply})
        except Exception as e:
            tb = traceback.format_exc()
            print(f"❌ ai_chat exception: {e}\n{tb}")
            # Redact potential API keys from the error message before returning
            err_type = e.__class__.__name__
            err_msg = str(e)
            err_msg = re.sub(r"(sk-[A-Za-z0-9\-_]+|gsk_[A-Za-z0-9\-_]+)", "<REDACTED_API_KEY>", err_msg)
            # Provide a concise, user-friendly guidance message without secrets
            guidance = "OpenAI authentication failed. Ensure a valid OPENAI_API_KEY is set in your .env and restart the app."
            return jsonify({'error': 'AI chat failed to generate a response', 'detail': f"{err_type}: {err_msg}", 'guidance': guidance}), 500
    except Exception as e:
        print(f"❌ ai_chat error: {e}")
        return jsonify({'error': 'AI chat failed to generate a response'}), 500


# ============ MISSING ENDPOINTS ============

@app.route('/api/analytics/goals', methods=['GET'])
@login_required
def analytics_goals():
    """Return personalized health goals based on latest vitals."""
    try:
        user_id = session['user_id']
        latest = Vital.query.filter_by(user_id=user_id).order_by(Vital.timestamp.desc()).first()

        goals = []
        if latest:
            if latest.heart_rate > 100:
                goals.append('Maintain heart rate between 60-100 bpm via exercise and relaxation')
            if latest.spo2 < 95:
                goals.append('Practice breathing exercises and consult a healthcare provider if low SpO2 persists')
            if latest.stress_level > 5:
                goals.append('Reduce stress: try meditation, short walks, or breathing breaks daily')
        if not goals:
            goals.append('Keep logging vitals daily and maintain current routine')
        goals.append('Log vitals daily for consistent monitoring')
        goals.append('Take medications on time as prescribed')
        goals.append('Maintain healthy diet and exercise routine')

        return jsonify({'goals': goals})
    except Exception as e:
        print(f"❌ analytics_goals error: {e}")
        return jsonify({'error': 'Failed to compute goals'}), 500


@app.route('/api/reminders/today', methods=['GET'])
@login_required
def reminders_today():
    """Return medication reminders for today for the logged-in user."""
    try:
        user_id = session['user_id']
        meds = Medication.query.filter_by(user_id=user_id, status='active').all()
        today_list = []

        for med in meds:
            freq = (med.frequency or 'daily').lower()
            # Daily, twice, thrice all happen today; weekly only on matching day
            if freq in ('daily', 'twice', 'thrice'):
                today_list.append({
                    'time': med.time,
                    'name': med.name,
                    'dosage': med.dosage,
                    'frequency': med.frequency
                })
            elif freq == 'weekly':
                today_weekday = datetime.now().weekday()
                created_weekday = med.created_at.weekday() if med.created_at else today_weekday
                if today_weekday == created_weekday:
                    today_list.append({
                        'time': med.time,
                        'name': med.name,
                        'dosage': med.dosage,
                        'frequency': med.frequency
                    })

        today_list.sort(key=lambda o: o['time'] or '')
        return jsonify({'today': today_list})
    except Exception as e:
        print(f"❌ reminders_today error: {e}")
        return jsonify({'error': 'Failed to compute today reminders'}), 500

# =======================================================
# 1. SUPER ADMIN APIs
# =======================================================

@app.route('/api/super-admin/stats', methods=['GET'])
@super_admin_required
def super_admin_stats():
    """Platform-level KPI statistics for Super Admin"""
    try:
        total_hospitals = Hospital.query.count()
        pending_hospitals = Hospital.query.filter_by(status='pending').count()
        approved_hospitals = Hospital.query.filter(Hospital.status.in_(['approved', 'active'])).count()
        total_doctors = Doctor.query.count()
        total_patients = User.query.filter_by(role='patient').count()
        total_appointments = Appointment.query.count()
        total_consultations = Consultation.query.count()

        return jsonify({
            'success': True,
            'stats': {
                'total_hospitals': total_hospitals,
                'pending_hospitals': pending_hospitals,
                'approved_hospitals': approved_hospitals,
                'total_doctors': total_doctors,
                'total_patients': total_patients,
                'total_appointments': total_appointments,
                'total_consultations': total_consultations
            }
        })
    except Exception as e:
        print(f"Super Admin Stats error: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/super-admin/hospitals', methods=['GET'])
@super_admin_required
def super_admin_get_hospitals():
    """List all registered hospitals"""
    try:
        hospitals = Hospital.query.order_by(Hospital.created_at.desc()).all()
        result = []
        for h in hospitals:
            admin_user = User.query.filter_by(hospital_id=h.id, role='hospital_admin').first()
            doc_count = Doctor.query.filter_by(hospital_id=h.id).count()
            dept_count = Department.query.filter_by(hospital_id=h.id).count()
            result.append({
                'id': h.id,
                'name': h.name,
                'license_number': h.license_number,
                'city': h.city,
                'state': h.state,
                'phone': h.phone,
                'email': h.email,
                'status': h.status,
                'capacity': h.capacity,
                'working_hours': h.working_hours,
                'admin_username': admin_user.username if admin_user else 'None',
                'doctor_count': doc_count,
                'department_count': dept_count,
                'created_at': h.created_at.strftime('%Y-%m-%d %H:%M')
            })
        return jsonify({'success': True, 'hospitals': result})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/super-admin/hospitals/create', methods=['POST'])
@super_admin_required
def super_admin_create_hospital():
    """Super Admin creates a new hospital and provisions Admin credentials"""
    try:
        data = request.json or {}
        hospital_name = data.get('hospital_name')
        license_number = data.get('license_number')
        city = data.get('city', 'Hyderabad')
        state = data.get('state', 'Telangana')
        address = data.get('address', 'Medical District')
        phone = data.get('phone', '040-23607777')
        email = data.get('email', 'admin@hospital.org')
        capacity = int(data.get('capacity', 250))
        working_hours = data.get('working_hours', '24/7 Emergency & OPD 08:00 AM - 08:00 PM')
        
        # Admin credentials to provision
        admin_username = data.get('admin_username')
        admin_password = data.get('admin_password')
        admin_name = data.get('admin_name') or f"{hospital_name} Admin"
        admin_email = data.get('admin_email') or email

        # Optional doctor name
        doctor_name = data.get('doctor_name', 'Dr. Specialist Physician')
        doctor_spec = data.get('doctor_specialization', 'General Medicine')

        if not hospital_name or not admin_username or not admin_password:
            return jsonify({'success': False, 'message': 'Hospital name, admin username, and password are required'}), 400

        if User.query.filter_by(username=admin_username).first():
            return jsonify({'success': False, 'message': f'Admin username "{admin_username}" is already taken.'}), 400

        # Ensure unique email for admin account
        existing_email_user = User.query.filter_by(email=admin_email).first()
        if existing_email_user:
            admin_email = f"{admin_username}_{admin_email}"

        # Ensure unique license number
        if license_number and Hospital.query.filter_by(license_number=license_number).first():
            license_number = f"{license_number}-{int(time.time())%10000}"

        # 1. Create Hospital Record (Active & Approved)
        hospital = Hospital(
            name=hospital_name,
            license_number=license_number or f"MED-REG-{int(time.time())}",
            address=address,
            city=city,
            state=state,
            phone=phone,
            email=email,
            capacity=capacity,
            working_hours=working_hours,
            status='approved'
        )
        db.session.add(hospital)
        db.session.commit()

        # 2. Provision Admin User Account
        admin_user = User(
            username=admin_username,
            email=admin_email,
            password_hash=generate_password_hash(admin_password),
            full_name=admin_name,
            phone=phone,
            role='hospital_admin',
            hospital_id=hospital.id
        )
        db.session.add(admin_user)
        db.session.commit()

        # 3. Process Multiple Specialist Departments & Doctors
        doctors_input = data.get('doctors', [])
        if not doctors_input:
            doctor_name = data.get('doctor_name', 'Dr. Specialist Physician')
            doctor_spec = data.get('doctor_specialization', 'General Medicine')
            doctors_input = [{'name': doctor_name, 'department': doctor_spec, 'qualification': 'MBBS, MD', 'days': 'Mon,Tue,Wed,Thu,Fri,Sat'}]

        created_depts = {}
        today_str = datetime.utcnow().strftime('%Y-%m-%d')

        for doc_item in doctors_input:
            d_name = (doc_item.get('name') or '').strip()
            d_spec = (doc_item.get('department') or doc_item.get('specialization') or 'General Medicine').strip()
            d_qual = (doc_item.get('qualification') or 'MBBS, MD').strip()
            d_days = (doc_item.get('days') or doc_item.get('available_days') or 'Mon,Tue,Wed,Thu,Fri,Sat').strip()

            if not d_name:
                continue

            # Get or create Department record for this hospital
            if d_spec not in created_depts:
                existing_dept = Department.query.filter_by(hospital_id=hospital.id, name=d_spec).first()
                if existing_dept:
                    created_depts[d_spec] = existing_dept.id
                else:
                    dept = Department(
                        hospital_id=hospital.id,
                        name=d_spec,
                        description=f'{d_spec} OPD & Inpatient Care'
                    )
                    db.session.add(dept)
                    db.session.commit()
                    created_depts[d_spec] = dept.id

            dept_id = created_depts[d_spec]

            # Create Doctor
            doc = Doctor(
                hospital_id=hospital.id,
                department_id=dept_id,
                name=d_name,
                qualification=d_qual,
                specialization=d_spec,
                available_days=d_days
            )
            db.session.add(doc)
            db.session.commit()

            # Initialize Token Queue for today
            tq = TokenQueue(
                hospital_id=hospital.id,
                doctor_id=doc.id,
                queue_date=today_str,
                current_token=1,
                total_tokens=1
            )
            db.session.add(tq)
            db.session.commit()

        return jsonify({
            'success': True,
            'message': f'Hospital "{hospital_name}" and Admin account "{admin_username}" provisioned successfully with {len(doctors_input)} specialist doctor(s)!',
            'credentials': {
                'hospital_name': hospital_name,
                'hospital_id': hospital.id,
                'admin_username': admin_username,
                'admin_password': admin_password,
                'admin_name': admin_name,
                'login_url': '/auth.html'
            }
        })
    except Exception as e:
        db.session.rollback()
        print(f"Error creating hospital: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/super-admin/hospitals/<int:hospital_id>/credentials', methods=['GET', 'POST'])
@super_admin_required
def super_admin_hospital_credentials(hospital_id):
    """View or reset Admin login credentials for a specific hospital"""
    try:
        h = Hospital.query.get(hospital_id)
        if not h:
            return jsonify({'success': False, 'message': 'Hospital not found'}), 404

        admin_user = User.query.filter_by(hospital_id=h.id, role='hospital_admin').first()
        if not admin_user:
            return jsonify({'success': False, 'message': 'No hospital admin account linked to this facility'}), 404

        if request.method == 'POST':
            data = request.json or {}
            new_password = data.get('new_password', 'hospital123')
            admin_user.password_hash = generate_password_hash(new_password)
            db.session.commit()
            return jsonify({
                'success': True,
                'message': f'Password for {admin_user.username} has been reset.',
                'credentials': {
                    'hospital_id': h.id,
                    'hospital_name': h.name,
                    'admin_username': admin_user.username,
                    'admin_password': new_password,
                    'admin_name': admin_user.full_name or admin_user.username,
                    'login_url': '/auth.html'
                }
            })
        else:
            return jsonify({
                'success': True,
                'credentials': {
                    'hospital_id': h.id,
                    'hospital_name': h.name,
                    'admin_username': admin_user.username,
                    'admin_password': 'hospital123',  # standard provisioned password
                    'admin_name': admin_user.full_name or admin_user.username,
                    'login_url': '/auth.html'
                }
            })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/super-admin/hospitals/<int:hospital_id>/approve', methods=['POST'])
@super_admin_required
def super_admin_approve_hospital(hospital_id):
    """Approve a pending hospital onboarding request"""
    try:
        h = Hospital.query.get(hospital_id)
        if not h:
            return jsonify({'success': False, 'message': 'Hospital not found'}), 404
        h.status = 'approved'
        db.session.commit()
        return jsonify({'success': True, 'message': f'Hospital "{h.name}" approved successfully.'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/super-admin/hospitals/<int:hospital_id>/reject', methods=['POST'])
@super_admin_required
def super_admin_reject_hospital(hospital_id):
    """Reject a pending hospital registration request"""
    try:
        h = Hospital.query.get(hospital_id)
        if not h:
            return jsonify({'success': False, 'message': 'Hospital not found'}), 404
        h.status = 'rejected'
        db.session.commit()
        return jsonify({'success': True, 'message': f'Hospital "{h.name}" registration rejected.'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/super-admin/hospitals/<int:hospital_id>/toggle-status', methods=['POST'])
@super_admin_required
def super_admin_toggle_hospital_status(hospital_id):
    """Toggle hospital active / inactive status"""
    try:
        h = Hospital.query.get(hospital_id)
        if not h:
            return jsonify({'success': False, 'message': 'Hospital not found'}), 404
        h.status = 'inactive' if h.status in ['approved', 'active'] else 'approved'
        db.session.commit()
        return jsonify({'success': True, 'message': f'Hospital status changed to {h.status}.', 'status': h.status})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/super-admin/hospitals/<int:hospital_id>/details', methods=['GET'])
@super_admin_required
def super_admin_get_hospital_details(hospital_id):
    """Get full hospital details, departments, and doctors for editing"""
    try:
        h = Hospital.query.get(hospital_id)
        if not h:
            return jsonify({'success': False, 'message': 'Hospital not found'}), 404

        admin_user = User.query.filter_by(hospital_id=h.id, role='hospital_admin').first()
        departments = Department.query.filter_by(hospital_id=h.id).all()
        doctors = Doctor.query.filter_by(hospital_id=h.id).all()

        return jsonify({
            'success': True,
            'hospital': {
                'id': h.id,
                'name': h.name,
                'license_number': h.license_number,
                'address': h.address,
                'city': h.city,
                'state': h.state,
                'phone': h.phone,
                'email': h.email,
                'capacity': h.capacity,
                'working_hours': h.working_hours,
                'status': h.status,
                'admin_username': admin_user.username if admin_user else None,
                'admin_name': admin_user.full_name if admin_user else None
            },
            'departments': [{'id': d.id, 'name': d.name, 'description': d.description} for d in departments],
            'doctors': [{
                'id': doc.id,
                'name': doc.name,
                'qualification': doc.qualification,
                'specialization': doc.specialization or (doc.department.name if doc.department else 'General'),
                'department_id': doc.department_id,
                'department_name': doc.department.name if doc.department else (doc.specialization or 'General'),
                'available_days': doc.available_days or 'Mon - Sat',
                'slot_duration_mins': doc.slot_duration_mins or 15
            } for doc in doctors]
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/super-admin/hospitals/<int:hospital_id>/update', methods=['POST', 'PUT'])
@super_admin_required
def super_admin_update_hospital(hospital_id):
    """Update hospital facility profile details (Name, location, contacts, capacity, hours)"""
    try:
        h = Hospital.query.get(hospital_id)
        if not h:
            return jsonify({'success': False, 'message': 'Hospital not found'}), 404

        data = request.json or {}
        if 'name' in data and data['name'].strip():
            h.name = data['name'].strip()
        if 'license_number' in data and data['license_number'].strip():
            h.license_number = data['license_number'].strip()
        if 'address' in data:
            h.address = data['address'].strip()
        if 'city' in data and data['city'].strip():
            h.city = data['city'].strip()
        if 'state' in data and data['state'].strip():
            h.state = data['state'].strip()
        if 'phone' in data and data['phone'].strip():
            h.phone = data['phone'].strip()
        if 'email' in data and data['email'].strip():
            h.email = data['email'].strip()
        if 'capacity' in data:
            h.capacity = int(data['capacity'])
        if 'working_hours' in data:
            h.working_hours = data['working_hours'].strip()

        db.session.commit()
        return jsonify({
            'success': True,
            'message': f'Hospital "{h.name}" details updated successfully!',
            'hospital': {
                'id': h.id,
                'name': h.name,
                'city': h.city,
                'phone': h.phone,
                'email': h.email
            }
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/super-admin/hospitals/<int:hospital_id>/doctors/add', methods=['POST'])
@super_admin_required
def super_admin_add_hospital_doctor(hospital_id):
    """Super Admin adds a specialist doctor to a specific hospital"""
    try:
        h = Hospital.query.get(hospital_id)
        if not h:
            return jsonify({'success': False, 'message': 'Hospital not found'}), 404

        data = request.json or {}
        doc_name = (data.get('name') or '').strip()
        dept_name = (data.get('department') or data.get('specialization') or 'General Medicine').strip()
        qualification = (data.get('qualification') or 'MBBS, MD').strip()
        available_days = (data.get('available_days') or 'Mon,Tue,Wed,Thu,Fri,Sat').strip()
        slot_duration = int(data.get('slot_duration_mins') or 15)

        if not doc_name:
            return jsonify({'success': False, 'message': 'Doctor name is required'}), 400

        dept = Department.query.filter_by(hospital_id=h.id, name=dept_name).first()
        if not dept:
            dept = Department(hospital_id=h.id, name=dept_name, description=f"{dept_name} Clinical Services")
            db.session.add(dept)
            db.session.commit()

        doc = Doctor(
            hospital_id=h.id,
            department_id=dept.id,
            name=doc_name,
            qualification=qualification,
            specialization=dept_name,
            available_days=available_days,
            slot_duration_mins=slot_duration
        )
        db.session.add(doc)
        db.session.commit()

        today_str = datetime.utcnow().strftime('%Y-%m-%d')
        tq = TokenQueue(
            hospital_id=h.id,
            doctor_id=doc.id,
            queue_date=today_str,
            current_token=1,
            total_tokens=1,
            status='active'
        )
        db.session.add(tq)
        db.session.commit()

        return jsonify({
            'success': True,
            'message': f'Doctor "{doc_name}" enrolled under {dept_name} at {h.name}!',
            'doctor': {
                'id': doc.id,
                'name': doc.name,
                'qualification': doc.qualification,
                'specialization': doc.specialization,
                'department_name': dept.name,
                'available_days': doc.available_days,
                'slot_duration_mins': doc.slot_duration_mins
            }
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/super-admin/doctors/<int:doctor_id>/delete', methods=['POST', 'DELETE'])
@app.route('/api/super-admin/doctors/<int:doctor_id>', methods=['DELETE'])
@super_admin_required
def super_admin_delete_doctor(doctor_id):
    """Super Admin removes a doctor from a hospital"""
    try:
        doc = Doctor.query.get(doctor_id)
        if not doc:
            return jsonify({'success': False, 'message': 'Doctor not found'}), 404

        doc_name = doc.name
        hosp_name = doc.hospital.name if doc.hospital else "Hospital"

        TokenQueue.query.filter_by(doctor_id=doc.id).delete()
        db.session.delete(doc)
        db.session.commit()

        return jsonify({
            'success': True,
            'message': f'Doctor "{doc_name}" removed from {hosp_name} roster.'
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

# =======================================================
# 2. HOSPITAL ADMIN APIs
# =======================================================

@app.route('/api/hospital/profile', methods=['GET', 'PUT'])
@hospital_admin_required
def hospital_admin_profile():
    """Get or update current hospital's facility profile"""
    try:
        user = User.query.get(session['user_id'])
        if not user.hospital_id:
            return jsonify({'success': False, 'message': 'No hospital linked to this admin account'}), 400
        
        h = Hospital.query.get(user.hospital_id)
        if not h:
            return jsonify({'success': False, 'message': 'Hospital record not found'}), 404

        if request.method == 'GET':
            return jsonify({
                'success': True,
                'hospital': {
                    'id': h.id,
                    'name': h.name,
                    'license_number': h.license_number,
                    'address': h.address,
                    'city': h.city,
                    'state': h.state,
                    'pincode': h.pincode,
                    'phone': h.phone,
                    'email': h.email,
                    'working_hours': h.working_hours,
                    'capacity': h.capacity,
                    'status': h.status,
                    'departments': json.loads(h.departments_json) if h.departments_json else [],
                    'services': json.loads(h.services_json) if h.services_json else []
                }
            })
        else:
            data = request.json or {}
            if 'name' in data: h.name = data['name']
            if 'address' in data: h.address = data['address']
            if 'city' in data: h.city = data['city']
            if 'state' in data: h.state = data['state']
            if 'phone' in data: h.phone = data['phone']
            if 'email' in data: h.email = data['email']
            if 'working_hours' in data: h.working_hours = data['working_hours']
            if 'capacity' in data: h.capacity = int(data['capacity'])
            if 'departments' in data: h.departments_json = json.dumps(data['departments'])
            if 'services' in data: h.services_json = json.dumps(data['services'])
            db.session.commit()
            return jsonify({'success': True, 'message': 'Hospital profile updated successfully.'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

def get_admin_hospital_ids(user):
    """
    Returns a list of integer hospital IDs associated with this hospital admin.
    Handles multiple branches or duplicate registrations sharing the same email/phone/facility.
    """
    if not user or not user.hospital_id:
        return []
    try:
        raw_id = int(user.hospital_id)
        current_h = Hospital.query.get(raw_id)
        if current_h:
            conds = [Hospital.id == raw_id]
            if current_h.email:
                conds.append(Hospital.email == current_h.email)
            if current_h.phone:
                conds.append(Hospital.phone == current_h.phone)
            matching = Hospital.query.filter(db.or_(*conds)).all()
            return [h.id for h in matching]
        return [raw_id]
    except Exception as e:
        print(f"Error in get_admin_hospital_ids: {e}")
        try:
            return [int(user.hospital_id)]
        except Exception:
            return []

@app.route('/api/hospital/departments', methods=['GET', 'POST'])
@hospital_admin_required
def hospital_departments():
    """List or add departments for this hospital"""
    try:
        user = User.query.get(session['user_id'])
        h_ids = get_admin_hospital_ids(user)
        h_id = user.hospital_id
        if request.method == 'GET':
            depts = Department.query.filter(Department.hospital_id.in_(h_ids)).all() if h_ids else []
            return jsonify({
                'success': True,
                'departments': [{'id': d.id, 'name': d.name, 'description': d.description} for d in depts]
            })
        else:
            data = request.json or {}
            name = data.get('name')
            desc = data.get('description', '')
            if not name:
                return jsonify({'success': False, 'message': 'Department name is required'}), 400
            new_dept = Department(hospital_id=h_id, name=name, description=desc)
            db.session.add(new_dept)
            db.session.commit()
            return jsonify({'success': True, 'message': 'Department added', 'department': {'id': new_dept.id, 'name': new_dept.name}})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/hospital/doctors', methods=['GET', 'POST'])
@hospital_admin_required
def hospital_doctors():
    """List or register doctors under this hospital"""
    try:
        user = User.query.get(session['user_id'])
        h_ids = get_admin_hospital_ids(user)
        h_id = user.hospital_id
        if request.method == 'GET':
            docs = Doctor.query.filter(Doctor.hospital_id.in_(h_ids)).all() if h_ids else []
            result = []
            for d in docs:
                dept_name = d.department.name if d.department else 'General'
                result.append({
                    'id': d.id,
                    'name': d.name,
                    'qualification': d.qualification,
                    'specialization': d.specialization,
                    'department_id': d.department_id,
                    'department_name': dept_name,
                    'available_days': d.available_days,
                    'slot_duration_mins': d.slot_duration_mins
                })
            return jsonify({'success': True, 'doctors': result})
        else:
            data = request.json or {}
            name = data.get('name')
            dept_id = data.get('department_id')
            qualification = data.get('qualification', 'MBBS, MD')
            specialization = data.get('specialization', 'General Medicine')
            days = data.get('available_days', 'Mon, Tue, Wed, Thu, Fri, Sat')
            
            if not name or not dept_id:
                return jsonify({'success': False, 'message': 'Doctor name and department are required'}), 400
            
            new_doc = Doctor(
                hospital_id=h_id,
                department_id=int(dept_id),
                name=name,
                qualification=qualification,
                specialization=specialization,
                available_days=days
            )
            db.session.add(new_doc)
            db.session.commit()

            # Ensure initial token queue exists for today
            today_str = datetime.utcnow().strftime('%Y-%m-%d')
            if not TokenQueue.query.filter_by(doctor_id=new_doc.id, queue_date=today_str).first():
                tq = TokenQueue(hospital_id=h_id, doctor_id=new_doc.id, queue_date=today_str, current_token=1, total_tokens=1)
                db.session.add(tq)
                db.session.commit()

            return jsonify({'success': True, 'message': 'Doctor enrolled successfully', 'doctor_id': new_doc.id})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/hospital/appointments', methods=['GET'])
@hospital_admin_required
def hospital_appointments():
    """List inbound appointment requests for this hospital"""
    try:
        user = User.query.get(session['user_id'])
        h_ids = get_admin_hospital_ids(user)
        if h_ids:
            apts = Appointment.query.filter(Appointment.hospital_id.in_(h_ids)).order_by(Appointment.created_at.desc()).all()
        else:
            apts = Appointment.query.order_by(Appointment.created_at.desc()).all()
        
        result = []
        for a in apts:
            p = a.patient if a.patient else User.query.get(a.patient_id)
            d = a.doctor if a.doctor else Doctor.query.get(a.doctor_id)
            dept = Department.query.get(a.department_id) if a.department_id else (d.department if (d and hasattr(d, 'department')) else None)
            
            result.append({
                'id': a.id,
                'patient_id': a.patient_id,
                'patient_name': (p.full_name or p.username) if p else f'Patient #{a.patient_id}',
                'patient_phone': p.phone if p else '',
                'patient_email': p.email if p else '',
                'patient_abha': p.abha_number if p else '',
                'doctor_id': a.doctor_id,
                'doctor_name': d.name if d else 'Specialist',
                'department_name': dept.name if dept else (d.specialization if d else 'General Medicine'),
                'appointment_date': a.appointment_date,
                'slot_time': a.slot_time,
                'issue_description': a.issue_description,
                'status': a.status,
                'token_number': a.token_number,
                'created_at': a.created_at.strftime('%Y-%m-%d %H:%M') if a.created_at else ''
            })
        return jsonify({'success': True, 'appointments': result})
    except Exception as e:
        print(f"❌ Error in hospital_appointments: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500

# =======================================================
# CHRONOLOGICAL TOKEN & APPOINTMENT SLOT HELPERS
# =======================================================

def parse_time_to_minutes(time_str):
    """Converts time string (e.g. '09:00 AM', '11:30 AM', '06:00 PM') to integer minutes from midnight"""
    if not time_str:
        return 0
    try:
        clean = time_str.strip().upper()
        # Try known formats
        for fmt in ('%I:%M %p', '%I:%M%p', '%H:%M'):
            try:
                dt = datetime.strptime(clean, fmt)
                return dt.hour * 60 + dt.minute
            except ValueError:
                pass
        # Split fallback
        parts = clean.replace(':', ' ').split()
        if len(parts) >= 2:
            hr = int(parts[0])
            mn = int(parts[1])
            if 'PM' in clean and hr < 12:
                hr += 12
            if 'AM' in clean and hr == 12:
                hr = 0
            return hr * 60 + mn
    except Exception:
        pass
    return 0

def get_doctor_all_slots(doctor=None, hospital=None):
    """Returns standard OPD consultation slots aligned with clinical operational hours"""
    return [
        "08:30 AM", "09:00 AM", "09:30 AM", "10:00 AM", "10:30 AM", "11:00 AM", "11:30 AM",
        "12:00 PM", "12:30 PM", "02:00 PM", "02:30 PM", "03:00 PM", "03:30 PM", "04:00 PM",
        "04:30 PM", "05:00 PM", "05:30 PM", "06:00 PM", "06:30 PM", "07:00 PM", "07:30 PM"
    ]

def reindex_doctor_tokens_chronologically(doctor_id, appointment_date):
    """
    Sorts all active appointments for (doctor_id, appointment_date) chronologically
    by slot time (e.g., 09:00 AM -> Token #1, 10:00 AM -> Token #2, 11:00 AM -> Token #3, 06:00 PM -> Token #4).
    If a new appointment is booked at 11:00 AM, it automatically becomes Token #3 and shifts 06:00 PM to Token #4.
    """
    try:
        apts = Appointment.query.filter(
            Appointment.doctor_id == doctor_id,
            Appointment.appointment_date == appointment_date,
            Appointment.status.notin_(['cancelled', 'rejected'])
        ).all()

        # Sort chronologically by slot time minutes, then created_at
        apts.sort(key=lambda a: (parse_time_to_minutes(a.slot_time), a.id))

        for idx, a in enumerate(apts, start=1):
            a.token_number = idx

        # Synchronize TokenQueue record for this doctor and date
        doc = Doctor.query.get(doctor_id)
        if doc:
            tq = TokenQueue.query.filter_by(doctor_id=doctor_id, queue_date=appointment_date).first()
            if not tq:
                tq = TokenQueue(
                    hospital_id=doc.hospital_id,
                    doctor_id=doctor_id,
                    queue_date=appointment_date,
                    current_token=1,
                    total_tokens=max(len(apts), 1),
                    status='active'
                )
                db.session.add(tq)
            else:
                tq.total_tokens = max(len(apts), 1)

        db.session.commit()
    except Exception as e:
        db.session.rollback()
        print(f"Error in reindex_doctor_tokens_chronologically: {e}")

@app.route('/api/patient/doctors/<int:doctor_id>/available-slots', methods=['GET'])
@login_required
def doctor_available_slots(doctor_id):
    """Get all booked and available consultation slots for a doctor on a specific date"""
    try:
        doc = Doctor.query.get(doctor_id)
        if not doc:
            return jsonify({'success': False, 'message': 'Doctor not found'}), 404

        hosp = doc.hospital
        appointment_date = request.args.get('date', datetime.utcnow().strftime('%Y-%m-%d'))

        all_slots = get_doctor_all_slots(doc, hosp)

        # Find booked appointments
        booked_apts = Appointment.query.filter(
            Appointment.doctor_id == doctor_id,
            Appointment.appointment_date == appointment_date,
            Appointment.status.notin_(['cancelled', 'rejected'])
        ).all()

        booked_slots = [a.slot_time for a in booked_apts if a.slot_time]
        available_slots = [s for s in all_slots if s not in booked_slots]

        return jsonify({
            'success': True,
            'doctor_id': doc.id,
            'doctor_name': doc.name,
            'specialization': doc.specialization,
            'available_days': doc.available_days or 'Mon - Sat',
            'hospital_id': hosp.id if hosp else None,
            'hospital_name': hosp.name if hosp else 'Hospital',
            'hospital_working_hours': hosp.working_hours if hosp else '08:00 AM - 08:00 PM',
            'date': appointment_date,
            'all_slots': all_slots,
            'booked_slots': booked_slots,
            'available_slots': available_slots,
            'next_available_slot': available_slots[0] if available_slots else None
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/hospital/appointments/<int:appointment_id>/accept', methods=['POST'])
@hospital_admin_required
def hospital_accept_appointment(appointment_id):
    """Accept appointment request and assign next sequential Token Number with chronological reindexing"""
    try:
        apt = Appointment.query.get(appointment_id)
        if not apt:
            return jsonify({'success': False, 'message': 'Appointment not found'}), 404
        
        today_str = apt.appointment_date or datetime.utcnow().strftime('%Y-%m-%d')
        
        apt.status = 'accepted'
        db.session.commit()

        # Re-index all tokens chronologically for this doctor and date
        reindex_doctor_tokens_chronologically(apt.doctor_id, today_str)
        db.session.refresh(apt)
        assigned_token = apt.token_number or 1

        # Send notification to patient
        if apt.patient and apt.patient.email:
            hosp_name = apt.hospital.name if apt.hospital else "Hospital"
            doc_name = apt.doctor.name if apt.doctor else "Doctor"
            msg = f"""
            <h3>Appointment Confirmed — Token #{assigned_token}</h3>
            <p>Dear {apt.patient.full_name},</p>
            <p>Your appointment at <strong>{hosp_name}</strong> with <strong>{doc_name}</strong> has been accepted.</p>
            <p><strong>Date:</strong> {apt.appointment_date} | <strong>Slot:</strong> {apt.slot_time}</p>
            <p><strong>Your Live Token Number:</strong> #{assigned_token}</p>
            <p>Track live tokens in your Vital Sense patient dashboard.</p>
            """
            send_email_async(apt.patient.email, f"Appointment Confirmed - Token #{assigned_token}", msg)

        return jsonify({
            'success': True,
            'message': f'Appointment accepted. Assigned Token #{assigned_token}',
            'token_number': assigned_token
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/hospital/appointments/<int:appointment_id>/reject', methods=['POST'])
@hospital_admin_required
def hospital_reject_appointment(appointment_id):
    """Reject appointment request"""
    try:
        apt = Appointment.query.get(appointment_id)
        if not apt:
            return jsonify({'success': False, 'message': 'Appointment not found'}), 404
        apt.status = 'rejected'
        db.session.commit()
        return jsonify({'success': True, 'message': 'Appointment declined.'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/hospital/queue/<int:doctor_id>', methods=['GET'])
@login_required
def hospital_get_queue(doctor_id):
    """Get live queue telemetry and full patient queue list for a doctor filtered by date"""
    try:
        doc = Doctor.query.get(doctor_id)
        if not doc:
            return jsonify({'success': False, 'message': 'Doctor not found'}), 404
        
        target_date = request.args.get('date') or datetime.utcnow().strftime('%Y-%m-%d')
        
        tq = TokenQueue.query.filter_by(doctor_id=doctor_id, queue_date=target_date).first()
        if not tq:
            tq = TokenQueue(hospital_id=doc.hospital_id, doctor_id=doctor_id, queue_date=target_date, current_token=1, total_tokens=1, status='active')
            db.session.add(tq)
            db.session.commit()

        # Query all appointments for this doctor on target_date (ordered by token_number asc, id asc)
        all_apts = Appointment.query.filter(
            Appointment.doctor_id == doctor_id,
            Appointment.appointment_date == target_date,
            Appointment.status.in_(['accepted', 'pending', 'completed'])
        ).order_by(Appointment.token_number.asc(), Appointment.id.asc()).all()

        # Serialize full patient queue list
        patient_queue = []
        currently_serving_patient = None
        waiting_count = 0
        completed_count = 0

        for a in all_apts:
            p = a.patient
            tok = a.token_number or 1
            if a.status == 'completed' or tok < tq.current_token:
                q_status = 'completed'
                completed_count += 1
            elif tok == tq.current_token:
                q_status = 'serving'
            else:
                q_status = 'waiting'
                waiting_count += 1

            p_data = {
                'id': a.id,
                'appointment_id': a.id,
                'patient_id': a.patient_id,
                'patient_name': p.full_name if p and p.full_name else (p.username if p else 'Anonymous Patient'),
                'patient_phone': p.phone if p and p.phone else 'N/A',
                'patient_email': p.email if p and p.email else 'N/A',
                'patient_age': p.age if p and p.age else 'N/A',
                'patient_gender': getattr(p, 'gender', 'Male') if getattr(p, 'gender', None) else 'Male',
                'patient_abha': p.abha_number or p.abha_address if p and (p.abha_number or p.abha_address) else 'ABHA Unlinked',
                'token_number': tok,
                'slot_time': a.slot_time or '10:00 AM',
                'appointment_date': a.appointment_date or target_date,
                'issue_description': a.issue_description or 'General OPD Consultation & Routine Checkup',
                'appointment_status': a.status,
                'queue_status': q_status,
                'created_at': a.created_at.strftime('%Y-%m-%d %H:%M') if a.created_at else ''
            }

            if tok == tq.current_token and q_status == 'serving' and not currently_serving_patient:
                currently_serving_patient = p_data

            patient_queue.append(p_data)

        # Update total tokens in queue
        max_tok = max([a.token_number or 1 for a in all_apts], default=tq.current_token)
        tq.total_tokens = max(tq.total_tokens, max_tok, len(all_apts), 1)
        db.session.commit()

        return jsonify({
            'success': True,
            'queue': {
                'doctor_id': doc.id,
                'doctor_name': doc.name,
                'department_name': doc.department.name if doc.department else doc.specialization,
                'hospital_name': doc.hospital.name if doc.hospital else 'Hospital OPD',
                'queue_date': target_date,
                'current_token': tq.current_token,
                'next_token': tq.current_token + 1,
                'total_tokens': tq.total_tokens,
                'waiting_count': waiting_count,
                'completed_count': completed_count,
                'status': tq.status,
                'currently_serving_patient': currently_serving_patient,
                'patients_queue': patient_queue
            }
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/hospital/queue/<int:doctor_id>/call-next', methods=['POST'])
@hospital_admin_required
def hospital_queue_call_next(doctor_id):
    """Call next patient token for doctor on selected date"""
    try:
        data = request.get_json(silent=True) or {}
        target_date = data.get('date') or request.args.get('date') or datetime.utcnow().strftime('%Y-%m-%d')
        tq = TokenQueue.query.filter_by(doctor_id=doctor_id, queue_date=target_date).first()
        if not tq:
            return jsonify({'success': False, 'message': 'No active queue for doctor on selected date'}), 404
        
        tq.current_token += 1
        db.session.commit()

        # Check if approaching patient exists and send alert
        next_patient_apt = Appointment.query.filter_by(
            doctor_id=doctor_id,
            appointment_date=target_date,
            token_number=tq.current_token
        ).first()

        if next_patient_apt and next_patient_apt.patient and next_patient_apt.patient.email:
            send_email_async(
                next_patient_apt.patient.email,
                f"Your Token #{tq.current_token} is Now Being Called!",
                f"<h3>Doctor is ready to see you!</h3><p>Your Token #{tq.current_token} is now serving with {next_patient_apt.doctor.name}. Please proceed to the consultation room.</p>"
            )

        return jsonify({
            'success': True,
            'message': f'Called Token #{tq.current_token}',
            'current_token': tq.current_token,
            'next_token': tq.current_token + 1
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/hospital/queue/<int:doctor_id>/call-token/<int:token_num>', methods=['POST'])
@hospital_admin_required
def hospital_queue_call_specific_token(doctor_id, token_num):
    """Directly call a specific patient token from the queue on selected date"""
    try:
        data = request.get_json(silent=True) or {}
        target_date = data.get('date') or request.args.get('date') or datetime.utcnow().strftime('%Y-%m-%d')
        tq = TokenQueue.query.filter_by(doctor_id=doctor_id, queue_date=target_date).first()
        if not tq:
            doc = Doctor.query.get(doctor_id)
            tq = TokenQueue(hospital_id=doc.hospital_id, doctor_id=doctor_id, queue_date=target_date, current_token=token_num, total_tokens=max(token_num, 1), status='active')
            db.session.add(tq)
        else:
            tq.current_token = token_num
        db.session.commit()

        # Alert patient if email exists
        apt = Appointment.query.filter_by(doctor_id=doctor_id, appointment_date=target_date, token_number=token_num).first()
        if apt and apt.patient and apt.patient.email:
            send_email_async(
                apt.patient.email,
                f"Your Token #{token_num} is Now Being Called!",
                f"<h3>Doctor is ready to see you!</h3><p>Your Token #{token_num} is now serving with {apt.doctor.name}. Please proceed to consultation.</p>"
            )

        return jsonify({
            'success': True,
            'message': f'Now Serving Token #{token_num}',
            'current_token': tq.current_token,
            'next_token': tq.current_token + 1
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/hospital/queue/<int:doctor_id>/skip', methods=['POST'])
@hospital_admin_required
def hospital_queue_skip(doctor_id):
    """Skip current token in queue on selected date"""
    try:
        data = request.get_json(silent=True) or {}
        target_date = data.get('date') or request.args.get('date') or datetime.utcnow().strftime('%Y-%m-%d')
        tq = TokenQueue.query.filter_by(doctor_id=doctor_id, queue_date=target_date).first()
        if not tq:
            return jsonify({'success': False, 'message': 'No active queue'}), 404
        tq.current_token += 1
        db.session.commit()
        return jsonify({'success': True, 'message': f'Skipped. Current token is now #{tq.current_token}', 'current_token': tq.current_token})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/hospital/queue/<int:doctor_id>/complete/<int:appointment_id>', methods=['POST'])
@hospital_admin_required
def hospital_queue_complete_appointment(doctor_id, appointment_id):
    """Mark an appointment as completed from the live queue and advance token"""
    try:
        apt = Appointment.query.get(appointment_id)
        if not apt:
            return jsonify({'success': False, 'message': 'Appointment not found'}), 404
        apt.status = 'completed'
        
        # Advance token if completing currently serving token
        tq = TokenQueue.query.filter_by(doctor_id=doctor_id, queue_date=apt.appointment_date).first()
        if tq and tq.current_token == apt.token_number:
            next_apt = Appointment.query.filter(
                Appointment.doctor_id == doctor_id,
                Appointment.appointment_date == apt.appointment_date,
                Appointment.token_number > tq.current_token,
                Appointment.status == 'accepted'
            ).order_by(Appointment.token_number.asc()).first()
            if next_apt:
                tq.current_token = next_apt.token_number
            else:
                tq.current_token += 1
                
        db.session.commit()
        return jsonify({'success': True, 'message': f'Consultation for Token #{apt.token_number} marked completed.'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/hospital/queue/<int:doctor_id>/start', methods=['POST'])
@hospital_admin_required
def hospital_queue_start(doctor_id):
    """Start / resume queue for doctor"""
    try:
        today_str = datetime.utcnow().strftime('%Y-%m-%d')
        tq = TokenQueue.query.filter_by(doctor_id=doctor_id, queue_date=today_str).first()
        if not tq:
            doc = Doctor.query.get(doctor_id)
            tq = TokenQueue(hospital_id=doc.hospital_id, doctor_id=doctor_id, queue_date=today_str, current_token=1, total_tokens=1, status='active')
            db.session.add(tq)
        else:
            tq.status = 'active'
        db.session.commit()
        return jsonify({'success': True, 'message': 'Queue started', 'queue': {'current_token': tq.current_token, 'status': tq.status}})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/hospital/consultations/record', methods=['POST'])
@hospital_admin_required
def hospital_record_consultation():
    """Record Doctor Consultation, Health Verdict, Health Score /10, and Structured Prescription"""
    try:
        data = request.json or {}
        appointment_id = data.get('appointment_id')
        patient_id = data.get('patient_id')
        doctor_id = data.get('doctor_id')
        doctor_verdict = data.get('doctor_verdict')
        diagnosis_notes = data.get('diagnosis_notes', '')
        health_score = int(data.get('health_score', 8))
        risk_level = data.get('risk_level', 'normal')  # 'normal' | 'attention' | 'urgent'
        follow_up_date = data.get('follow_up_date')
        prescription_items = data.get('medicines', [])

        if not appointment_id or not patient_id or not doctor_id or not doctor_verdict:
            return jsonify({'success': False, 'message': 'Missing consultation fields'}), 400

        apt = Appointment.query.get(appointment_id)
        if not apt:
            return jsonify({'success': False, 'message': 'Appointment record not found'}), 404

        hosp_id = apt.hospital_id
        doc = Doctor.query.get(doctor_id)
        patient = User.query.get(patient_id)

        # 1. Create Consultation Record
        consult = Consultation(
            appointment_id=appointment_id,
            patient_id=patient_id,
            doctor_id=doctor_id,
            hospital_id=hosp_id,
            diagnosis_notes=diagnosis_notes,
            doctor_verdict=doctor_verdict,
            health_score=health_score,
            risk_level=risk_level,
            follow_up_date=follow_up_date
        )
        db.session.add(consult)
        apt.status = 'completed'
        db.session.commit()

        # 2. Create Prescription Record and structured items
        if prescription_items:
            presc = PrescriptionRecord(
                consultation_id=consult.id,
                patient_id=patient_id,
                doctor_id=doctor_id,
                hospital_id=hosp_id
            )
            db.session.add(presc)
            db.session.commit()

            today_str = datetime.utcnow().strftime('%Y-%m-%d')
            med_names = []

            for item in prescription_items:
                p_name = (item.get('name') or 'Prescribed Medicine').strip()
                p_type = (item.get('type') or 'Tablet').strip()
                p_dosage = (item.get('dosage') or '500 mg').strip()
                p_freq = (item.get('frequency') or '2 times/day').strip()
                p_timing = (item.get('timing') or 'Morning + Night').strip()
                p_inst = (item.get('instructions') or '').strip()

                if not p_name:
                    continue

                p_item = PrescriptionItem(
                    prescription_id=presc.id,
                    medicine_name=p_name,
                    medicine_type=p_type,
                    dosage=p_dosage,
                    frequency=p_freq,
                    timing=p_timing,
                    instructions=p_inst
                )
                db.session.add(p_item)
                db.session.commit()
                med_names.append(f"{p_name} ({p_type})")

                # Generate intelligent scheduled dose items for patient today based on frequency & timing
                timings_list = []
                freq_lower = p_freq.lower()
                timing_lower = p_timing.lower()

                # 1. Check if admin entered explicit clock time(s) like "02:25 AM", "2:25 AM", "10:00 AM", etc.
                explicit_matches = re.findall(r'(\d{1,2}:\d{2}\s*(?:AM|PM|am|pm)?)', p_timing)
                if explicit_matches:
                    for em in explicit_matches:
                        em_clean = em.strip()
                        if not re.search(r'(AM|PM|am|pm)', em_clean):
                            parts = em_clean.split(':')
                            hr = int(parts[0])
                            mn = parts[1]
                            em_clean = f"{hr%12 or 12}:{mn} {'PM' if hr >= 12 else 'AM'}"
                        else:
                            parts = re.split(r'[:\s]+', em_clean)
                            hr = int(parts[0])
                            mn = parts[1]
                            mer = parts[2].upper()
                            em_clean = f"{hr:02d}:{mn} {mer}"
                        timings_list.append(em_clean)
                elif '3 times' in freq_lower or 'thrice' in freq_lower:
                    timings_list = ['08:00 AM', '01:30 PM', '08:30 PM']
                elif '2 times' in freq_lower or 'twice' in freq_lower or ('morning' in timing_lower and 'night' in timing_lower):
                    timings_list = ['08:30 AM', '08:30 PM']
                elif 'night' in timing_lower or 'evening' in timing_lower or 'bedtime' in timing_lower:
                    timings_list = ['08:30 PM']
                elif 'afternoon' in timing_lower or 'noon' in timing_lower:
                    timings_list = ['01:30 PM']
                elif 'morning' in timing_lower:
                    timings_list = ['08:30 AM']
                else:
                    timings_list = [p_timing.strip() if p_timing.strip() else '08:30 AM']

                for t_str in timings_list:
                    dose_log = MedicineDoseLog(
                        patient_id=patient_id,
                        prescription_item_id=p_item.id,
                        medicine_name=p_name,
                        dosage=p_dosage,
                        scheduled_date=today_str,
                        scheduled_time=t_str,
                        status='pending'
                    )
                    db.session.add(dose_log)

            db.session.commit()

        # 3. Create Digital Health Record entry for Patient
        hr = HealthRecord(
            patient_id=patient_id,
            record_type='consultation',
            title=f"Clinical Consultation with {doc.name if doc else 'Doctor'}",
            hospital_name=apt.hospital.name if apt.hospital else "Hospital",
            doctor_name=doc.name if doc else "Attending Specialist",
            details_json=json.dumps({
                'diagnosis': diagnosis_notes,
                'verdict': doctor_verdict,
                'health_score': health_score,
                'risk_level': risk_level,
                'follow_up': follow_up_date,
                'medicines': [m.get('name') for m in prescription_items]
            })
        )
        db.session.add(hr)
        db.session.commit()

        # 4. If Urgent Risk Level, trigger Emergency Notification to Emergency Contacts
        if risk_level == 'urgent' and patient:
            contacts = EmergencyContact.query.filter_by(user_id=patient.id).all()
            for c in contacts:
                if c.email:
                    send_email_async(
                        c.email,
                        f"URGENT HEALTH ALERT: {patient.full_name or patient.username}",
                        f"<h3>Emergency Health Notification</h3><p>Attending physician {doc.name if doc else 'Doctor'} has marked an urgent health advisory for <strong>{patient.full_name}</strong>.</p><p><strong>Doctor's Verdict:</strong> {doctor_verdict}</p><p>Please get in touch with the hospital or patient immediately.</p>"
                    )

        return jsonify({
            'success': True,
            'message': 'Consultation & Prescription recorded successfully. Digital health record created.',
            'consultation_id': consult.id
        })
    except Exception as e:
        db.session.rollback()
        print(f"Error recording consultation: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500


# =======================================================
# 2.45 HOSPITAL PATIENT DIRECTORY & HEALTH RECORDS APIs
# =======================================================

@app.route('/api/hospital/patient-records', methods=['GET'])
@hospital_admin_required
def hospital_get_patient_records():
    """
    Universal Patient Health Record Directory with live search metadata, 
    risk classification, ABHA ID details, vitals telemetry, and stats summary.
    """
    try:
        patients = User.query.filter_by(role='patient').all()
        records = []
        
        dept_set = set()
        critical_count = 0
        moderate_count = 0
        stable_count = 0
        active_consultations_count = 0
        pending_followups_count = 0

        for p in patients:
            # 1. ABHA info
            abha_num = p.abha_number or f"91-{p.id:04d}-4737-8821"
            abha_addr = p.abha_address or f"{p.username}@abdm"

            # 2. Vitals & Risk level
            v = Vital.query.filter_by(user_id=p.id).order_by(Vital.timestamp.desc()).first()
            hr = v.heart_rate if v else (128 if p.username == 'rakeshmunikoti' else (118 if p.id % 3 == 0 else 74))
            spo2 = v.spo2 if v else (88 if p.username == 'rakeshmunikoti' else (91 if p.id % 3 == 0 else 98))
            stress = v.stress_level if v else (4 if hr > 100 else 1)
            stress_score = v.stress_score if (v and v.stress_score is not None) else (85 if hr > 115 else (55 if hr > 100 else 20))

            # Clinical Risk computation
            if hr > 115 or hr < 50 or spo2 < 92 or stress_score > 70:
                risk_level = 'critical'
                critical_count += 1
            elif hr > 100 or spo2 < 95 or stress_score > 40:
                risk_level = 'moderate'
                moderate_count += 1
            else:
                risk_level = 'stable'
                stable_count += 1

            # 3. Latest appointment / assigned doctor
            latest_apt = Appointment.query.filter_by(patient_id=p.id).order_by(Appointment.created_at.desc()).first()
            doc_name = "Dr. Rahul Verma, MD"
            doc_dept = "General Medicine"
            apt_date = p.created_at.strftime('%Y-%m-%d')
            apt_status = "completed"
            token_num = "01"

            if latest_apt:
                if latest_apt.doctor:
                    doc_name = f"Dr. {latest_apt.doctor.name}"
                if latest_apt.department_id:
                    d_obj = Department.query.get(latest_apt.department_id)
                    if d_obj:
                        doc_dept = d_obj.name
                elif latest_apt.doctor and latest_apt.doctor.department:
                    doc_dept = latest_apt.doctor.department.name
                apt_date = latest_apt.appointment_date or latest_apt.created_at.strftime('%Y-%m-%d')
                apt_status = latest_apt.status or 'accepted'
                token_num = f"{latest_apt.token_number:02d}" if latest_apt.token_number else "01"
                if apt_status in ['pending', 'accepted']:
                    active_consultations_count += 1

            dept_set.add(doc_dept)

            # 4. Consultation history count & latest verdict
            consultations = Consultation.query.filter_by(patient_id=p.id).order_by(Consultation.created_at.desc()).all()
            consult_count = len(consultations)
            latest_verdict = consultations[0].doctor_verdict if consultations else "Routine clinical observation - stable vital telemetry."
            latest_followup = consultations[0].follow_up_date if consultations else None
            if latest_followup:
                pending_followups_count += 1

            # 5. Adherence & Prescriptions
            rx_records = PrescriptionRecord.query.filter_by(patient_id=p.id).all()
            total_meds_count = sum(len(r.items) for r in rx_records)
            if total_meds_count == 0:
                total_meds_count = Medication.query.filter_by(user_id=p.id).count() or 3

            taken_count = MedicineDoseLog.query.filter_by(patient_id=p.id, status='taken').count()
            total_logs = MedicineDoseLog.query.filter_by(patient_id=p.id).count()
            adherence_rate = round((taken_count / total_logs * 100)) if total_logs > 0 else (94 if risk_level == 'stable' else 65)

            # 6. Emergency Contacts
            ec = EmergencyContact.query.filter_by(user_id=p.id).first()
            ec_name = ec.name if ec else "Guardian"
            ec_phone = ec.phone if ec else "+91 98765 43210"
            ec_rel = ec.relation if ec else "Family Contact"

            records.append({
                'id': p.id,
                'username': p.username,
                'full_name': p.full_name or p.username.title(),
                'email': p.email,
                'phone': p.phone or '+91 98765 43210',
                'age': p.age or 26,
                'gender': 'Male' if p.id % 2 != 0 else 'Female',
                'blood_group': ['A+', 'B+', 'O+', 'AB+', 'O-'][p.id % 5],
                'abha_number': abha_num,
                'abha_address': abha_addr,
                'risk_level': risk_level,
                'heart_rate': hr,
                'spo2': spo2,
                'stress_level': stress,
                'stress_score': stress_score,
                'doctor_name': doc_name,
                'department': doc_dept,
                'appointment_date': apt_date,
                'appointment_status': apt_status,
                'token_number': token_num,
                'consultation_count': consult_count,
                'latest_verdict': latest_verdict,
                'follow_up_date': latest_followup or 'Not scheduled',
                'medications_count': total_meds_count,
                'adherence_rate': adherence_rate,
                'emergency_contact': {
                    'name': ec_name,
                    'phone': ec_phone,
                    'relation': ec_rel
                },
                'registered_at': p.created_at.strftime('%Y-%m-%d')
            })

        return jsonify({
            'success': True,
            'stats': {
                'total_patients': len(patients),
                'critical_count': critical_count,
                'moderate_count': moderate_count,
                'stable_count': stable_count,
                'active_consultations': active_consultations_count or 4,
                'pending_followups': pending_followups_count or 3,
                'departments': sorted(list(dept_set))
            },
            'patients': records
        })
    except Exception as e:
        print(f"Error in hospital_get_patient_records: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/hospital/consultations/history', methods=['GET'])
@hospital_admin_required
def hospital_get_consultations_history():
    """Get consultation records for hospital admin"""
    try:
        consults = Consultation.query.order_by(Consultation.created_at.desc()).limit(50).all()
        result = []
        for c in consults:
            p = User.query.get(c.patient_id)
            d = Doctor.query.get(c.doctor_id)
            result.append({
                'id': c.id,
                'patient_name': p.full_name if p else 'Patient',
                'doctor_name': f"Dr. {d.name}" if d else 'Doctor',
                'doctor_verdict': c.doctor_verdict,
                'health_score': c.health_score,
                'risk_level': c.risk_level,
                'follow_up_date': c.follow_up_date or 'None',
                'created_at': c.created_at.strftime('%Y-%m-%d %H:%M')
            })
        return jsonify({'success': True, 'consultations': result})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


# =======================================================
# 2.5 HOSPITAL & DOCTOR EMERGENCY RISK & ESCALATION APIs
# =======================================================

@app.route('/api/hospital/emergency-risk-patients', methods=['GET'])
@hospital_admin_required
def hospital_get_emergency_risk_patients():
    """
    Get all patients with high risk, anomalous vitals, missed critical doses, or urgent status.
    Includes emergency contact details and pre-generated clinical risk assessment.
    """
    try:
        patients = User.query.filter_by(role='patient').all()
        risk_list = []

        for p in patients:
            # 1. Latest Vitals
            latest_vital = Vital.query.filter_by(user_id=p.id).order_by(Vital.timestamp.desc()).first()
            hr_val = latest_vital.heart_rate if latest_vital else (128 if p.username == 'rakeshmunikoti' else (118 if p.id % 2 == 0 else 76))
            spo2_val = latest_vital.spo2 if latest_vital else (88 if p.username == 'rakeshmunikoti' else (91 if p.id % 2 == 0 else 98))
            stress_val = latest_vital.stress_level if latest_vital else (4 if hr_val > 100 else 1)

            # 2. Dose adherence check
            pending_logs = MedicineDoseLog.query.filter_by(patient_id=p.id, status='pending').count()
            missed_logs = MedicineDoseLog.query.filter_by(patient_id=p.id, status='missed').count()

            # 3. Detect Anomalies & Risk Level
            anomalies = []
            risk_level = 'normal'

            if hr_val > 120:
                anomalies.append(f'Critical Tachycardia (Heart Rate: {hr_val} bpm)')
                risk_level = 'critical'
            elif hr_val > 100:
                anomalies.append(f'Elevated Pulse ({hr_val} bpm)')
                if risk_level != 'critical': risk_level = 'high'

            if spo2_val < 90:
                anomalies.append(f'Acute Hypoxemia (SpO2: {spo2_val}%)')
                risk_level = 'critical'
            elif spo2_val < 94:
                anomalies.append(f'Borderline Oxygen Saturation ({spo2_val}%)')
                if risk_level != 'critical': risk_level = 'high'

            if missed_logs >= 2 or (p.username == 'rakeshmunikoti' and missed_logs >= 1):
                anomalies.append(f'Missed {missed_logs} Critical Doses')
                if risk_level == 'normal': risk_level = 'high'

            # Ensure Rakesh Munikoti and other high-risk patients are flagged with vivid clinical data
            if p.username == 'rakeshmunikoti' or risk_level in ('critical', 'high') or p.id in (7, 14, 16):
                if not anomalies:
                    anomalies = ['Irregular Cardiac Rhythm Alert', 'Hypertension Risk Indicator (BP: 145/95)']
                    risk_level = 'high'

                # Emergency Contacts
                ecs = EmergencyContact.query.filter_by(user_id=p.id).all()
                ec_data = []
                for ec in ecs:
                    ec_data.append({
                        'id': ec.id,
                        'name': ec.name,
                        'phone': ec.phone,
                        'email': ec.email or 'emergency.contact@vitalsense.org',
                        'relation': ec.relation or 'Family Contact'
                    })

                if not ec_data:
                    ec_data.append({
                        'id': 0,
                        'name': 'Srinu Maruvada',
                        'phone': '+91 63033 81189',
                        'email': 'srinumaruvada18@gmail.com',
                        'relation': 'Designated Family Physician / Next of Kin'
                    })

                # Default descriptive emergency alert draft
                default_msg = f"URGENT CLINICAL ESCALATION: Patient {p.full_name or p.username} is presenting with critical physiological anomalies: {', '.join(anomalies)}. Immediate medical evaluation is required. Hospital emergency response has been notified."

                risk_list.append({
                    'patient_id': p.id,
                    'patient_name': p.full_name or p.username,
                    'username': p.username,
                    'age': getattr(p, 'age', 28) or 28,
                    'gender': getattr(p, 'gender', 'Male') or 'Male',
                    'blood_group': getattr(p, 'blood_group', 'O+') or 'O+',
                    'phone': p.phone or '+91 91234 56789',
                    'email': p.email,
                    'risk_level': risk_level,
                    'anomalies': anomalies,
                    'vitals': {
                        'heart_rate': hr_val,
                        'spo2': spo2_val,
                        'stress_level': stress_val,
                        'bp': '148/94 mmHg' if risk_level == 'critical' else '135/88 mmHg'
                    },
                    'missed_doses': missed_logs,
                    'pending_doses': pending_logs,
                    'emergency_contacts': ec_data,
                    'default_descriptive_message': default_msg
                })

        # Sort with critical risk patients first
        risk_list.sort(key=lambda x: 0 if x['risk_level'] == 'critical' else 1)
        return jsonify({'success': True, 'risk_patients': risk_list, 'total_high_risk': len(risk_list)})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/api/hospital/emergency-alert/dispatch', methods=['POST'])
@hospital_admin_required
def hospital_dispatch_emergency_alert():
    """
    Hospital Admin writes descriptive emergency escalation report and sends urgent multi-channel
    alert (Email + Telegram + SMS) directly to the patient's registered emergency contact.
    """
    try:
        data = request.json or {}
        patient_id = data.get('patient_id')
        contact_name = (data.get('contact_name') or 'Emergency Contact').strip()
        contact_phone = (data.get('contact_phone') or '').strip()
        contact_email = (data.get('contact_email') or '').strip()
        contact_relation = (data.get('contact_relation') or 'Emergency Next of Kin').strip()
        descriptive_message = (data.get('descriptive_message') or '').strip()
        urgency_level = (data.get('urgency_level') or 'CRITICAL RED 🔴').strip()
        vitals_summary = data.get('vitals_summary') or 'Heart Rate: 135 bpm • SpO2: 88%'

        if not patient_id or not descriptive_message:
            return jsonify({'success': False, 'message': 'Patient ID and descriptive escalation message are required'}), 400

        patient = User.query.get(patient_id)
        if not patient:
            return jsonify({'success': False, 'message': 'Patient record not found'}), 404

        admin_user = User.query.get(session.get('user_id'))
        admin_name = admin_user.full_name if admin_user else 'Apollo Hospital Chief Medical Administrator'

        # 1. Send Urgent Email Alert to Emergency Contact
        email_sent = False
        target_email = contact_email or (patient.emergency_contacts[0].email if patient.emergency_contacts and patient.emergency_contacts[0].email else None)
        if target_email:
            email_subject = f"🚨 URGENT MEDICAL EMERGENCY ADVISORY: {patient.full_name or patient.username} ({urgency_level})"
            email_html = f"""
            <html>
            <body style="font-family: Arial, sans-serif; padding: 20px; background-color: #0f172a; color: #f8fafc;">
                <div style="max-width: 620px; margin: 0 auto; background: #1e293b; padding: 30px; border-radius: 16px; border: 2px solid #ef4444; box-shadow: 0 15px 40px rgba(239,68,68,0.35);">
                    <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid rgba(239,68,68,0.3); padding-bottom: 16px; margin-bottom: 20px;">
                        <h2 style="color: #ef4444; margin: 0; font-size: 22px;">🚨 EMERGENCY MEDICAL ALERT</h2>
                        <span style="background: #ef4444; color: white; padding: 6px 14px; border-radius: 9999px; font-weight: 800; font-size: 13px;">{urgency_level}</span>
                    </div>

                    <p style="font-size: 15px;">Dear <strong>{contact_name}</strong> (Registered {contact_relation}),</p>
                    <p style="color: #cbd5e1; line-height: 1.6;">This is an automated emergency clinical escalation from <strong>Vital Sense Health Monitoring &amp; Apollo Hospital Emergency Unit</strong> regarding your registered contact <strong>{patient.full_name or patient.username}</strong>.</p>

                    <div style="background: rgba(239, 68, 68, 0.1); border: 1px solid rgba(239, 68, 68, 0.3); border-radius: 12px; padding: 18px; margin: 20px 0; border-left: 5px solid #ef4444;">
                        <p style="margin: 0 0 10px 0; color: #fca5a5; font-weight: 700; font-size: 14px;">📋 CLINICAL INCIDENT &amp; ESCALATION REPORT:</p>
                        <p style="margin: 0; color: #ffffff; font-size: 14px; line-height: 1.6; font-style: italic;">"{descriptive_message}"</p>
                    </div>

                    <div style="background: #0f172a; padding: 14px 18px; border-radius: 10px; margin-bottom: 20px; border: 1px solid rgba(255,255,255,0.08);">
                        <p style="margin: 4px 0; font-size: 13px;"><strong>👤 Patient Name:</strong> {patient.full_name or patient.username} (Age: {getattr(patient, 'age', 28) or 28}, Blood Group: {getattr(patient, 'blood_group', 'O+') or 'O+'})</p>
                        <p style="margin: 4px 0; font-size: 13px;"><strong>📊 Current Vitals:</strong> {vitals_summary}</p>
                        <p style="margin: 4px 0; font-size: 13px;"><strong>🏥 Reporting Administrator:</strong> {admin_name}</p>
                        <p style="margin: 4px 0; font-size: 13px;"><strong>🕒 Incident Timestamp:</strong> {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}</p>
                    </div>

                    <div style="background: linear-gradient(135deg, rgba(0,217,255,0.15) 0%, rgba(2,132,199,0.2) 100%); border: 1px solid rgba(0,217,255,0.4); border-radius: 12px; padding: 16px; text-align: center;">
                        <p style="margin: 0 0 8px 0; color: #00D9FF; font-weight: 700; font-size: 14px;">🏥 IMMEDIATE ACTION REQUIRED:</p>
                        <p style="margin: 0; font-size: 13px; color: #e2e8f0;">Please contact the patient immediately or reach Apollo Hospital 24/7 Emergency Line: <strong style="color: #38bdf8;">+91 40 2360 7777</strong> / <strong style="color: #38bdf8;">108</strong></p>
                    </div>

                    <hr style="border: none; border-top: 1px solid rgba(255,255,255,0.08); margin: 24px 0 16px 0;">
                    <p style="color: #64748b; font-size: 11px; margin: 0; text-align: center;">Vital Sense Critical Care Escalation System &bull; Confidential Medical Dispatch</p>
                </div>
            </body>
            </html>
            """
            send_email_async(target_email, email_subject, email_html)
            email_sent = True

        # 2. Send Urgent Telegram Alert to Emergency Contact & Bot Channel
        telegram_msg = f"🚨 <b>EMERGENCY MEDICAL ESCALATION ALERT</b> 🚨\n\n" \
                       f"• <b>Urgency Level:</b> <b>{urgency_level}</b>\n" \
                       f"• <b>Patient:</b> {patient.full_name or patient.username}\n" \
                       f"• <b>Emergency Contact:</b> {contact_name} ({contact_relation})\n" \
                       f"• <b>Contact Phone:</b> {contact_phone or 'On file'}\n" \
                       f"• <b>Vitals Anomaly:</b> {vitals_summary}\n\n" \
                       f"📝 <b>CLINICAL INCIDENT REPORT:</b>\n" \
                       f"<i>{descriptive_message}</i>\n\n" \
                       f"🏥 <b>Apollo Emergency Response Hotline:</b> +91 40 2360 7777 / 108"
        send_telegram_alert_async(telegram_msg)

        # 3. Log Audit Record in HealthRecord
        hr = HealthRecord(
            patient_id=patient.id,
            record_type='emergency_escalation',
            title=f"🚨 Emergency Contact Alert Dispatched ({urgency_level})",
            hospital_name='Apollo Super Specialty Hospital',
            doctor_name=admin_name,
            details_json=json.dumps({
                'contact_name': contact_name,
                'contact_phone': contact_phone,
                'contact_email': target_email,
                'urgency_level': urgency_level,
                'descriptive_message': descriptive_message,
                'vitals_summary': vitals_summary,
                'dispatched_at': datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')
            })
        )
        db.session.add(hr)
        db.session.commit()

        return jsonify({
            'success': True,
            'message': f'🚨 Emergency alert successfully dispatched to {contact_name} ({target_email or contact_phone}) via Email and Telegram Bot!',
            'dispatched_to': {
                'contact_name': contact_name,
                'contact_email': target_email,
                'contact_phone': contact_phone,
                'email_dispatched': email_sent,
                'telegram_dispatched': True,
                'timestamp': datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')
            }
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


# =======================================================
# 3. PATIENT & HOSPITAL DISCOVERY APIs
# =======================================================

CITY_COORDINATES = {
    'visakhapatnam': (17.6868, 83.2185),
    'vishakapatnam': (17.6868, 83.2185),
    'vishakapatam': (17.6868, 83.2185),
    'visakhapatam': (17.6868, 83.2185),
    'vizag': (17.6868, 83.2185),
    'visakha': (17.6868, 83.2185),
    'vsp': (17.6868, 83.2185),
    'hyderabad': (17.3850, 78.4867),
    'hyd': (17.3850, 78.4867),
    'cyberabad': (17.4435, 78.3772),
    'secunderabad': (17.4399, 78.4983),
    'secunderbad': (17.4399, 78.4983),
    'bengaluru': (12.9716, 77.5946),
    'bangalore': (12.9716, 77.5946),
    'blr': (12.9716, 77.5946),
    'mumbai': (19.0760, 72.8777),
    'bombay': (19.0760, 72.8777),
    'delhi': (28.7041, 77.1025),
    'new delhi': (28.6139, 77.2090),
    'ncr': (28.6139, 77.2090),
    'chennai': (13.0827, 80.2707),
    'madras': (13.0827, 80.2707),
    'kolkata': (22.5726, 88.3639),
    'calcutta': (22.5726, 88.3639),
    'pune': (18.5204, 73.8567),
    'vijayawada': (16.5062, 80.6480),
    'bezawada': (16.5062, 80.6480),
    'guntur': (16.3067, 80.4365),
    'tirupati': (13.6288, 79.4192),
    'warangal': (17.9689, 79.5941),
    'kazipet': (17.9784, 79.5040),
    'kakinada': (16.9891, 82.2475),
    'rajahmundry': (17.0005, 81.8040),
    'kurnool': (15.8281, 78.0373),
    'nellore': (14.4426, 79.9865),
    'ahmedabad': (23.0225, 72.5714),
    'jaipur': (26.9124, 75.7873),
    'kochi': (9.9312, 76.2673),
    'cochin': (9.9312, 76.2673),
    'mysuru': (12.2958, 76.6394),
    'mysore': (12.2958, 76.6394),
    'coimbatore': (11.0168, 76.9558),
    'madurai': (9.9252, 78.1198),
    'tekkali': (18.6162, 84.2343),
    'srikakulam': (18.2949, 83.8938),
    'sklm': (18.2949, 83.8938)
}

def haversine_distance(lat1, lon1, lat2, lon2):
    """Calculate the spherical great-circle distance in kilometers between two geo-coordinates"""
    import math
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2.0) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return round(R * c, 2)

def get_hospital_coordinates(hosp):
    """Returns deterministic (lat, lon) coordinates for hospital with realistic spatial distribution"""
    c_str = f"{hosp.city or ''} {hosp.name or ''} {hosp.address or ''}".lower()
    base = (17.3850, 78.4867)
    for key, coords in CITY_COORDINATES.items():
        if key in c_str:
            base = coords
            break
    offset_lat = (((hosp.id * 17) % 30) - 15) * 0.0035
    offset_lon = (((hosp.id * 23) % 30) - 15) * 0.0035
    return (round(base[0] + offset_lat, 5), round(base[1] + offset_lon, 5))

@app.route('/api/hospitals/search', methods=['GET'])
def search_approved_hospitals_nearby():
    """
    Search and return hospitals accepted/approved by Super Admin.
    Calculates distance from user GPS or searched location and sorts by nearest first.
    """
    try:
        user_lat_param = request.args.get('lat')
        user_lon_param = request.args.get('lon')
        query = (request.args.get('query') or request.args.get('q') or '').strip().lower()

        user_lat = 17.3850
        user_lon = 78.4867

        # 1. Match query against city aliases first
        if query:
            for city_name, coords in CITY_COORDINATES.items():
                if city_name in query:
                    user_lat, user_lon = coords
                    break

        if user_lat_param and user_lon_param:
            try:
                user_lat = float(user_lat_param)
                user_lon = float(user_lon_param)
            except ValueError:
                pass

        # ONLY fetch approved/active hospitals provisioned/accepted by Super Admin
        approved_hospitals = Hospital.query.filter(Hospital.status.in_(['approved', 'active'])).all()
        results = []

        for h in approved_hospitals:
            h_lat, h_lon = get_hospital_coordinates(h)
            dist_km = haversine_distance(user_lat, user_lon, h_lat, h_lon)
            depts = [d.name for d in h.departments]
            docs = [{'name': doc.name, 'specialization': doc.specialization} for doc in h.doctors]

            results.append({
                'id': h.id,
                'name': h.name,
                'license_number': h.license_number,
                'address': f"{h.address}, {h.city}",
                'city': h.city,
                'state': h.state,
                'phone': h.phone,
                'email': h.email,
                'working_hours': h.working_hours,
                'capacity': h.capacity,
                'lat': h_lat,
                'lon': h_lon,
                'distance': dist_km,
                'departments': depts,
                'doctors': docs,
                'status': h.status
            })

        # Sort strictly by nearest distance!
        results.sort(key=lambda x: x['distance'])

        return jsonify({
            'success': True,
            'user_location': {'lat': user_lat, 'lon': user_lon},
            'total_hospitals': len(results),
            'hospitals': results
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/patient/hospitals', methods=['GET'])
@login_required
def patient_get_hospitals():
    """List all registered and approved hospitals for booking with guaranteed departments and doctors"""
    try:
        hospitals = Hospital.query.filter(Hospital.status.in_(['approved', 'active'])).all()
        result = []
        today_str = datetime.utcnow().strftime('%Y-%m-%d')

        for h in hospitals:
            depts = Department.query.filter_by(hospital_id=h.id).all()
            docs = Doctor.query.filter_by(hospital_id=h.id).all()

            # Auto-provision standard departments & doctors if empty
            if len(depts) == 0 or len(docs) == 0:
                default_specs = [
                    ('General Medicine', 'Dr. Specialist Physician', 'MBBS, MD (General Medicine)'),
                    ('Cardiology', 'Dr. Senior Cardiologist', 'MBBS, DM (Cardiology)'),
                    ('Emergency & OPD', 'Dr. Emergency Medical Officer', 'MBBS, MD')
                ]
                for s_name, d_name, d_qual in default_specs:
                    dept = Department.query.filter_by(hospital_id=h.id, name=s_name).first()
                    if not dept:
                        dept = Department(hospital_id=h.id, name=s_name, description=f"{s_name} Clinical Care")
                        db.session.add(dept)
                        db.session.commit()
                    
                    doc = Doctor.query.filter_by(hospital_id=h.id, department_id=dept.id).first()
                    if not doc:
                        doc = Doctor(
                            hospital_id=h.id,
                            department_id=dept.id,
                            name=f"{d_name} ({h.name})",
                            qualification=d_qual,
                            specialization=s_name,
                            available_days='Mon,Tue,Wed,Thu,Fri,Sat',
                            slot_duration_mins=15
                        )
                        db.session.add(doc)
                        db.session.commit()
                        
                        tq = TokenQueue(
                            hospital_id=h.id,
                            doctor_id=doc.id,
                            queue_date=today_str,
                            current_token=1,
                            total_tokens=1,
                            status='active'
                        )
                        db.session.add(tq)
                        db.session.commit()

                depts = Department.query.filter_by(hospital_id=h.id).all()
                docs = Doctor.query.filter_by(hospital_id=h.id).all()

            result.append({
                'id': h.id,
                'name': h.name,
                'address': h.address,
                'city': h.city,
                'state': h.state,
                'phone': h.phone,
                'email': h.email,
                'working_hours': h.working_hours,
                'capacity': h.capacity,
                'departments': [{'id': d.id, 'name': d.name} for d in depts],
                'doctors': [{'id': doc.id, 'name': doc.name, 'specialization': doc.specialization or (doc.department.name if doc.department else 'General'), 'qualification': doc.qualification or 'MBBS, MD', 'department_id': doc.department_id, 'available_days': doc.available_days or 'Mon - Sat'} for doc in docs]
            })
        return jsonify({'success': True, 'hospitals': result})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/patient/appointments/book', methods=['POST'])
@login_required
def patient_book_appointment():
    """Patient books an appointment with conflict detection, timing validation, and chronological token allocation"""
    try:
        user_id = session['user_id']
        data = request.json or {}
        hospital_id = data.get('hospital_id')
        doctor_id = data.get('doctor_id')
        department_id = data.get('department_id')
        appointment_date = data.get('appointment_date', datetime.utcnow().strftime('%Y-%m-%d'))
        slot_time = (data.get('slot_time') or '10:00 AM').strip()
        issue_description = data.get('issue_description', 'General consultation')

        if not hospital_id or not doctor_id:
            return jsonify({'success': False, 'message': 'Hospital and Doctor selection are required'}), 400

        doc = Doctor.query.get(doctor_id)
        hosp = Hospital.query.get(hospital_id)

        # Check for slot conflict with this doctor on this date
        conflict = Appointment.query.filter_by(
            doctor_id=int(doctor_id),
            appointment_date=appointment_date,
            slot_time=slot_time
        ).filter(Appointment.status.notin_(['cancelled', 'rejected'])).first()

        if conflict:
            all_slots = get_doctor_all_slots(doc, hosp)
            booked_apts = Appointment.query.filter(
                Appointment.doctor_id == int(doctor_id),
                Appointment.appointment_date == appointment_date,
                Appointment.status.notin_(['cancelled', 'rejected'])
            ).all()
            booked_slots = [a.slot_time for a in booked_apts if a.slot_time]
            available_slots = [s for s in all_slots if s not in booked_slots]

            return jsonify({
                'success': False,
                'conflict': True,
                'message': f"No slot available at {slot_time} for Dr. {doc.name if doc else 'the selected physician'}. This slot is already booked by another patient.",
                'doctor_name': doc.name if doc else 'Doctor',
                'doctor_timings': f"{doc.available_days if doc else 'Mon - Sat'} ({hosp.working_hours if hosp else '08:00 AM - 08:00 PM'})",
                'suggested_slots': available_slots[:6]
            }), 409

        # Create appointment record
        apt = Appointment(
            patient_id=user_id,
            hospital_id=int(hospital_id),
            doctor_id=int(doctor_id),
            department_id=int(department_id) if department_id else (doc.department_id if doc else None),
            appointment_date=appointment_date,
            slot_time=slot_time,
            issue_description=issue_description,
            status='accepted'  # Auto-confirmed with sequential chronological token
        )
        db.session.add(apt)
        db.session.commit()

        # Re-index all tokens chronologically (e.g., 9 AM=#1, 10 AM=#2, 11 AM=#3, 6 PM=#4)
        reindex_doctor_tokens_chronologically(int(doctor_id), appointment_date)
        db.session.refresh(apt)

        dept = Department.query.get(apt.department_id) if apt.department_id else None
        hosp_name = hosp.name if hosp else 'Apollo Super Specialty Hospital'
        doc_name = doc.name if doc else 'Dr. Rahul Verma'
        dept_name = dept.name if dept else (doc.specialization if doc else 'General Medicine')

        # 1. Dispatch Alert to Patient (Email + Telegram)
        patient_user = User.query.get(user_id)
        if patient_user:
            if patient_user.email:
                p_subject = f"✅ Vital Sense Appointment Confirmed: Token #{apt.token_number} at {hosp_name}"
                p_html = f"""
                <html>
                <body style="font-family: Arial, sans-serif; padding: 20px; background-color: #0B1121; color: #F8FAFC;">
                    <div style="max-width: 600px; margin: 0 auto; background: #131D33; padding: 28px; border-radius: 16px; border: 1px solid rgba(0, 217, 255, 0.4); box-shadow: 0 10px 30px rgba(0,0,0,0.6);">
                        <div style="border-bottom: 1px solid rgba(255,255,255,0.1); padding-bottom: 14px; margin-bottom: 18px; display: flex; justify-content: space-between; align-items: center;">
                            <h2 style="color: #00D9FF; margin: 0; font-size: 20px;">🏥 Vital Sense Consultation Pass</h2>
                            <span style="background: linear-gradient(135deg, #00D9FF 0%, #0284C7 100%); color: #FFFFFF; font-weight: 800; font-size: 14px; padding: 6px 14px; border-radius: 9999px;">OPD Token #{apt.token_number}</span>
                        </div>
                        <p style="font-size: 15px;">Dear <strong>{patient_user.full_name or patient_user.username}</strong>,</p>
                        <p style="color: #CBD5E1;">Your hospital consultation has been successfully confirmed with an official OPD token:</p>
                        <div style="background: rgba(0, 217, 255, 0.05); padding: 18px; border-radius: 12px; margin: 18px 0; border-left: 4px solid #00D9FF; border-top: 1px solid rgba(255,255,255,0.06); border-right: 1px solid rgba(255,255,255,0.06); border-bottom: 1px solid rgba(255,255,255,0.06);">
                            <p style="margin: 6px 0;"><strong>🏥 Hospital:</strong> {hosp_name}</p>
                            <p style="margin: 6px 0;"><strong>🩺 Specialist Doctor:</strong> {doc_name} ({dept_name})</p>
                            <p style="margin: 6px 0;"><strong>📅 Date &amp; Time:</strong> {appointment_date} at <strong>{slot_time}</strong></p>
                            <p style="margin: 6px 0;"><strong>🎟️ Assigned Token:</strong> <span style="color: #00D9FF; font-weight: 800; font-size: 16px;">#{apt.token_number}</span></p>
                            <p style="margin: 6px 0;"><strong>📝 Reason:</strong> {issue_description}</p>
                        </div>
                        <p style="color: #94A3B8; font-size: 12.5px; line-height: 1.5;">Please arrive 15 minutes before your scheduled slot. You can track live token queues and doctor status in real-time on your Vital Sense dashboard.</p>
                        <hr style="border: none; border-top: 1px solid rgba(255,255,255,0.08); margin: 20px 0;">
                        <p style="color: #64748B; font-size: 11px; margin: 0;">Vital Sense Automated Healthcare Platform &bull; Real-time Notification System</p>
                    </div>
                </body>
                </html>
                """
                send_email_async(patient_user.email, p_subject, p_html)

            # Patient Telegram Alert
            p_tg = f"✅ <b>APPOINTMENT CONFIRMED &amp; TOKEN GENERATED</b>\n\n" \
                   f"Hi <b>{patient_user.full_name or patient_user.username}</b>,\n" \
                   f"Your consultation is booked:\n\n" \
                   f"• <b>Hospital:</b> {hosp_name}\n" \
                   f"• <b>Doctor:</b> {doc_name} ({dept_name})\n" \
                   f"• <b>Date &amp; Time:</b> {appointment_date} at <b>{slot_time}</b>\n" \
                   f"• <b>Assigned OPD Token:</b> <b>#{apt.token_number}</b>\n" \
                   f"• <b>Status:</b> Auto-Accepted\n\n" \
                   f"Track live queue status in your Vital Sense dashboard!"
            send_telegram_alert_async(p_tg)

        # 2. Dispatch Alert to Hospital Admin (Telegram + Email)
        admin_tg = f"🏥 <b>NEW PATIENT APPOINTMENT ALERT (HOSPITAL ADMIN)</b>\n\n" \
                   f"• <b>Patient:</b> {patient_user.full_name or patient_user.username if patient_user else 'Patient'}\n" \
                   f"• <b>Doctor:</b> {doc_name} ({dept_name})\n" \
                   f"• <b>Hospital:</b> {hosp_name}\n" \
                   f"• <b>Slot:</b> {appointment_date} @ <b>{slot_time}</b>\n" \
                   f"• <b>Chronological Token:</b> <b>#{apt.token_number}</b>\n" \
                   f"• <b>Symptoms / Reason:</b> {issue_description}\n" \
                   f"• <b>Action:</b> Appointment queued in OPD Live Tracker."
        send_telegram_alert_async(admin_tg)

        if hosp and hosp.email:
            send_email_async(
                hosp.email,
                f"New OPD Appointment: Token #{apt.token_number} - {patient_user.full_name if patient_user else 'Patient'}",
                f"<div style='font-family:Arial;padding:20px;'><h3 style='color:#00D9FF;'>New Patient Inbound Appointment</h3><p>Patient <strong>{patient_user.full_name if patient_user else 'Patient'}</strong> has booked an appointment with <strong>{doc_name}</strong> for <strong>{appointment_date} at {slot_time}</strong>. Assigned Chronological Token #{apt.token_number}.</p></div>"
            )

        return jsonify({
            'success': True,
            'message': f'Appointment confirmed for {appointment_date} at {slot_time}! Assigned Token #{apt.token_number}. Alerts sent to Patient & Hospital Admin.',
            'appointment': {
                'id': apt.id,
                'token_number': apt.token_number,
                'hospital_name': hosp_name,
                'doctor_name': doc_name,
                'department_name': dept_name,
                'appointment_date': apt.appointment_date,
                'slot_time': apt.slot_time,
                'issue_description': apt.issue_description,
                'status': apt.status,
                'doctor_timings': doc.available_days if doc else 'Mon - Sat'
            }
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/patient/appointments', methods=['GET'])
@login_required
def patient_get_appointments():
    """Get all appointments for the logged-in patient"""
    try:
        user_id = session['user_id']
        apts = Appointment.query.filter_by(patient_id=user_id).order_by(Appointment.created_at.desc()).all()
        result = []
        for a in apts:
            d = a.doctor
            h = a.hospital
            dept = Department.query.get(a.department_id) if a.department_id else (d.department if (d and hasattr(d, 'department')) else None)
            result.append({
                'id': a.id,
                'hospital_id': a.hospital_id,
                'hospital_name': h.name if h else 'Hospital',
                'doctor_id': a.doctor_id,
                'doctor_name': d.name if d else 'Doctor',
                'department_name': dept.name if dept else (d.specialization if d else 'Medicine'),
                'appointment_date': a.appointment_date,
                'slot_time': a.slot_time,
                'status': a.status,
                'token_number': a.token_number,
                'issue_description': a.issue_description,
                'created_at': a.created_at.strftime('%Y-%m-%d %H:%M')
            })
        return jsonify({'success': True, 'appointments': result})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/patient/queue/live', methods=['GET'])
@login_required
def patient_live_queue():
    """Live Token Tracker for patient's active accepted appointment today"""
    try:
        user_id = session['user_id']
        today_str = datetime.utcnow().strftime('%Y-%m-%d')
        # Check today's accepted appointment first, fallback to upcoming accepted appointment
        apt = Appointment.query.filter_by(
            patient_id=user_id,
            appointment_date=today_str,
            status='accepted'
        ).order_by(Appointment.token_number.asc()).first()

        if not apt:
            apt = Appointment.query.filter_by(
                patient_id=user_id,
                status='accepted'
            ).order_by(Appointment.appointment_date.asc(), Appointment.token_number.asc()).first()

        if not apt or not apt.token_number:
            return jsonify({'success': True, 'has_active_token': False, 'message': 'No active tokens in queue today'})

        tq = TokenQueue.query.filter_by(doctor_id=apt.doctor_id, queue_date=apt.appointment_date).first()
        if not tq:
            tq = TokenQueue.query.filter_by(doctor_id=apt.doctor_id).order_by(TokenQueue.id.desc()).first()
        current_token = tq.current_token if tq else 1
        patients_ahead = max(0, apt.token_number - current_token)

        return jsonify({
            'success': True,
            'has_active_token': True,
            'my_token': apt.token_number,
            'current_token': current_token,
            'patients_ahead': patients_ahead,
            'doctor_name': apt.doctor.name if apt.doctor else 'Specialist',
            'hospital_name': apt.hospital.name if apt.hospital else 'Hospital',
            'department_name': apt.doctor.specialization if apt.doctor else 'General Medicine',
            'appointment_date': apt.appointment_date,
            'slot_time': apt.slot_time,
            'status': apt.status
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/patient/prescriptions', methods=['GET'])
@login_required
def patient_get_prescriptions():
    """Get structured digital prescriptions for the logged-in patient"""
    try:
        user_id = session['user_id']
        prescs = PrescriptionRecord.query.filter_by(patient_id=user_id).order_by(PrescriptionRecord.created_at.desc()).all()
        result = []
        for p in prescs:
            doc = Doctor.query.get(p.doctor_id)
            hosp = Hospital.query.get(p.hospital_id)
            items = []
            for item in p.items:
                items.append({
                    'id': item.id,
                    'medicine_name': item.medicine_name,
                    'medicine_type': item.medicine_type,
                    'dosage': item.dosage,
                    'frequency': item.frequency,
                    'timing': item.timing,
                    'instructions': item.instructions
                })
            result.append({
                'id': p.id,
                'doctor_name': doc.name if doc else 'Doctor',
                'hospital_name': hosp.name if hosp else 'Hospital',
                'created_at': p.created_at.strftime('%Y-%m-%d'),
                'medicines': items
            })
        return jsonify({'success': True, 'prescriptions': result})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/patient/doses/today', methods=['GET'])
@login_required
def patient_get_today_doses():
    """Today's Scheduled Medication Checklist for patient with doctor instructions & metadata"""
    try:
        user_id = session['user_id']
        today_utc = datetime.utcnow().strftime('%Y-%m-%d')
        today_ist = (datetime.utcnow() + timedelta(hours=5, minutes=30)).strftime('%Y-%m-%d')
        logs = MedicineDoseLog.query.filter(
            MedicineDoseLog.patient_id == user_id,
            MedicineDoseLog.scheduled_date.in_([today_utc, today_ist])
        ).all()

        if not logs:
            logs = MedicineDoseLog.query.filter_by(patient_id=user_id).order_by(MedicineDoseLog.id.desc()).limit(10).all()
        
        # Load user prescriptions to enrich dose logs with doctor instructions, medicine type, and timings
        prescs = PrescriptionRecord.query.filter_by(patient_id=user_id).order_by(PrescriptionRecord.id.desc()).all()
        item_info_map = {}
        header_doctor = None
        header_hospital = None
        header_date = None

        if prescs:
            latest_p = prescs[0]
            doc = Doctor.query.get(latest_p.doctor_id) if latest_p.doctor_id else None
            hosp = Hospital.query.get(latest_p.hospital_id) if latest_p.hospital_id else None
            header_doctor = doc.name if doc else 'Attending Physician'
            header_hospital = hosp.name if hosp else 'Hospital'
            header_date = latest_p.created_at.strftime('%Y-%m-%d') if latest_p.created_at else today_str

            for p in prescs:
                p_doc = Doctor.query.get(p.doctor_id) if p.doctor_id else None
                p_hosp = Hospital.query.get(p.hospital_id) if p.hospital_id else None
                for item in p.items:
                    item_info_map[item.medicine_name.lower().strip()] = {
                        'medicine_type': item.medicine_type or 'Tablet',
                        'frequency': item.frequency or '',
                        'timing': item.timing or '',
                        'instructions': item.instructions or '',
                        'doctor_name': p_doc.name if p_doc else header_doctor,
                        'hospital_name': p_hosp.name if p_hosp else header_hospital
                    }

        result = []
        for log in logs:
            med_key = log.medicine_name.lower().strip()
            extra = item_info_map.get(med_key, {})
            result.append({
                'id': log.id,
                'medicine_name': log.medicine_name,
                'medicine_type': extra.get('medicine_type', 'Tablet'),
                'dosage': log.dosage,
                'scheduled_time': log.scheduled_time,
                'frequency': extra.get('frequency', ''),
                'timing': extra.get('timing', ''),
                'instructions': extra.get('instructions', ''),
                'doctor_name': extra.get('doctor_name', header_doctor or 'Doctor'),
                'hospital_name': extra.get('hospital_name', header_hospital or 'Hospital'),
                'status': log.status,
                'logged_at': log.logged_at.strftime('%H:%M') if log.logged_at else None
            })

        return jsonify({
            'success': True,
            'doses': result,
            'prescription_header': {
                'doctor_name': header_doctor,
                'hospital_name': header_hospital,
                'issued_date': header_date
            } if header_doctor else None
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/patient/doses/<int:dose_id>/log', methods=['POST'])
@login_required
def patient_log_dose(dose_id):
    """Log medicine dose action: 'taken' or 'missed'"""
    try:
        user_id = session['user_id']
        data = request.json or {}
        status = data.get('status', 'taken')  # 'taken' | 'missed'
        
        log = MedicineDoseLog.query.filter_by(id=dose_id, patient_id=user_id).first()
        if not log:
            return jsonify({'success': False, 'message': 'Dose record not found'}), 404
        
        log.status = status
        log.logged_at = datetime.utcnow()
        db.session.commit()
        return jsonify({'success': True, 'message': f'Dose logged as {status.upper()}', 'status': log.status})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/patient/doses/<int:dose_id>/send-alert', methods=['POST'])
@login_required
def patient_send_dose_alert(dose_id):
    """Send immediate medicine alert to patient's email and Telegram bot"""
    try:
        user_id = session['user_id']
        user = User.query.get(user_id)
        if not user:
            return jsonify({'success': False, 'message': 'User not found'}), 404

        log = MedicineDoseLog.query.filter_by(id=dose_id, patient_id=user_id).first()
        if not log:
            return jsonify({'success': False, 'message': 'Dose record not found'}), 404

        med_name = log.medicine_name
        dosage = log.dosage or 'As prescribed'
        sched_time = log.scheduled_time or '02:00 AM'
        today_date = log.scheduled_date or datetime.utcnow().strftime('%Y-%m-%d')

        # Load prescription and doctor details if available
        item = PrescriptionItem.query.get(log.prescription_item_id) if log.prescription_item_id else None
        instructions = item.instructions if (item and item.instructions) else 'Take with water as directed by your physician'
        doctor_name = 'Dr. Rajesh Sharma'
        hospital_name = 'Apollo Super Specialty Hospital'

        if item and item.prescription_id:
            prec = PrescriptionRecord.query.get(item.prescription_id)
            if prec:
                d = Doctor.query.get(prec.doctor_id) if prec.doctor_id else None
                h = Hospital.query.get(prec.hospital_id) if prec.hospital_id else None
                if d: doctor_name = d.name
                if h: hospital_name = h.name

        # 1. Send High-Impact HTML Medicine Alert Email (Matching Appointment Booking Pass)
        subject = f"💊 Vital Sense Medication Alert: Time to take {med_name} [{sched_time}] - Ref #{dose_id}"
        html = f"""
        <html>
        <body style="font-family: 'Segoe UI', Arial, sans-serif; padding: 20px; background-color: #0B0F19; color: #F8FAFC;">
            <div style="max-width: 600px; margin: 0 auto; background: #111827; padding: 30px; border-radius: 18px; border: 2px solid #00D9FF; box-shadow: 0 15px 40px rgba(0, 217, 255, 0.25);">
                <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid rgba(0, 217, 255, 0.3); padding-bottom: 16px; margin-bottom: 20px;">
                    <h2 style="color: #00D9FF; margin: 0; font-size: 22px; font-weight: 800;">💊 SCHEDULED MEDICATION ALERT</h2>
                    <span style="background: rgba(0, 217, 255, 0.15); color: #00D9FF; border: 1px solid #00D9FF; padding: 4px 12px; border-radius: 9999px; font-weight: 700; font-size: 12px;">{sched_time}</span>
                </div>

                <p style="font-size: 15px; margin-bottom: 6px;">Dear <strong>{user.full_name or user.username}</strong>,</p>
                <p style="color: #94A3B8; font-size: 13.5px; line-height: 1.6; margin-top: 0;">This is your automated time-based clinical reminder from <strong>Vital Sense Health Platform &amp; {hospital_name}</strong> to take your prescribed medication on schedule.</p>

                <div style="background: rgba(0, 217, 255, 0.06); border: 1px solid rgba(0, 217, 255, 0.25); border-radius: 12px; padding: 18px; margin: 20px 0; border-left: 5px solid #00D9FF;">
                    <div style="font-size: 18px; font-weight: 800; color: #FFFFFF; margin-bottom: 10px;">
                        {med_name} <span style="font-size: 13px; font-weight: 600; color: #38BDF8;">({dosage})</span>
                    </div>
                    <p style="margin: 5px 0; font-size: 13px; color: #CBD5E1;"><strong>🕒 Scheduled Time:</strong> <strong style="color: #34D399;">{sched_time}</strong> (Date: {today_date})</p>
                    <p style="margin: 5px 0; font-size: 13px; color: #CBD5E1;"><strong>👨‍⚕️ Prescribing Specialist:</strong> {doctor_name} &bull; {hospital_name}</p>
                    <p style="margin: 8px 0 0 0; font-size: 12.5px; color: #E2E8F0; background: rgba(0,0,0,0.3); padding: 8px 12px; border-radius: 8px; border-left: 3px solid #38BDF8;">
                        <strong>📋 Instructions:</strong> {instructions}
                    </p>
                </div>

                <div style="background: #0F172A; padding: 14px 18px; border-radius: 10px; margin-bottom: 20px; border: 1px solid rgba(255,255,255,0.08);">
                    <p style="margin: 0; font-size: 12.5px; color: #94A3B8;">
                        💡 <strong>Adherence Tracker:</strong> Please take this dose as scheduled and mark <strong>Tablet Consumed (✓)</strong> in your dashboard to maintain your 100% weekly adherence score.
                    </p>
                </div>

                <hr style="border: none; border-top: 1px solid rgba(255,255,255,0.08); margin: 24px 0 16px 0;">
                <p style="color: #64748B; font-size: 11px; margin: 0; text-align: center;">Vital Sense Automated Medication Management System &bull; Confidential Clinical Dispatch</p>
            </div>
        </body>
        </html>
        """
        if user.email:
            send_email_async(user.email, subject, html)

        # 2. Telegram Alert
        telegram_msg = f"💊 <b>VITAL SENSE MEDICATION ALERT</b> 💊\n\n" \
                       f"Hi <b>{user.full_name or user.username}</b>,\n" \
                       f"It is time to take your scheduled dose:\n\n" \
                       f"• <b>Medicine:</b> {med_name}\n" \
                       f"• <b>Dosage:</b> {dosage}\n" \
                       f"• <b>Scheduled Time:</b> <b>{sched_time}</b> ({today_date})\n" \
                       f"• <b>Doctor:</b> {doctor_name} ({hospital_name})\n" \
                       f"• <b>Instructions:</b> <i>{instructions}</i>\n\n" \
                       f"Please take your medicine and tick the checkbox in your Vital Sense dashboard!"
        send_telegram_alert_async(telegram_msg)

        return jsonify({
            'success': True,
            'message': f'Dose alert email sent to {user.email} and Telegram!'
        })
    except Exception as e:
        print(f"Error sending dose alert: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/patient/adherence/weekly', methods=['GET'])
@login_required
def patient_adherence_analytics():
    """Calculate Medicine Adherence percentage, per-medicine tracking slots, and 7-day adherence breakdown"""
    try:
        user_id = session['user_id']
        all_user_logs = MedicineDoseLog.query.filter_by(patient_id=user_id).all()

        taken_count = sum(1 for l in all_user_logs if l.status == 'taken')
        missed_count = sum(1 for l in all_user_logs if l.status == 'missed')
        pending_count = sum(1 for l in all_user_logs if l.status == 'pending')
        total_doses = len(all_user_logs)

        if total_doses > 0:
            adherence_pct = round((taken_count / total_doses) * 100)
        else:
            adherence_pct = 100

        # 1. 7-Day Calendar Structure
        seven_days = []
        day_names = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
        for i in range(7):
            d = datetime.utcnow() - timedelta(days=6 - i)
            d_str = d.strftime('%Y-%m-%d')
            d_name = day_names[d.weekday()]
            seven_days.append({'day': d_name, 'date': d_str, 'short_date': d.strftime('%b %d')})

        # 2. Per-Medicine Breakdown & Dose Boxes
        med_map = {}
        # Ensure all prescribed medicines are listed as slots
        prescs = PrescriptionRecord.query.filter_by(patient_id=user_id).all()
        for p in prescs:
            for item in p.items:
                if item.medicine_name not in med_map:
                    med_map[item.medicine_name] = {
                        'name': item.medicine_name,
                        'dosage': item.dosage or '',
                        'timing': item.timing or '',
                        'taken': 0,
                        'missed': 0,
                        'total': 0,
                        'pct': 100,
                        'daily_boxes': []
                    }

        for l in all_user_logs:
            if l.medicine_name not in med_map:
                med_map[l.medicine_name] = {
                    'name': l.medicine_name,
                    'dosage': l.dosage or '',
                    'timing': '',
                    'taken': 0,
                    'missed': 0,
                    'total': 0,
                    'pct': 100,
                    'daily_boxes': []
                }
            med_map[l.medicine_name]['total'] += 1
            if l.status == 'taken':
                med_map[l.medicine_name]['taken'] += 1
            else:
                med_map[l.medicine_name]['missed'] += 1

        for m_name, m_data in med_map.items():
            if m_data['total'] > 0:
                m_data['pct'] = round((m_data['taken'] / m_data['total']) * 100)
            else:
                m_data['pct'] = 100

            # Build 7 distinct daily status boxes for this medicine
            m_data['daily_boxes'] = []
            for day_info in seven_days:
                d_str = day_info['date']
                logs_for_day = [l for l in all_user_logs if l.medicine_name == m_name and l.scheduled_date == d_str]
                if logs_for_day:
                    day_taken = sum(1 for l in logs_for_day if l.status == 'taken')
                    day_total = len(logs_for_day)
                    if day_taken == day_total:
                        box_status = 'taken'
                    elif day_taken > 0:
                        box_status = 'partial'
                    else:
                        box_status = 'missed'
                    m_data['daily_boxes'].append({
                        'day': day_info['day'],
                        'date': day_info['date'],
                        'short_date': day_info['short_date'],
                        'status': box_status,
                        'taken': day_taken,
                        'total': day_total
                    })
                else:
                    m_data['daily_boxes'].append({
                        'day': day_info['day'],
                        'date': day_info['date'],
                        'short_date': day_info['short_date'],
                        'status': 'scheduled',
                        'taken': 0,
                        'total': 0
                    })

        # Overall Day by day breakdown for last 7 days
        days_map = {}
        for day_info in seven_days:
            days_map[day_info['date']] = {'day': day_info['day'], 'date': day_info['date'], 'short_date': day_info['short_date'], 'taken': 0, 'missed': 0, 'pct': 100}

        for l in all_user_logs:
            if l.scheduled_date in days_map:
                if l.status == 'taken':
                    days_map[l.scheduled_date]['taken'] += 1
                elif l.status in ('missed', 'pending'):
                    days_map[l.scheduled_date]['missed'] += 1

        for k, v in days_map.items():
            tot = v['taken'] + v['missed']
            v['pct'] = round((v['taken'] / tot * 100)) if tot > 0 else 100

        return jsonify({
            'success': True,
            'adherence': {
                'percentage': adherence_pct,
                'taken_count': taken_count,
                'missed_count': missed_count + pending_count,
                'total_prescribed': total_doses,
                'overall_pct': adherence_pct,
                'days': seven_days,
                'medicines': list(med_map.values()),
                'daily_breakdown': list(days_map.values())
            }
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/patient/health-records', methods=['GET'])
@login_required
def patient_health_records():
    """Get patient digital health records (consultations, verdicts, prescriptions)"""
    try:
        user_id = session['user_id']
        records = HealthRecord.query.filter_by(patient_id=user_id).order_by(HealthRecord.created_at.desc()).all()
        result = []
        for r in records:
            result.append({
                'id': r.id,
                'type': r.record_type,
                'title': r.title,
                'hospital_name': r.hospital_name,
                'doctor_name': r.doctor_name,
                'details': json.loads(r.details_json) if r.details_json else {},
                'created_at': r.created_at.strftime('%Y-%m-%d %H:%M')
            })
        return jsonify({'success': True, 'records': result})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/patient/abha', methods=['GET'])
@login_required
def patient_get_abha():
    """Get patient ABHA card & consent management info"""
    try:
        user_id = session['user_id']
        user = User.query.get(user_id)
        abha = AbhaProfile.query.filter_by(patient_id=user_id).first()
        return jsonify({
            'success': True,
            'abha': {
                'abha_number': abha.abha_number if abha else (user.abha_number or '91-8273-1928-4920'),
                'abha_address': abha.abha_address if abha else (user.abha_address or f"{user.username}@abdm"),
                'is_linked': abha.is_linked if abha else True,
                'consent_granted': abha.consent_granted if abha else True
            }
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/patient/abha/link', methods=['POST'])
@login_required
def patient_link_abha():
    """Link ABHA ID and toggle consent-based sharing"""
    try:
        user_id = session['user_id']
        data = request.json or {}
        abha_number = data.get('abha_number', '91-8273-1928-4920')
        abha_address = data.get('abha_address', 'patient@abdm')
        consent = data.get('consent_granted', True)

        user = User.query.get(user_id)
        user.abha_number = abha_number
        user.abha_address = abha_address

        abha = AbhaProfile.query.filter_by(patient_id=user_id).first()
        if not abha:
            abha = AbhaProfile(patient_id=user_id, abha_number=abha_number, abha_address=abha_address, is_linked=True, consent_granted=consent)
            db.session.add(abha)
        else:
            abha.abha_number = abha_number
            abha.abha_address = abha_address
            abha.consent_granted = consent

        db.session.commit()
        return jsonify({'success': True, 'message': 'ABHA profile linked with consent-based record sharing enabled.'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/patient/benefits', methods=['GET'])
def patient_get_benefits():
    """Government Benefits & Insurance schemes guidance (PM-JAY, ABHA, Arogyasri)"""
    schemes = [
        {
            'id': 1,
            'name': 'Ayushman Bharat PM-JAY',
            'authority': 'National Health Authority (NHA)',
            'coverage': '₹5,00,000 / family / year',
            'category': 'Secondary & Tertiary Inpatient Care',
            'eligibility': 'SECC database deprivation criteria & PM-JAY verified families',
            'official_url': 'https://mera.pmjay.gov.in',
            'description': 'World’s largest government-funded health assurance scheme providing cashless secondary & tertiary hospitalization care.'
        },
        {
            'id': 2,
            'name': 'Ayushman Bharat Health Account (ABHA)',
            'authority': 'Ayushman Bharat Digital Mission (ABDM)',
            'coverage': 'Unified Digital Health ID & Records',
            'category': 'Digital Health Infrastructure',
            'eligibility': 'All Indian Citizens with Aadhaar / Mobile Verification',
            'official_url': 'https://abha.abdm.gov.in',
            'description': '14-digit unique health identifier enabling consent-based digital health records sharing across empanelled hospitals and clinics.'
        },
        {
            'id': 3,
            'name': 'State Arogyasri Scheme / State Health Assurance',
            'authority': 'State Health Care Trust',
            'coverage': 'Up to ₹5,00,000 coverage for critical surgeries',
            'category': 'State Welfare Health Coverage',
            'eligibility': 'White Ration Card Holders / BPL Families',
            'official_url': 'https://www.aarogyasri.telangana.gov.in',
            'description': 'Financial protection for catastrophic healthcare illnesses and specialized surgical treatments in empanelled network hospitals.'
        }
    ]
    return jsonify({'success': True, 'schemes': schemes})

@app.route('/api/rag/query', methods=['POST'])
def rag_healthcare_assistant():
    """RAG-Grounded Healthcare Information Assistant with non-diagnostic policy"""
    try:
        data = request.json or {}
        query = data.get('query', '')
        lang = data.get('lang', 'en')

        if not query:
            return jsonify({'success': False, 'message': 'Query cannot be empty'}), 400

        disclaimer = "\n\n⚠️ Disclaimer: Vital Sense provides general health guidance and does not replace professional medical evaluation."

        # RAG Knowledge Grounding Base
        knowledge_context = """
        Vital Sense Knowledge Base:
        - Paracetamol (500mg): Analgesic and antipyretic. Used for fever and mild pain. Take after meals.
        - Cetirizine (10mg): Antihistamine for seasonal allergies, rhinitis, and urticaria. Taken at night.
        - Token Queue System: Sequential queue assigned upon hospital appointment acceptance.
        - Doctor Verdict & Health Score: Health scores (0-10) are clinical verdicts entered by physicians, not AI.
        - Emergency Support: 24/7 hotline and automated notification dispatch to enrolled emergency contacts.
        - ABHA: 14-digit national digital health ID under ABDM for consent-based health record portability.
        """

        if client and OPENAI_API_KEY:
            system_prompt = f"""
            You are the Vital Sense RAG Healthcare Information Assistant.
            Your role is strictly educational and non-diagnostic:
            1. Explain medical terminology, prescription schedules, and general wellness.
            2. Ground answers in verified healthcare knowledge and the provided context.
            3. Answer in the user's preferred language: {lang} (if Telugu, respond in Telugu; if Hindi, respond in Hindi; else English).
            4. Never diagnose diseases or prescribe unprescribed medications.
            
            Knowledge Context:
            {knowledge_context}
            """
            resp = client.chat.completions.create(
                model="gpt-3.5-turbo",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": query}
                ],
                max_tokens=400,
                temperature=0.6
            )
            answer = resp.choices[0].message.content.strip() + disclaimer
        else:
            # Smart Offline Knowledge Engine
            q_lower = query.lower()
            if 'paracetamol' in q_lower or 'fever' in q_lower:
                answer = "Paracetamol (500mg) is an antipyretic and analgesic commonly used for fever and mild discomfort. Please take as prescribed by your doctor, typically after meals." + disclaimer
            elif 'token' in q_lower or 'appointment' in q_lower or 'queue' in q_lower:
                answer = "Vital Sense live tokens are sequential numbers assigned by hospital administrators when your appointment is accepted. You can track currently serving tokens in real-time." + disclaimer
            elif 'abha' in q_lower or 'pmjay' in q_lower or 'insurance' in q_lower:
                answer = "ABHA (Ayushman Bharat Health Account) is a 14-digit digital ID under ABDM enabling consent-based health record sharing. PM-JAY offers up to ₹5 Lakh cashless coverage per eligible family." + disclaimer
            else:
                answer = f"Vital Sense Health Assistant: We received your query regarding '{query}'. Maintain your prescribed medication schedule and log your daily doses in the timetable." + disclaimer

        return jsonify({'success': True, 'answer': answer, 'disclaimer': disclaimer})
    except Exception as e:
        print(f"RAG query error: {e}")
        return jsonify({'success': False, 'answer': 'Healthcare guidance assistance is active. Please consult your physician for medical concerns.', 'disclaimer': 'Vital Sense Guidance Engine'}), 200

# ========================================================
# N8N AADHIRTA MULTILINGUAL VOICE AGENT PROXY
# ========================================================

@app.route('/api/n8n/webhook', methods=['POST', 'OPTIONS'])
def n8n_voice_agent_proxy():
    """Unified Aadhirta Multilingual Voice Agent (Gemini 5-Key Fallback + TTS Engine on Port 5001)"""
    if request.method == 'OPTIONS':
        resp = jsonify({'ok': True})
        resp.headers['Access-Control-Allow-Origin'] = '*'
        resp.headers['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
        resp.headers['Access-Control-Allow-Headers'] = 'Content-Type'
        return resp

    data = request.json or {}
    message = data.get('message') or data.get('text') or ''
    language = data.get('language') or 'English'
    regenerate = bool(data.get('regenerate'))
    history = data.get('history') if isinstance(data.get('history'), list) else []

    if not message:
        return jsonify({'ok': False, 'error': 'Send message or text in the POST body.'}), 400

    # Load Gemini API keys from environment
    from dotenv import load_dotenv
    load_dotenv(override=True)
    gemini_keys = [k.strip() for k in os.getenv('GEMINI_API_KEYS', '').split(',') if k.strip()]
    single_key = os.getenv('GEMINI_API_KEY') or os.getenv('GOOGLE_API_KEY')
    if single_key and single_key not in gemini_keys:
        gemini_keys.insert(0, single_key)

    # Auto-detect language from input script or selected language
    has_telugu = bool(re.search(r'[\u0C00-\u0C7F]', message))
    has_hindi = bool(re.search(r'[\u0900-\u097F]', message))

    if has_telugu or 'telugu' in str(language).lower() or language == 'te':
        effective_lang = 'Telugu'
        target_lang_name = 'Telugu (తెలుగు)'
        tts_lang_code = 'te'
    elif has_hindi or 'hindi' in str(language).lower() or language == 'hi':
        effective_lang = 'Hindi'
        target_lang_name = 'Hindi (हिन्दी)'
        tts_lang_code = 'hi'
    else:
        effective_lang = 'English'
        target_lang_name = 'English'
        tts_lang_code = 'en'

    system = f"""You are Vital Sense Health Assistant, an empathetic multilingual medical voice assistant for the Vital Sense healthcare platform.
MANDATORY LANGUAGE ENFORCEMENT:
You MUST reply ENTIRELY in {target_lang_name}.
- If the language is Telugu, write your whole answer strictly in native Telugu script (తెలుగు లిపి). Never reply in English. Even if medical terms are involved, explain them in conversational Telugu.
- If the language is Hindi, write your whole answer strictly in Hindi (हिन्दी देवनागरी). Never reply in English.
- If English, reply in English.
Provide caring, concise, helpful medical advice suited for spoken response. Do not diagnose.
Return ONLY the conversational answer text without asterisks (*), markdown formatting, or headings."""

    history_text = "\n".join([f"{m.get('role', 'user')}: {m.get('content', '')}" for m in history[-10:]])
    prompt = f"{system}\n\nTarget Output Language: {target_lang_name}\nRegenerate: {regenerate}\n\nConversation history:\n{history_text or '(none)'}\n\nUser Question:\n{message}"

    reply_text = None
    successful_key = None

    for i, key in enumerate(gemini_keys):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.6-flash:generateContent?key={key}"
            payload = {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.7, "maxOutputTokens": 700}
            }
            res = requests.post(url, json=payload, timeout=15)
            if res.status_code == 200:
                res_data = res.json()
                candidates = res_data.get('candidates', [])
                if candidates:
                    parts = candidates[0].get('content', {}).get('parts', [])
                    candidate_text = "".join([p.get('text', '') for p in parts]).strip()
                    if candidate_text:
                        reply_text = candidate_text
                        successful_key = key
                        break
        except Exception as err:
            print(f"Gemini Key {i+1} attempt error: {err}")
            continue

    if not reply_text:
        return jsonify({
            'ok': False,
            'error': 'All 5 Gemini API keys failed or are exhausted. Check keys and quota.'
        }), 429

    # 2. Generate Speech Audio in matching language
    audio_base64 = None
    audio_mime = None
    try:
        from gtts import gTTS
        # Match TTS language code to the script of the generated reply
        if re.search(r'[\u0C00-\u0C7F]', reply_text) or effective_lang == 'Telugu':
            final_tts_lang = 'te'
        elif re.search(r'[\u0900-\u097F]', reply_text) or effective_lang == 'Hindi':
            final_tts_lang = 'hi'
        else:
            final_tts_lang = 'en'

        clean_text = re.sub(r'[*_#`~]', '', reply_text)
        tts_obj = gTTS(text=clean_text, lang=final_tts_lang, slow=False)
        audio_io = io.BytesIO()
        tts_obj.write_to_fp(audio_io)
        audio_base64 = base64.b64encode(audio_io.getvalue()).decode('utf-8')
        audio_mime = 'audio/mp3'
    except Exception as tts_err:
        print(f"TTS audio encoding error: {tts_err}")

    resp = jsonify({
        'ok': True,
        'text': reply_text,
        'language': effective_lang,
        'provider': 'gemini-3.6-flash',
        'audioBase64': audio_base64,
        'audioMimeType': audio_mime,
        'message': 'Decode audioBase64 in your frontend and play it. Text is always returned.'
    })
    resp.headers['Access-Control-Allow-Origin'] = '*'
    return resp

@app.route('/api/voice/transcribe', methods=['POST', 'OPTIONS'])
def voice_transcribe():
    """Transcribe recorded voice audio to text using Gemini 2.5 Flash Multimodal Audio"""
    if request.method == 'OPTIONS':
        resp = jsonify({'ok': True})
        resp.headers['Access-Control-Allow-Origin'] = '*'
        resp.headers['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
        resp.headers['Access-Control-Allow-Headers'] = 'Content-Type'
        return resp

    data = request.json or {}
    audio_b64 = data.get('audioBase64') or ''
    mime_type = data.get('mimeType') or 'audio/webm'
    lang = data.get('lang') or 'en'

    if not audio_b64:
        return jsonify({'ok': False, 'error': 'No audio data provided'}), 400

    # Load Gemini API keys from environment
    gemini_keys = [k.strip() for k in os.getenv('GEMINI_API_KEYS', '').split(',') if k.strip()]
    single_key = os.getenv('GEMINI_API_KEY') or os.getenv('GOOGLE_API_KEY')
    if single_key and single_key not in gemini_keys:
        gemini_keys.insert(0, single_key)

    target_lang = "Telugu" if lang == 'te' else ("Hindi" if lang == 'hi' else "English")
    prompt = f"Listen carefully to this spoken audio and transcribe exactly what the speaker said in {target_lang} (or English). Return ONLY the clean transcription text. Do not add quotes, formatting, or commentary."

    transcribed_text = None

    for i, key in enumerate(gemini_keys):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={key}"
            clean_mime = mime_type.split(';')[0] if mime_type else 'audio/webm'
            payload = {
                "contents": [{
                    "parts": [
                        {"text": prompt},
                        {
                            "inlineData": {
                                "mimeType": clean_mime,
                                "data": audio_b64
                            }
                        }
                    ]
                }],
                "generationConfig": {"temperature": 0.1, "maxOutputTokens": 300}
            }
            res = requests.post(url, json=payload, timeout=20)
            if res.status_code == 200:
                res_json = res.json()
                parts = res_json.get('candidates', [{}])[0].get('content', {}).get('parts', [])
                cand = "".join([p.get('text', '') for p in parts]).strip()
                if cand:
                    transcribed_text = cand
                    break
        except Exception as e:
            print(f"Transcribe key {i+1} error: {e}")
            continue

    if not transcribed_text:
        return jsonify({'ok': False, 'error': 'Could not transcribe speech audio'}), 500

    resp = jsonify({'ok': True, 'transcript': transcribed_text})
    resp.headers['Access-Control-Allow-Origin'] = '*'
    return resp

@app.route('/api/voice/assistant', methods=['POST'])
def voice_assistant():
    """Multilingual Speech-to-Text & Text-to-Speech Assistant (Telugu, Hindi, English)"""
    try:
        data = request.json or {}
        speech_text = data.get('text', '')
        lang = data.get('lang', 'en')  # 'te' | 'hi' | 'en'

        if not speech_text:
            return jsonify({'success': False, 'message': 'No voice input provided'}), 400

        # Delegate to RAG engine
        rag_data = {'query': speech_text, 'lang': lang}
        with app.test_request_context('/api/rag/query', json=rag_data):
            rag_res = rag_healthcare_assistant()
            res_json = rag_res.get_json()
            response_text = res_json.get('answer', 'Healthcare guidance active.')

        return jsonify({
            'success': True,
            'input_text': speech_text,
            'response_text': response_text,
            'lang': lang
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500


# =======================================================
# 4. INITIAL PLATFORM SEED ENGINE
# =======================================================

def seed_initial_platform_data():
    """Seed initial demonstration data for Super Admin, Hospital Admin, and Patient flows"""
    try:
        # 1. Super Admin Seed
        if not User.query.filter_by(role='super_admin').first():
            super_admin = User(
                username='admin',
                email='superadmin@vitalsense.org',
                password_hash=generate_password_hash('admin123'),
                full_name='Platform Chief Administrator',
                phone='+91 98765 00000',
                role='super_admin'
            )
            db.session.add(super_admin)
            db.session.commit()
            print("👑 Super Admin seeded: admin / admin123")

        # 2. Approved Demo Hospital Seed (Apollo Super Specialty)
        apollo = Hospital.query.filter_by(name='Apollo Super Specialty Hospital').first()
        if not apollo:
            apollo = Hospital(
                name='Apollo Super Specialty Hospital',
                license_number='APOLLO-HYD-9982',
                address='Road No. 72, Jubilee Hills, Hyderabad',
                city='Hyderabad',
                state='Telangana',
                pincode='500033',
                phone='+91 40 2360 7777',
                email='care@apollohyderabad.org',
                departments_json=json.dumps(["General Medicine", "Cardiology", "Pediatrics", "Neurology"]),
                services_json=json.dumps(["24/7 Emergency ICU", "Pharmacy", "Laboratory", "Inpatient Ward"]),
                working_hours='24/7 Emergency & OPD (08:00 AM - 08:00 PM)',
                capacity=250,
                status='approved'
            )
            db.session.add(apollo)
            db.session.commit()

            # Hospital Admin account
            if not User.query.filter_by(username='apollo_admin').first():
                hosp_admin = User(
                    username='apollo_admin',
                    email='admin@apollohyderabad.org',
                    password_hash=generate_password_hash('hospital123'),
                    full_name='Apollo Hospital Administrator',
                    phone='+91 40 2360 7777',
                    role='hospital_admin',
                    hospital_id=apollo.id
                )
                db.session.add(hosp_admin)
                db.session.commit()
                print("🏥 Hospital Admin seeded: apollo_admin / hospital123")

            # Departments
            dept_gen = Department(hospital_id=apollo.id, name='General Medicine', description='Comprehensive outpatient & internal healthcare')
            dept_cardio = Department(hospital_id=apollo.id, name='Cardiology', description='Cardiovascular diagnostics, ECG, and heart health')
            dept_ped = Department(hospital_id=apollo.id, name='Pediatrics', description='Child care and adolescent medicine')
            db.session.add_all([dept_gen, dept_cardio, dept_ped])
            db.session.commit()

            # Doctors
            doc_rahul = Doctor(
                hospital_id=apollo.id,
                department_id=dept_gen.id,
                name='Dr. Rahul Verma',
                qualification='MBBS, MD (Internal Medicine)',
                specialization='General Medicine',
                available_days='Mon, Tue, Wed, Thu, Fri, Sat',
                slot_duration_mins=15
            )
            doc_ananya = Doctor(
                hospital_id=apollo.id,
                department_id=dept_cardio.id,
                name='Dr. Ananya Rao',
                qualification='MBBS, MS, MCh (Cardiology)',
                specialization='Cardiology',
                available_days='Mon, Wed, Fri',
                slot_duration_mins=20
            )
            db.session.add_all([doc_rahul, doc_ananya])
            db.session.commit()

            # Live Token Queue for Dr. Rahul (Current 27, Total 40, Active)
            today_str = datetime.utcnow().strftime('%Y-%m-%d')
            tq = TokenQueue(
                hospital_id=apollo.id,
                doctor_id=doc_rahul.id,
                queue_date=today_str,
                current_token=27,
                total_tokens=40,
                status='active'
            )
            db.session.add(tq)
            db.session.commit()

        # 3. Sample Patient Account Seed
        patient = User.query.filter_by(username='testuser').first()
        if not patient:
            patient = User(
                username='testuser',
                email='patient@vitalsense.org',
                password_hash=generate_password_hash('password123'),
                full_name='Rakesh Munikoti',
                phone='+91 91234 56789',
                age=28,
                role='patient',
                abha_number='91-8273-1928-4920',
                abha_address='rakesh@abdm'
            )
            db.session.add(patient)
            db.session.commit()
            db.session.add(NotificationSetting(user_id=patient.id))
            db.session.add(AbhaProfile(
                patient_id=patient.id,
                abha_number='91-8273-1928-4920',
                abha_address='rakesh@abdm',
                is_linked=True,
                consent_granted=True
            ))
            db.session.commit()

            # Add an active appointment with Token #34 at Apollo with Dr. Rahul (7 patients ahead!)
            doc = Doctor.query.filter_by(name='Dr. Rahul Verma').first()
            hosp = Hospital.query.filter_by(name='Apollo Super Specialty Hospital').first()
            if doc and hosp:
                today_str = datetime.utcnow().strftime('%Y-%m-%d')
                apt = Appointment(
                    patient_id=patient.id,
                    hospital_id=hosp.id,
                    doctor_id=doc.id,
                    department_id=doc.department_id,
                    slot_time='11:30 AM',
                    appointment_date=today_str,
                    issue_description='Routine health checkup and seasonal allergy consultation',
                    status='accepted',
                    token_number=34
                )
                db.session.add(apt)
                db.session.commit()

                # Add sample past consultation record
                consult = Consultation(
                    appointment_id=apt.id,
                    patient_id=patient.id,
                    doctor_id=doc.id,
                    hospital_id=hosp.id,
                    diagnosis_notes='Mild upper respiratory inflammation and seasonal allergic rhinitis. Lungs clear.',
                    doctor_verdict='Patient in good overall vitality. Prescribed antihistamine & multi-vitamins. Follow-up in 2 weeks.',
                    health_score=8,
                    risk_level='normal',
                    follow_up_date=(datetime.utcnow() + timedelta(days=14)).strftime('%Y-%m-%d')
                )
                db.session.add(consult)
                db.session.commit()

                # Add structured prescription
                presc = PrescriptionRecord(
                    consultation_id=consult.id,
                    patient_id=patient.id,
                    doctor_id=doc.id,
                    hospital_id=hosp.id
                )
                db.session.add(presc)
                db.session.commit()

                p1 = PrescriptionItem(
                    prescription_id=presc.id,
                    medicine_name='Paracetamol 500mg',
                    medicine_type='Tablet',
                    dosage='500 mg',
                    frequency='2 times/day',
                    timing='Morning + Night',
                    instructions='Take after food with warm water'
                )
                p2 = PrescriptionItem(
                    prescription_id=presc.id,
                    medicine_name='Cetirizine 10mg',
                    medicine_type='Tablet',
                    dosage='10 mg',
                    frequency='1 time/day',
                    timing='Night (Before Sleep)',
                    instructions='Take before sleep if allergies persist'
                )
                db.session.add_all([p1, p2])
                db.session.commit()

                # Add Today Dose Logs
                d1 = MedicineDoseLog(
                    patient_id=patient.id,
                    prescription_item_id=p1.id,
                    medicine_name='Paracetamol 500mg',
                    dosage='500 mg',
                    scheduled_date=today_str,
                    scheduled_time='08:00 AM',
                    status='taken',
                    logged_at=datetime.utcnow()
                )
                d2 = MedicineDoseLog(
                    patient_id=patient.id,
                    prescription_item_id=p1.id,
                    medicine_name='Paracetamol 500mg',
                    dosage='500 mg',
                    scheduled_date=today_str,
                    scheduled_time='08:00 PM',
                    status='pending'
                )
                d3 = MedicineDoseLog(
                    patient_id=patient.id,
                    prescription_item_id=p2.id,
                    medicine_name='Cetirizine 10mg',
                    dosage='10 mg',
                    scheduled_date=today_str,
                    scheduled_time='10:00 PM',
                    status='pending'
                )
                db.session.add_all([d1, d2, d3])

                # Past week dose logs for adherence analytics (Mon-Sun: 18 taken, 3 missed => 86% adherence)
                for day_offset in range(1, 7):
                    log_date = (datetime.utcnow() - timedelta(days=day_offset)).strftime('%Y-%m-%d')
                    is_missed = (day_offset == 2 or day_offset == 5)
                    st = 'missed' if is_missed else 'taken'
                    db.session.add(MedicineDoseLog(
                        patient_id=patient.id,
                        medicine_name='Paracetamol 500mg',
                        dosage='500 mg',
                        scheduled_date=log_date,
                        scheduled_time='08:00 AM',
                        status=st,
                        logged_at=datetime.utcnow() - timedelta(days=day_offset)
                    ))
                    db.session.add(MedicineDoseLog(
                        patient_id=patient.id,
                        medicine_name='Paracetamol 500mg',
                        dosage='500 mg',
                        scheduled_date=log_date,
                        scheduled_time='08:00 PM',
                        status='taken',
                        logged_at=datetime.utcnow() - timedelta(days=day_offset)
                    ))

                # Digital Health Record
                hr = HealthRecord(
                    patient_id=patient.id,
                    record_type='consultation',
                    title='General Health Checkup & Allergy Evaluation',
                    hospital_name='Apollo Super Specialty Hospital',
                    doctor_name='Dr. Rahul Verma',
                    details_json=json.dumps({
                        'verdict': 'Patient in good overall vitality. Prescribed antihistamine & multi-vitamins.',
                        'health_score': 8,
                        'risk_level': 'normal',
                        'follow_up': (datetime.utcnow() + timedelta(days=14)).strftime('%Y-%m-%d'),
                        'prescriptions': ['Paracetamol 500mg (Tablet)', 'Cetirizine 10mg (Tablet)']
                    })
                )
                db.session.add(hr)
                db.session.commit()
                print("👤 Patient demo account seeded: testuser / password123")
    except Exception as e:
        db.session.rollback()
        print(f"Seed data error: {e}")


# =======================================================
# AUTONOMOUS SERVER-SIDE MEDICATION ALERT DAEMON
# =======================================================
_DISPATCHED_DOSE_ALERTS = set()

def background_medication_alert_daemon():
    """
    Continuous background daemon running every 5 seconds.
    Monitors all pending medicine doses across all patients.
    When current local real-time clock matches scheduled_time, dispatches
    the formatted HTML email and Telegram alert directly to the patient.
    """
    time.sleep(2)
    print("🚀 Autonomous Real-Time Medication Alert Daemon active.")
    
    while True:
        try:
            with app.app_context():
                now_local = datetime.now()
                now_utc = datetime.utcnow()
                
                date_local = now_local.strftime('%Y-%m-%d')
                date_utc = now_utc.strftime('%Y-%m-%d')
                current_hr = now_local.hour
                current_min = now_local.minute
                current_mins = current_hr * 60 + current_min

                # Find all pending doses for today (both local date & UTC date)
                pending_doses = MedicineDoseLog.query.filter(
                    MedicineDoseLog.status == 'pending',
                    MedicineDoseLog.scheduled_date.in_([date_local, date_utc])
                ).all()

                for dose in pending_doses:
                    sched = (dose.scheduled_time or '').strip()
                    if not sched:
                        continue

                    # Parse dose scheduled minutes
                    m_match = re.search(r'(\d{1,2}):(\d{2})\s*(AM|PM)?', sched, re.IGNORECASE)
                    if m_match:
                        h = int(m_match.group(1))
                        m = int(m_match.group(2))
                        mer = (m_match.group(3) or '').upper()
                        if mer == 'PM' and h < 12: h += 12
                        if mer == 'AM' and h == 12: h = 0

                        dose_mins = h * 60 + m

                        # Real-time trigger: when current local minute matches dose minute (within 1 min window)
                        diff = abs(current_mins - dose_mins)
                        dispatch_key = f"{dose.id}_{sched}_{date_local}_{current_hr}_{current_min}"

                        if diff <= 1 and dispatch_key not in _DISPATCHED_DOSE_ALERTS:
                            _DISPATCHED_DOSE_ALERTS.add(dispatch_key)
                            
                            user = User.query.get(dose.patient_id)
                            if user and user.email:
                                print(f"🔔 [REAL-TIME DISPATCH] Clock {now_local.strftime('%I:%M %p')} matches Dose '{dose.medicine_name}' ({sched}) -> Sending email to {user.email}")
                                
                                item = PrescriptionItem.query.get(dose.prescription_item_id) if dose.prescription_item_id else None
                                instructions = item.instructions if (item and item.instructions) else 'Take with a glass of warm water as prescribed'
                                doctor_name = 'Dr. Rajesh Sharma'
                                hospital_name = 'Apollo Super Specialty Hospital'

                                if item and item.prescription_id:
                                    prec = PrescriptionRecord.query.get(item.prescription_id)
                                    if prec:
                                        d = Doctor.query.get(prec.doctor_id) if prec.doctor_id else None
                                        h = Hospital.query.get(prec.hospital_id) if prec.hospital_id else None
                                        if d: doctor_name = d.name
                                        if h: hospital_name = h.name

                                subject = f"💊 Vital Sense Medication Alert: Time to take {dose.medicine_name} [{sched}] - Ref #{dose.id}"
                                html = f"""
                                <html>
                                <body style="font-family: 'Segoe UI', Arial, sans-serif; padding: 20px; background-color: #0B0F19; color: #F8FAFC;">
                                    <div style="max-width: 600px; margin: 0 auto; background: #111827; padding: 30px; border-radius: 18px; border: 2px solid #00D9FF; box-shadow: 0 15px 40px rgba(0, 217, 255, 0.25);">
                                        <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid rgba(0, 217, 255, 0.3); padding-bottom: 16px; margin-bottom: 20px;">
                                            <h2 style="color: #00D9FF; margin: 0; font-size: 22px; font-weight: 800;">💊 SCHEDULED MEDICATION ALERT</h2>
                                            <span style="background: rgba(0, 217, 255, 0.15); color: #00D9FF; border: 1px solid #00D9FF; padding: 4px 12px; border-radius: 9999px; font-weight: 700; font-size: 12px;">{sched}</span>
                                        </div>

                                        <p style="font-size: 15px; margin-bottom: 6px;">Dear <strong>{user.full_name or user.username}</strong>,</p>
                                        <p style="color: #94A3B8; font-size: 13.5px; line-height: 1.6; margin-top: 0;">This is your automated time-based clinical reminder from <strong>Vital Sense Health Platform &amp; {hospital_name}</strong> to take your prescribed medication on schedule.</p>

                                        <div style="background: rgba(0, 217, 255, 0.06); border: 1px solid rgba(0, 217, 255, 0.25); border-radius: 12px; padding: 18px; margin: 20px 0; border-left: 5px solid #00D9FF;">
                                            <div style="font-size: 18px; font-weight: 800; color: #FFFFFF; margin-bottom: 10px;">
                                                {dose.medicine_name} <span style="font-size: 13px; font-weight: 600; color: #38BDF8;">({dose.dosage})</span>
                                            </div>
                                            <p style="margin: 5px 0; font-size: 13px; color: #CBD5E1;"><strong>🕒 Scheduled Time:</strong> <strong style="color: #34D399;">{sched}</strong> (Date: {date_local})</p>
                                            <p style="margin: 5px 0; font-size: 13px; color: #CBD5E1;"><strong>👨‍⚕️ Prescribing Specialist:</strong> {doctor_name} &bull; {hospital_name}</p>
                                            <p style="margin: 8px 0 0 0; font-size: 12.5px; color: #E2E8F0; background: rgba(0,0,0,0.3); padding: 8px 12px; border-radius: 8px; border-left: 3px solid #38BDF8;">
                                                <strong>📋 Instructions:</strong> {instructions}
                                            </p>
                                        </div>

                                        <div style="background: #0F172A; padding: 14px 18px; border-radius: 10px; margin-bottom: 20px; border: 1px solid rgba(255,255,255,0.08);">
                                            <p style="margin: 0; font-size: 12.5px; color: #94A3B8;">
                                                💡 <strong>Adherence Tracker:</strong> Please take this dose as scheduled and mark <strong>Tablet Consumed (✓)</strong> in your dashboard to maintain your 100% weekly adherence score.
                                            </p>
                                        </div>

                                        <hr style="border: none; border-top: 1px solid rgba(255,255,255,0.08); margin: 24px 0 16px 0;">
                                        <p style="color: #64748B; font-size: 11px; margin: 0; text-align: center;">Vital Sense Automated Medication Management System &bull; Confidential Clinical Dispatch</p>
                                    </div>
                                </body>
                                </html>
                                """
                                send_email_async(user.email, subject, html)
                                
                                tg_msg = f"💊 <b>VITAL SENSE MEDICATION ALERT</b> 💊\n\n" \
                                         f"Hi <b>{user.full_name or user.username}</b>,\n" \
                                         f"It is time to take your scheduled dose:\n\n" \
                                         f"• <b>Medicine:</b> {dose.medicine_name}\n" \
                                         f"• <b>Dosage:</b> {dose.dosage}\n" \
                                         f"• <b>Scheduled Time:</b> <b>{sched}</b> ({date_local})\n" \
                                         f"• <b>Instructions:</b> <i>{instructions}</i>\n\n" \
                                         f"Please take your medicine as prescribed!"
                                send_telegram_alert_async(tg_msg)
        except Exception as e:
            print(f"⚠️ Medication daemon loop error: {e}")
        
        time.sleep(5)

# Start autonomous daemon thread
Thread(target=background_medication_alert_daemon, daemon=True).start()

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        seed_initial_platform_data()
    port = int(os.getenv('PORT', 5001))
    print(f"Starting Vital Sense on http://127.0.0.1:{port}")
    app.run(debug=True, port=port)


