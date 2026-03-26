import cv2
import numpy as np
from ultralytics import YOLO
from tensorflow.keras.models import load_model
import json
import os
import datetime

# Load YOLO and CNN models
yolo_model = YOLO("runs/detect/train12/weights/best.pt")
classifier_model = load_model("pothole_model.h5") 
classifier_model.compile(optimizer='adam', loss='binary_crossentropy', metrics=['accuracy'])

# CNN input size (fixed)
CNN_INPUT_HEIGHT = 128
CNN_INPUT_WIDTH = 128
CNN_INPUT_CHANNELS = 3

class_labels = ["normal", "pothole"]
CNN_THRESHOLD = 0.6 
REPORT_FILE = "pothole_reports.json"

def save_report_locally(x1, y1, x2, y2, confidence):
    """
    Save pothole report to local JSON file.
    """
    report = {
        "bounding_box": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
        "confidence": float(confidence),
        "timestamp": datetime.datetime.now().isoformat()
    }

    if os.path.exists(REPORT_FILE):
        with open(REPORT_FILE, "r") as f:
            try:
                data = json.load(f)
            except json.JSONDecodeError:
                data = []
    else:
        data = []

    data.append(report)
    with open(REPORT_FILE, "w") as f:
        json.dump(data, f, indent=4)

    print(f"Report saved locally at {report['timestamp']}")

# Choose detection mode
print("Choose a mode:")
print("1. YOLO Object Detection (bounding boxes)")
print("2. CNN Classifier (label only, live camera)")
print("3. Hybrid (YOLO + CNN confirmation)")
print("4. Upload Image for CNN Classification")
choice = input("Enter 1, 2, 3, or 4: ")

if choice in ["1", "2", "3"]:
    # Open webcam
    cap = cv2.VideoCapture(0)

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        if choice == "1":
            results = yolo_model(frame, stream=True)
            for r in results:
                for box in r.boxes:
                    x1, y1, x2, y2 = map(int, box.xyxy[0])
                    conf = float(box.conf[0])
                    label = f"Pothole {conf:.2f}"
                    cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 2)
                    cv2.putText(frame, label, (x1, y1 - 10),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
                    save_report_locally(x1, y1, x2, y2, conf)

        elif choice == "2":
            img = cv2.resize(frame, (CNN_INPUT_WIDTH, CNN_INPUT_HEIGHT))
            img = img / 255.0
            img = np.expand_dims(img, axis=0)
            pred = classifier_model.predict(img, verbose=0)
            
            # --- CORRECTED LOGIC for Binary Classification ---
            prediction_value = pred[0][0]
            if prediction_value >= CNN_THRESHOLD:
                class_id = 1  # Pothole
                confidence = prediction_value
            else:
                class_id = 0  # Normal
                confidence = 1 - prediction_value
            label = f"{class_labels[class_id]} ({confidence:.2f})"
            # --- End of Correction ---
            
            cv2.putText(frame, label, (20, 40), cv2.FONT_HERSHEY_SIMPLEX,
                        1, (255, 0, 0), 2)

            if class_labels[class_id] == "pothole":
                save_report_locally(0, 0, frame.shape[1], frame.shape[0], confidence)

        elif choice == "3":
            results = yolo_model(frame, stream=True)
            for r in results:
                for box in r.boxes:
                    x1, y1, x2, y2 = map(int, box.xyxy[0])
                    pad = 10
                    x1_pad = max(0, x1 - pad)
                    y1_pad = max(0, y1 - pad)
                    x2_pad = min(frame.shape[1], x2 + pad)
                    y2_pad = min(frame.shape[0], y2 + pad)
                    crop = frame[y1_pad:y2_pad, x1_pad:x2_pad]
                    
                    if crop.size == 0:
                        continue
                        
                    crop_resized = cv2.resize(crop, (CNN_INPUT_WIDTH, CNN_INPUT_HEIGHT))
                    crop_resized = crop_resized / 255.0
                    crop_resized = np.expand_dims(crop_resized, axis=0)
                    pred = classifier_model.predict(crop_resized, verbose=0)

                    # --- CORRECTED LOGIC for Binary Classification ---
                    prediction_value = pred[0][0]
                    if prediction_value >= CNN_THRESHOLD:
                        class_conf = prediction_value
                        label = f"Pothole {class_conf:.2f}"
                        cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 2)
                        cv2.putText(frame, label, (x1, y1 - 10),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
                        save_report_locally(x1, y1, x2, y2, class_conf)
                    # --- End of Correction ---

        cv2.imshow("Pothole Detection", frame)
        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

    cap.release()
    cv2.destroyAllWindows()

elif choice == "4":
    # Upload image for CNN classification
    image_path = input("Enter the path to the image: ")
    if not os.path.exists(image_path):
        print("File does not exist!")
        exit()

    img = cv2.imread(image_path)
    img_resized = cv2.resize(img, (CNN_INPUT_WIDTH, CNN_INPUT_HEIGHT))
    img_resized = img_resized / 255.0
    img_resized = np.expand_dims(img_resized, axis=0)

    pred = classifier_model.predict(img_resized, verbose=0)

    # --- CORRECTED LOGIC for Binary Classification ---
    prediction_value = pred[0][0]
    if prediction_value >= CNN_THRESHOLD:
        class_id = 1 # Pothole
        confidence = prediction_value
    else:
        class_id = 0 # Normal
        confidence = 1 - prediction_value
    label = f"{class_labels[class_id]} ({confidence:.2f})"
    print(f"Prediction: {label}")
    # --- End of Correction ---

    if class_labels[class_id] == "pothole":
        save_report_locally(0, 0, img.shape[1], img.shape[0], confidence)
        print("Report saved locally for uploaded image.")

else:
    print("Invalid choice!")

