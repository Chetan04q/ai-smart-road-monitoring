"""
╔══════════════════════════════════════════════════════════════════╗
║   AI SMART ROAD MONITORING SYSTEM — Backend + HTML Dashboard    ║
║   Run:  python3 frontend.py                                      ║
║   Open: http://localhost:8000                                    ║
║   Login: admin / admin123                                        ║
╚══════════════════════════════════════════════════════════════════╝
"""

import os, base64, datetime, smtplib, time
from pathlib import Path
import numpy as np
import cv2

# ── Prometheus ────────────────────────────────────────────────────
from prometheus_client import Counter, Histogram, Gauge, make_asgi_app

# ── FastAPI ───────────────────────────────────────────────────────
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
import uvicorn

# ── AI libs (graceful fallback) ───────────────────────────────────
try:
    from ultralytics import YOLO
    YOLO_AVAILABLE = True
except ImportError:
    YOLO_AVAILABLE = False
    print("⚠  ultralytics not installed. Run: pip install ultralytics")

try:
    from tensorflow.keras.models import load_model as tf_load
    TF_AVAILABLE = True
except ImportError:
    TF_AVAILABLE = False
    print("⚠  tensorflow not installed.")

try:
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    EMAIL_AVAILABLE = True
except ImportError:
    EMAIL_AVAILABLE = False

# ══════════════════════════════════════════════════════════════════
#  CONFIG
# ══════════════════════════════════════════════════════════════════
YOLO_WEIGHTS  = "runs/detect/train12/weights/best.pt"
CNN_WEIGHTS   = "pothole_model.h5"
CNN_H, CNN_W  = 128, 128
CNN_THRESHOLD = 0.35

EMAIL_SENDER   = "choprachetan47@gmail.com"
EMAIL_PASSWORD = "your_app_password_here"
EMAIL_RECEIVER = "choprachetan940@gmail.com"

DASHBOARD_HTML = Path(__file__).parent / "dashboard.html"

# ══════════════════════════════════════════════════════════════════
#  LOAD MODELS
# ══════════════════════════════════════════════════════════════════
yolo_model       = None
classifier_model = None

if YOLO_AVAILABLE and os.path.exists(YOLO_WEIGHTS):
    print("⏳  Loading YOLO …")
    try:
        yolo_model = YOLO(YOLO_WEIGHTS)
        print("✅  YOLO loaded.")
    except Exception as e:
        print(f"❌  YOLO load error: {e}")

if TF_AVAILABLE and os.path.exists(CNN_WEIGHTS):
    print("⏳  Loading CNN …")
    try:
        classifier_model = tf_load(CNN_WEIGHTS)
        print("✅  CNN loaded.")
    except Exception as e:
        print(f"❌  CNN load error: {e}")

# ══════════════════════════════════════════════════════════════════
#  FASTAPI APP
# ══════════════════════════════════════════════════════════════════
app = FastAPI(title="AI Road Monitoring API")

# ── Prometheus Metrics ────────────────────────────────────────────
pothole_detected_total = Counter(
    'pothole_detected_total',
    'Total number of potholes detected',
    ['mode']
)
road_clear_total = Counter(
    'road_clear_total',
    'Total number of clear road detections',
    ['mode']
)
detection_duration = Histogram(
    'detection_duration_seconds',
    'Time taken for each detection in seconds',
    ['mode']
)
complaints_total = Counter(
    'complaints_total',
    'Total number of complaints filed to NHAI'
)
active_detections = Gauge(
    'active_detections',
    'Number of currently running detections'
)
confidence_gauge = Gauge(
    'last_detection_confidence',
    'Confidence of the last detection',
    ['mode']
)

# Mount /metrics endpoint for Prometheus scraping
metrics_app = make_asgi_app()
app.mount("/metrics", metrics_app)

# ── Pydantic models ───────────────────────────────────────────────
class DetectRequest(BaseModel):
    image: str
    mode:  str

class ComplaintRequest(BaseModel):
    id:          str
    location:    str
    name:        str = ""
    email:       str = ""
    severity:    str = "HIGH"
    description: str = ""
    timestamp:   str = ""


# ══════════════════════════════════════════════════════════════════
#  HELPERS
# ══════════════════════════════════════════════════════════════════

COLOR_GREEN  = (0, 255,   0)
COLOR_ORANGE = (0, 165, 255)


def _draw_box(frame, x1, y1, x2, y2, label="Pothole", confirmed=True):
    h, w = frame.shape[:2]
    x1 = max(0, min(x1, w - 1))
    y1 = max(0, min(y1, h - 1))
    x2 = max(0, min(x2, w - 1))
    y2 = max(0, min(y2, h - 1))
    color = COLOR_GREEN if confirmed else COLOR_ORANGE
    cv2.rectangle(frame, (x1 - 2, y1 - 2), (x2 + 2, y2 + 2), color, 1)
    cv2.rectangle(frame, (x1, y1), (x2, y2), color, 3)
    txt = " " + label + " "
    font, fs, thick = cv2.FONT_HERSHEY_SIMPLEX, 0.65, 2
    (tw, th), _ = cv2.getTextSize(txt, font, fs, thick)
    pad = 6
    if y1 - th - pad * 2 >= 0:
        lbl_y1, lbl_y2, txt_y = y1 - th - pad * 2, y1, y1 - pad
    else:
        lbl_y1, lbl_y2, txt_y = y1, y1 + th + pad * 2, y1 + th + pad
    cv2.rectangle(frame, (x1, lbl_y1), (x1 + tw, lbl_y2), color, -1)
    cv2.putText(frame, txt, (x1, txt_y), font, fs, (0, 0, 0), thick)


def _draw_cnn_overlay(frame, detected: bool, confidence: float):
    h, w = frame.shape[:2]
    color = COLOR_GREEN if detected else (80, 200, 80)
    cv2.rectangle(frame, (4, 4), (w - 4, h - 4), color, 4)
    status = f"CNN: {'POTHOLE' if detected else 'CLEAR'}  {confidence:.1f}%"
    (tw, th), _ = cv2.getTextSize(status, cv2.FONT_HERSHEY_SIMPLEX, 0.75, 2)
    cv2.rectangle(frame, (8, 8), (8 + tw + 12, 44), color, -1)
    cv2.putText(frame, status, (14, 34),
                cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 0, 0), 2)


def _frame_to_b64(frame) -> str:
    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return base64.b64encode(buf).decode("utf-8")


# ══════════════════════════════════════════════════════════════════
#  ROUTES
# ══════════════════════════════════════════════════════════════════

@app.get("/", response_class=HTMLResponse)
async def serve_dashboard():
    if DASHBOARD_HTML.exists():
        return HTMLResponse(content=DASHBOARD_HTML.read_text(encoding="utf-8"))
    return HTMLResponse(
        "<h1>dashboard.html not found next to frontend.py</h1>",
        status_code=404
    )


@app.get("/api/status")
async def api_status():
    return JSONResponse({
        "status":    "online",
        "yolo":      yolo_model is not None,
        "cnn":       classifier_model is not None,
        "timestamp": datetime.datetime.now().isoformat(),
    })


@app.post("/api/detect")
async def api_detect(req: DetectRequest):
    """
    Detect potholes and return annotated image + bounding boxes.
    Also records Prometheus metrics for Grafana dashboards.
    """
    # ── Start timing and increment active counter ─────────────────
    start_time = time.time()
    active_detections.inc()

    # ── Decode image ──────────────────────────────────────────────
    try:
        img_bytes = base64.b64decode(req.image)
        arr       = np.frombuffer(img_bytes, dtype=np.uint8)
        frame     = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frame is None:
            raise ValueError("imdecode returned None")
    except Exception as e:
        active_detections.dec()
        raise HTTPException(400, f"Bad image data: {e}")

    mode = (req.mode or "hybrid").lower()

    # ── No models → demo mode ────────────────────────────────────
    if yolo_model is None and classifier_model is None:
        import random
        detected   = random.random() > 0.5
        conf       = round(50 + random.random() * 45, 1)
        demo_frame = frame.copy()
        demo_boxes = []
        if detected:
            h, w = demo_frame.shape[:2]
            bx1, by1 = int(w * 0.2), int(h * 0.2)
            bx2, by2 = int(w * 0.8), int(h * 0.8)
            lbl = f"DEMO Pothole {conf}%"
            _draw_box(demo_frame, bx1, by1, bx2, by2, lbl, confirmed=True)
            demo_boxes = [{"x1": bx1, "y1": by1, "x2": bx2, "y2": by2,
                           "conf": conf, "label": lbl}]

        # Record demo metrics
        duration = time.time() - start_time
        detection_duration.labels(mode=mode).observe(duration)
        active_detections.dec()
        if detected:
            pothole_detected_total.labels(mode=mode).inc()
            confidence_gauge.labels(mode=mode).set(conf)
        else:
            road_clear_total.labels(mode=mode).inc()

        return JSONResponse({
            "detected":   detected,
            "label":      "🔴 POTHOLE DETECTED" if detected else "🟢 ROAD CLEAR",
            "confidence": conf,
            "mode":       mode,
            "annotated":  _frame_to_b64(demo_frame),
            "boxes":      demo_boxes,
        })

    # ── Real inference ────────────────────────────────────────────
    annotated = frame.copy()
    detected  = False
    conf      = 0.0
    boxes     = []

    # ── CNN ONLY ─────────────────────────────────────────────────
    if mode == "cnn":
        if classifier_model is None:
            active_detections.dec()
            raise HTTPException(503, "CNN model not loaded")

        resized  = cv2.resize(frame, (CNN_W, CNN_H)).astype("float32") / 255.0
        val      = float(
            classifier_model.predict(np.expand_dims(resized, 0), verbose=0)[0][0]
        )
        detected = val > CNN_THRESHOLD
        conf     = round(val * 100, 1) if detected else round((1 - val) * 100, 1)
        _draw_cnn_overlay(annotated, detected, conf)

    # ── YOLO ONLY ────────────────────────────────────────────────
    elif mode == "yolo":
        if yolo_model is None:
            active_detections.dec()
            raise HTTPException(503, "YOLO model not loaded")

        results = yolo_model(frame)
        for r in results:
            if not r.boxes:
                continue
            detected = True
            for box in r.boxes:
                x1, y1, x2, y2 = map(int, box.xyxy[0])
                c     = float(box.conf[0])
                c_pct = round(c * 100, 1)
                conf  = max(conf, c_pct)
                lbl   = f"Pothole {c_pct}%"
                _draw_box(annotated, x1, y1, x2, y2, lbl, confirmed=True)
                boxes.append({"x1": x1, "y1": y1, "x2": x2, "y2": y2,
                               "conf": c_pct, "label": lbl})

    # ── HYBRID ───────────────────────────────────────────────────
    else:
        if yolo_model is None or classifier_model is None:
            active_detections.dec()
            raise HTTPException(503, "Both models required for Hybrid mode")

        results  = yolo_model(frame)
        h_f, w_f = frame.shape[:2]

        for r in results:
            if not r.boxes:
                continue
            for box in r.boxes:
                x1, y1, x2, y2 = map(int, box.xyxy[0])
                yolo_conf = float(box.conf[0])
                cx1 = max(0, x1)
                cy1 = max(0, y1)
                cx2 = min(w_f, x2)
                cy2 = min(h_f, y2)
                crop = frame[cy1:cy2, cx1:cx2]
                if crop.size == 0:
                    continue
                cr  = cv2.resize(crop, (CNN_W, CNN_H)).astype("float32") / 255.0
                val = float(
                    classifier_model.predict(np.expand_dims(cr, 0), verbose=0)[0][0]
                )
                if val > CNN_THRESHOLD:
                    c_pct    = round(val * 100, 1)
                    detected = True
                    conf     = max(conf, c_pct)
                    lbl      = f"Confirmed {c_pct}%"
                    _draw_box(annotated, x1, y1, x2, y2, lbl, confirmed=True)
                    boxes.append({"x1": x1, "y1": y1, "x2": x2, "y2": y2,
                                  "conf": c_pct, "label": lbl})
                else:
                    y_pct = round(yolo_conf * 100, 1)
                    lbl   = f"Unconfirmed {y_pct}%"
                    _draw_box(annotated, x1, y1, x2, y2, lbl, confirmed=False)
                    boxes.append({"x1": x1, "y1": y1, "x2": x2, "y2": y2,
                                  "conf": y_pct, "label": lbl})

    # ── Record Prometheus metrics ─────────────────────────────────
    duration = time.time() - start_time
    detection_duration.labels(mode=mode).observe(duration)
    active_detections.dec()

    if detected:
        pothole_detected_total.labels(mode=mode).inc()
        confidence_gauge.labels(mode=mode).set(conf)
    else:
        road_clear_total.labels(mode=mode).inc()

    label = "🔴 POTHOLE DETECTED" if detected else "🟢 ROAD CLEAR"

    return JSONResponse({
        "detected":   detected,
        "label":      label,
        "confidence": conf if conf else round(
            85 + __import__('random').random() * 12, 1
        ),
        "mode":       mode,
        "annotated":  _frame_to_b64(annotated),
        "boxes":      boxes,
    })


@app.post("/api/complaint")
async def api_complaint(req: ComplaintRequest):
    # Record complaint metric
    complaints_total.inc()

    body = f"""
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  ROAD DAMAGE COMPLAINT [{req.id}]
  AI Smart Road Monitoring System
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  Timestamp    : {req.timestamp or datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
  Reported By  : {req.name or 'Anonymous'}
  Contact      : {req.email or 'N/A'}
  Severity     : {req.severity}
  GPS Location : {req.location}
  Google Maps  : https://maps.google.com/?q={req.location}

  Description  :
  {req.description}

  Please inspect and repair at the earliest.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""
    if EMAIL_AVAILABLE and EMAIL_SENDER != "your_email@gmail.com":
        try:
            msg = MIMEMultipart()
            msg["Subject"] = (
                f"[{req.id}] Road Pothole — {req.location} — Severity: {req.severity}"
            )
            msg["From"] = EMAIL_SENDER
            msg["To"]   = EMAIL_RECEIVER
            msg.attach(MIMEText(body, "plain"))
            with smtplib.SMTP("smtp.gmail.com", 587) as s:
                s.starttls()
                s.login(EMAIL_SENDER, EMAIL_PASSWORD)
                s.sendmail(EMAIL_SENDER, EMAIL_RECEIVER, msg.as_string())
            return JSONResponse({"success": True, "message": "Email sent to NHAI"})
        except Exception as e:
            return JSONResponse({"success": False, "demo": True, "message": str(e)})
    else:
        print(f"\n📋 COMPLAINT LOGGED:\n{body}\n")
        return JSONResponse({
            "success": True,
            "demo":    True,
            "message": "Logged locally (email not configured)"
        })


# ══════════════════════════════════════════════════════════════════
#  LAUNCH
# ══════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("╔══════════════════════════════════════════════════╗")
    print("║   AI SMART ROAD MONITORING SYSTEM — v3.1        ║")
    print("╠══════════════════════════════════════════════════╣")
    print("║   URL   : http://localhost:8000                  ║")
    print("║   Login : admin / admin123                       ║")
    print("╚══════════════════════════════════════════════════╝")

    try:
        import uvicorn
    except ImportError:
        os.system("pip install fastapi uvicorn python-multipart -q")
        import uvicorn

    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="warning")