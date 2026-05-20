import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app import clean_base_name, copy_selected_files, create_copy_plan, preview_rows


class NamingPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.root = Path(self.temp_dir.name).resolve()

    def tearDown(self):
        self.temp_dir.cleanup()

    def touch(self, relative_path, contents="x"):
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)
        return path

    def mkdir(self, relative_path):
        path = self.root / relative_path
        path.mkdir(parents=True, exist_ok=True)
        return path

    def test_clean_base_name_removes_invalid_characters(self):
        self.assertEqual(clean_base_name('  Va:ca/tion*?<>|"  '), "Vacation")

        with self.assertRaises(ValueError):
            clean_base_name(':/*?<>|"')

    def test_extension_is_preserved(self):
        source = self.touch("src/photo.JPG")
        destination = self.mkdir("dest")

        plan = create_copy_plan([source], "Trip", destination)

        self.assertEqual(plan.copies[0].target.name, "Trip_001.JPG")

    def test_selected_files_are_sorted_a_to_z_with_global_numbering(self):
        z_file = self.touch("src/zeta.txt")
        a_file = self.touch("src/alpha.png")
        m_file = self.touch("src/Middle.jpg")
        destination = self.mkdir("dest")

        plan = create_copy_plan([z_file, a_file, m_file], "Set", destination)

        self.assertEqual(
            [(copy.source.name, copy.target.name) for copy in plan.copies],
            [
                ("alpha.png", "Set_001.png"),
                ("Middle.jpg", "Set_002.jpg"),
                ("zeta.txt", "Set_003.txt"),
            ],
        )

    def test_existing_target_names_are_skipped_without_overwrite(self):
        source = self.touch("src/report.txt")
        destination = self.mkdir("dest")
        (destination / "Batch_001.txt").write_text("already here")

        plan = create_copy_plan([source], "Batch", destination)

        self.assertEqual(plan.copies[0].target.name, "Batch_002.txt")
        self.assertEqual((destination / "Batch_001.txt").read_text(), "already here")

    def test_same_source_and_destination_uses_new_subfolder_without_mutation(self):
        source = self.touch("same/original.txt")
        destination = source.parent

        plan = create_copy_plan([source], "Batch", destination)

        expected_output_dir = destination / "Batch Files"
        self.assertTrue(plan.uses_output_subfolder)
        self.assertEqual(plan.output_dir, expected_output_dir)
        self.assertEqual(plan.copies[0].target, expected_output_dir / "Batch_001.txt")
        self.assertFalse(expected_output_dir.exists())
        self.assertEqual([path.name for path in destination.iterdir()], ["original.txt"])

    def test_same_source_and_destination_skips_existing_subfolder_name(self):
        source = self.touch("same/original.txt")
        destination = source.parent
        (destination / "Batch Files").mkdir()

        plan = create_copy_plan([source], "Batch", destination)

        self.assertEqual(plan.output_dir, destination / "Batch Files 2")
        self.assertFalse((destination / "Batch Files 2").exists())

    def test_preview_rows_use_old_name_and_full_target_path(self):
        source = self.touch("src/file.txt")
        destination = self.mkdir("dest")

        plan = create_copy_plan([source], "Clean", destination)

        self.assertEqual(preview_rows(plan), (("file.txt", str(destination / "Clean_001.txt")),))

    def test_preview_for_500_files_completes_under_one_second(self):
        sources = [self.touch(f"src/file_{number:03d}.txt") for number in range(500)]
        destination = self.mkdir("dest")

        start = time.perf_counter()
        plan = create_copy_plan(sources, "Bulk", destination)
        elapsed = time.perf_counter() - start

        self.assertEqual(len(plan.copies), 500)
        self.assertLess(elapsed, 1.0)

    def test_copy_execution_copies_without_overwriting_or_touching_originals(self):
        source = self.touch("src/report.txt", "original")
        destination = self.mkdir("dest")
        (destination / "Batch_001.txt").write_text("existing")

        execution = copy_selected_files([source], "Batch", destination)

        self.assertEqual(execution.success_count, 1)
        self.assertEqual(execution.failure_count, 0)
        self.assertEqual(execution.results[0].target, destination / "Batch_002.txt")
        self.assertEqual((destination / "Batch_001.txt").read_text(), "existing")
        self.assertEqual((destination / "Batch_002.txt").read_text(), "original")
        self.assertEqual(source.read_text(), "original")

    def test_copy_execution_creates_same_source_destination_subfolder(self):
        source = self.touch("same/original.txt", "source data")
        destination = source.parent

        execution = copy_selected_files([source], "Batch", destination)

        self.assertEqual(execution.success_count, 1)
        self.assertTrue((destination / "Batch Files").is_dir())
        self.assertEqual(execution.results[0].target, destination / "Batch Files" / "Batch_001.txt")
        self.assertEqual(execution.results[0].target.read_text(), "source data")
        self.assertEqual(source.read_text(), "source data")

    def test_copy_execution_captures_per_file_error(self):
        missing_source = self.root / "src" / "missing.txt"
        destination = self.mkdir("dest")

        execution = copy_selected_files([missing_source], "Batch", destination)

        self.assertEqual(execution.success_count, 0)
        self.assertEqual(execution.failure_count, 1)
        self.assertEqual(execution.failures[0].source, missing_source)
        self.assertIn("No such file", execution.failures[0].error)
        self.assertFalse(execution.failures[0].target.exists())


if __name__ == "__main__":
    unittest.main()
