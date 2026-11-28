# Vital Sense - IoT Tele-Diagnostics & Remote Specialist Platform

Vital Sense is an ultra-low-cost IoT tele-diagnostic ecosystem designed to accelerate specialist healthcare access in rural and semi-urban areas. Built with an ESP32 microcontroller, MAX30102 sensor, Python Flask backend, and real-time Chart.js telemetry, the platform captures pulse, SpO2, and stress metrics locally and triggers automated SMTP emergency alerts and n8n multilingual voice triage for remote medical consultations.

---

## Problem Addressed
**Problem #5: Faster Diagnostics and Specialist Access in Semi-Urban and Rural Areas**
Over 65% of the population resides in rural and semi-urban regions, yet nearly 80% of medical specialists are concentrated in urban cities. Patients often travel 50+ km for basic diagnostic evaluations. Vital Sense bridges this divide by providing point-of-care vital telemetry directly to remote specialists.

---

## Core Features
- **IoT Biometric Telemetry:** Real-time Heart Rate (BPM), Blood Oxygen Saturation (SpO2), and Physiological Stress tracking via MAX30102 sensor and ESP32.
- **Interactive Health Trends & Analytics:** Dynamic multi-line Chart.js graph tracking vitals up to 200 BPM with smooth curves, averages, weekly summaries, and health goals.
- **Autonomous SMTP Emergency Alerts:** Automatic email notifications dispatched to doctors and caregivers when critical anomalies are detected (e.g. SpO2 < 90% or severe tachycardia).
- **n8n AI Voice & Chatbot Agent:** Integrated via webhook proxy to an n8n workflow engine providing multilingual clinical triage and symptom guidance.
- **Wellness Hub:** Contextual diet, exercise, and lifestyle recommendations dynamically tailored to recent vital readings with multilingual support (English, Telugu, Hindi).
- **Glassmorphic UI:** Modern dark aesthetic designed for readability on mobile, tablet, and desktop screens.

---

## Tech Stack
- **Hardware:** ESP32 Dual-Core SoC, MAX30102 Pulse Oximeter & Heart Rate Sensor (I2C), TP4056 charging circuit.
- **Backend:** Python 3, Flask, SQLite, smtplib, RESTful APIs.
- **Frontend:** HTML5, CSS3 (Glassmorphism), JavaScript (ES6+), Chart.js, Lucide Icons.
- **Automation & AI:** n8n Agentic Workflow for multilingual voice/chat triage.

---

## Getting Started

### 1. Prerequisites
- Python 3.10+
- pip

### 2. Installation
```bash
git clone https://github.com/rakesh-munikoti/vitalsense.git
cd vitalsense
pip install -r requirements.txt
```

### 3. Run Application
```bash
python run.py
```
Open your browser and navigate to `http://127.0.0.1:5001`. Default credentials: `testuser` / `password123`.
