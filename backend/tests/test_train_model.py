import tempfile
import unittest
from pathlib import Path

from PIL import Image

from train_model import SUPPORTED_CLASSES, load_dataset_splits


class TrainModelTests(unittest.TestCase):
    def test_kaggle_split_loads_and_maps_source_classes(self):
        source_classes = ("normal", "scratch", "crack", "rust", "hole")
        for split_layout in ("images", "."):
            with self.subTest(split_layout=split_layout), tempfile.TemporaryDirectory() as temp_dir:
                dataset_path = Path(temp_dir)
                for split in ("train", "val"):
                    for index, source_class in enumerate(source_classes):
                        class_path = dataset_path / split_layout / split / source_class
                        class_path.mkdir(parents=True)
                        Image.new("L", (32, 32), index * 40).save(class_path / "sample.png")

                (training, validation, has_provided_validation) = load_dataset_splits(dataset_path)

            self.assertTrue(has_provided_validation)
            self.assertEqual(len(training[0]), len(source_classes))
            self.assertEqual(len(validation[0]), len(source_classes))
            self.assertEqual(set(training[1]), set(SUPPORTED_CLASSES))
            self.assertEqual(set(validation[1]), set(SUPPORTED_CLASSES))


if __name__ == "__main__":
    unittest.main()
