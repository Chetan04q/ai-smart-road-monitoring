from ultralytics import YOLO

# Load pretrained YOLOv8 (nano version for speed)
model = YOLO("yolov8n.pt")

# Train
model.train(data="dataset/data.yaml", epochs=50, imgsz=640)
