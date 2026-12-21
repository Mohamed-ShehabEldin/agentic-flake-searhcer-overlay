from pathlib import Path
import numpy as np
from tensorflow import keras
from tensorflow.keras import layers


def build_classifier(preprocessing=()):
    # Build a deep neural network model using Keras
    model = keras.Sequential([
        keras.Input(shape=(6,)),
        *preprocessing,
        layers.Dense(128, activation='relu'),
        layers.Dense(64, activation='relu'),
        layers.Dense(32, activation='relu'),
        layers.Dense(3, activation='softmax')
    ])

    # Compile the model with Adam optimizer and sparse categorical crossentropy loss
    model.compile(optimizer='adam',
                loss='sparse_categorical_crossentropy',
                metrics=['accuracy'])

    return model


def train(data, epochs=100, batch_size=32, test_size=0.2, patience=10, output_path="TIT_10x.h5"):
    from sklearn.model_selection import train_test_split
    from tqdm.keras import TqdmCallback

    # Extract features and labels.
    # Each item is a dictionary with keys "filename" and "data".
    # "data" is a list: [background_rgb, flake_rgb, label]
    features = []
    labels = []
    for item in data:
        background, flake, label = item["data"]
        # Combine background and flake RGB values into a single feature vector (length 6)
        features.append(background + flake)
        labels.append(label)

    # Convert lists to numpy arrays.
    features = np.array(features, dtype=np.float32)
    labels = np.array(labels, dtype=np.int32)  # Use int32 for class labels (0, 1, 2)

    # Normalize the RGB values (0-255 to 0-1)
    features = features / 255.0

    # Split the dataset into training and test sets (80% training, 20% test)
    X_train, X_test, y_train, y_test = train_test_split(features, labels, test_size=test_size, random_state=42)

    model = build_classifier()

    # Print a summary of the model architecture
    model.summary()

    # Set up an early stopping callback to prevent overfitting
    early_stopping = keras.callbacks.EarlyStopping(monitor='val_loss', patience=patience, restore_best_weights=True)

    history = model.fit(
        X_train, y_train,
        epochs=epochs,
        batch_size=batch_size,
        validation_split=0.2,
        callbacks=[early_stopping, TqdmCallback(verbose=1)]
    )

    # Evaluate the model on the test set
    test_loss, test_accuracy = model.evaluate(X_test, y_test, verbose=0)
    print(f"Test accuracy: {test_accuracy:.2f}")

# Save the trained model locally
    model.save(str(Path(output_path)))
