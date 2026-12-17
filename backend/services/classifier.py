from io import BytesIO
from pathlib import Path

import joblib
import numpy as np
from PIL import Image, UnidentifiedImageError
from skimage.color import rgb2gray
from skimage.feature import hog, local_binary_pattern
from skimage.filters import laplace
from skimage.transform import resize

IMAGE_SIZE = (128, 128)
MAX_IMAGE_BYTES = 10 * 1024 * 1024
CONFIDENCE_THRESHOLD = 0.65
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}


class InvalidImage(ValueError):
    pass


def decode_image(image_bytes):
    if not image_bytes:
        raise InvalidImage("The uploaded image is empty.")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise InvalidImage("Image must be 10 MB or smaller.")
    try:
        with Image.open(BytesIO(image_bytes)) as image:
            if image.format not in ALLOWED_FORMATS:
                raise InvalidImage("Only JPEG, PNG, and WebP images are supported.")
            image.load()
            return image.convert("RGB")
    except (UnidentifiedImageError, OSError) as exc:
        raise InvalidImage("The uploaded file is not a valid image.") from exc


def image_quality(image):
    gray = rgb2gray(np.asarray(image.resize(IMAGE_SIZE), dtype=np.float32) / 255.0)
    sharpness = float(np.var(laplace(gray)))
    brightness = float(np.mean(gray) * 255)
    accepted = sharpness >= 0.0004 and 45 <= brightness <= 235
    return {
        "accepted": accepted,
        "sharpness": round(sharpness, 6),
        "brightness": round(brightness, 1),
    }


def extract_features(image):
    rgb = np.asarray(image.resize(IMAGE_SIZE), dtype=np.float32) / 255.0
    gray = rgb2gray(rgb)
    hog_features = hog(
        gray,
        orientations=8,
        pixels_per_cell=(16, 16),
        cells_per_block=(2, 2),
        feature_vector=True,
    )
    gray_uint8 = np.clip(gray * 255, 0, 255).astype(np.uint8)
    lbp = local_binary_pattern(gray_uint8, P=8, R=1, method="uniform")
    lbp_histogram, _ = np.histogram(lbp, bins=np.arange(0, 11), range=(0, 10), density=True)
    gradient_y, gradient_x = np.gradient(gray)
    gradient = np.hypot(gradient_x, gradient_y)
    residual = gray - resize(
        resize(gray, (16, 16), anti_aliasing=True),
        IMAGE_SIZE,
        anti_aliasing=True,
    )
    statistics = np.array(
        [
            np.mean(gray),
            np.std(gray),
            np.mean(gradient),
            np.std(gradient),
            np.mean(gradient > 0.08),
            np.mean(residual),
            np.std(residual),
            *np.mean(rgb, axis=(0, 1)),
        ],
        dtype=np.float32,
    )
    return np.concatenate((hog_features, lbp_histogram, statistics)).astype(np.float32)


def load_classifier(model_path):
    path = Path(model_path)
    return joblib.load(path) if path.is_file() else None


def classify_image(image, classifier):
    if classifier is None:
        return "Uncertain", 0.0
    features = extract_features(image).reshape(1, -1)
    probabilities = classifier.predict_proba(features)[0]
    best_index = int(np.argmax(probabilities))
    return str(classifier.classes_[best_index]), float(probabilities[best_index])
