import argparse
from collections import Counter
from pathlib import Path

import joblib
import numpy as np
from PIL import Image
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.metrics import accuracy_score, classification_report
from sklearn.model_selection import train_test_split

from services.classifier import extract_features

SUPPORTED_CLASSES = ("Good", "Scratch", "Crack", "Dent", "Stain")
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
SOURCE_CLASS_MAP = {
    "good": "Good",
    "normal": "Good",
    "scratch": "Scratch",
    "crack": "Crack",
    "dent": "Dent",
    "hole": "Dent",
    "stain": "Stain",
    "rust": "Stain",
}
KAGGLE_DATASET_ID = "tatheerabbas/synthetic-industrial-metal-surface-defects"
KAGGLE_ATTRIBUTION = (
    "Tatheer Abbas, Synthetic Industrial Metal Surface Defect Dataset, CC BY 4.0"
)
KAGGLE_LABEL_MAPPING = {
    "normal": "Good",
    "scratch": "Scratch",
    "crack": "Crack",
    "rust": "Stain",
    "hole": "Dent",
}


def load_training_data(dataset_path):
    features = []
    labels = []
    counts = Counter()
    for class_directory in sorted(path for path in dataset_path.iterdir() if path.is_dir()):
        label = SOURCE_CLASS_MAP.get(class_directory.name.casefold())
        if label is None:
            continue
        files = sorted(
            path
            for path in class_directory.iterdir()
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
        )
        for path in files:
            with Image.open(path) as image:
                features.append(extract_features(image.convert("RGB")))
                labels.append(label)
                counts[label] += 1
    missing = [label for label in SUPPORTED_CLASSES if counts[label] == 0]
    if missing:
        raise ValueError(
            "Training data must include image files for each class directory: "
            + ", ".join(missing)
        )
    return np.asarray(features, dtype=np.float32), np.asarray(labels)


def load_dataset_splits(dataset_path):
    for split_root in (dataset_path / "images", dataset_path):
        train_path = split_root / "train"
        validation_path = split_root / "val"
        if train_path.is_dir() and validation_path.is_dir():
            return load_training_data(train_path), load_training_data(validation_path), True

    features, labels = load_training_data(dataset_path)
    class_counts = Counter(labels)
    if min(class_counts.values()) < 2:
        raise ValueError("Each class needs at least two images to create a validation split.")
    train_features, validation_features, train_labels, validation_labels = train_test_split(
        features,
        labels,
        test_size=0.2,
        random_state=15,
        stratify=labels,
    )
    return (train_features, train_labels), (validation_features, validation_labels), False


def main():
    parser = argparse.ArgumentParser(
        description="Train InspectAI's GradientBoosting image classifier."
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path("data") / "training",
        help="Folder containing Good, Scratch, Crack, Dent, and Stain subfolders.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("models") / "defect_classifier.joblib",
        help="Output path for the trained classifier.",
    )
    parser.add_argument(
        "--dataset-source",
        choices=("folder", "kaggle-synthetic"),
        default="folder",
        help="Dataset layout and provenance to record in the model.",
    )
    args = parser.parse_args()
    (train_features, train_labels), (validation_features, validation_labels), has_dataset_validation = (
        load_dataset_splits(args.dataset)
    )
    if args.dataset_source == "kaggle-synthetic" and not has_dataset_validation:
        raise ValueError("The Kaggle dataset must contain train and val splits.")
    classifier = GradientBoostingClassifier(
        n_estimators=100,
        max_depth=2,
        max_features="sqrt",
        random_state=15,
    )
    classifier.fit(train_features, train_labels)
    predictions = classifier.predict(validation_features)
    validation_accuracy = float(accuracy_score(validation_labels, predictions))
    print(f"Training images: {len(train_labels)}")
    print(f"Validation images: {len(validation_labels)}")
    print(f"Validation accuracy: {validation_accuracy:.4f}")
    print(
        classification_report(
            validation_labels,
            predictions,
            labels=SUPPORTED_CLASSES,
            zero_division=0,
        )
    )
    if args.dataset_source == "kaggle-synthetic":
        metadata = {
            "dataset": KAGGLE_DATASET_ID,
            "license": "CC BY 4.0",
            "attribution": KAGGLE_ATTRIBUTION,
            "source_url": (
                "https://www.kaggle.com/datasets/"
                "tatheerabbas/synthetic-industrial-metal-surface-defects"
            ),
            "synthetic": True,
            "label_mapping": KAGGLE_LABEL_MAPPING,
            "validation_accuracy": validation_accuracy,
            "validation_split": "Kaggle-provided 20% holdout",
            "warning": (
                "Procedurally generated grayscale metal images; mappings Rust to Stain and "
                "Hole to Dent are approximate. Not validated on real production images."
            ),
        }
    else:
        metadata = {
            "dataset": "user-provided labeled images",
            "synthetic": False,
            "validation_accuracy": validation_accuracy,
            "validation_split": "stratified 20% holdout",
        }
    classifier.inspectai_metadata = metadata
    args.output.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(classifier, args.output)
    print(f"Saved model to {args.output}")


if __name__ == "__main__":
    main()
