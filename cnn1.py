# build_and_train_model.py

import tensorflow as tf
from tensorflow.keras.models import Sequential
from tensorflow.keras.layers import Conv2D, MaxPooling2D, Flatten, Dense, Dropout, BatchNormalization
from tensorflow.keras.preprocessing.image import ImageDataGenerator
from tensorflow.keras.callbacks import EarlyStopping

# --- 1. Constants & Setup ---
IMAGE_WIDTH = 224
IMAGE_HEIGHT = 224
BATCH_SIZE = 32
DATASET_DIR = './Dataset/' # Path to your dataset folder

# --- 2. Data Augmentation and Preprocessing ---
# Create an ImageDataGenerator to load and augment images on the fly
datagen = ImageDataGenerator(
    rescale=1./255,             # Normalize pixel values to [0, 1]
    validation_split=0.2,       # Use 20% of data for validation
    rotation_range=20,
    width_shift_range=0.2,
    height_shift_range=0.2,
    shear_range=0.2,
    zoom_range=0.2,
    horizontal_flip=True,
    fill_mode='nearest'
)

# --- 3. Load Data from Directories ---
train_generator = datagen.flow_from_directory(
    DATASET_DIR,
    target_size=(IMAGE_HEIGHT, IMAGE_WIDTH),
    batch_size=BATCH_SIZE,
    class_mode='binary',        # For two classes (Pothole, Normal)
    subset='training'           # Specify this is the training set
)

validation_generator = datagen.flow_from_directory(
    DATASET_DIR,
    target_size=(IMAGE_HEIGHT, IMAGE_WIDTH),
    batch_size=BATCH_SIZE,
    class_mode='binary',
    subset='validation'         # Specify this is the validation set
)

print(f"Class indices: {train_generator.class_indices}")

# --- 4. Define the CNN Model Architecture ---
model = Sequential([
    # First Convolutional Block
    Conv2D(32, (3, 3), activation='relu', input_shape=(IMAGE_HEIGHT, IMAGE_WIDTH, 3)),
    BatchNormalization(),
    MaxPooling2D(pool_size=(2, 2)),

    # Second Convolutional Block
    Conv2D(64, (3, 3), activation='relu'),
    BatchNormalization(),
    MaxPooling2D(pool_size=(2, 2)),

    # Third Convolutional Block
    Conv2D(128, (3, 3), activation='relu'),
    BatchNormalization(),
    MaxPooling2D(pool_size=(2, 2)),

    # Flattening and Dense Layers
    Flatten(),
    Dense(512, activation='relu'),
    Dropout(0.5), # Dropout for regularization to prevent overfitting
    Dense(1, activation='sigmoid') # Sigmoid for binary classification
])

# --- 5. Compile the Model ---
model.compile(
    optimizer='adam',
    loss='binary_crossentropy',
    metrics=['accuracy']
)

model.summary()

# --- 6. Train the Model ---
# Use EarlyStopping to prevent overfitting by stopping when validation loss stops improving
early_stopping = EarlyStopping(monitor='val_loss', patience=5, restore_best_weights=True)

history = model.fit(
    train_generator,
    steps_per_epoch=train_generator.samples // BATCH_SIZE,
    validation_data=validation_generator,
    validation_steps=validation_generator.samples // BATCH_SIZE,
    epochs=30, # Train for 30 epochs, but EarlyStopping will find the best point
    callbacks=[early_stopping]
)

# --- 7. Save the Trained Model ---
model.save('pothole_classifier.h5')
print("\n✅ Model trained and saved as pothole_classifier.h5")