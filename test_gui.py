import time
import tkinter as tk
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app import FileRenamerApp


class GuiSmokeTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.root_dir = Path(self.temp_dir.name).resolve()
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.temp_dir.cleanup()
            self.skipTest(f"tkinter unavailable: {error}")
        self.root.withdraw()

    def tearDown(self):
        if hasattr(self, "root"):
            self.root.destroy()
        self.temp_dir.cleanup()

    def touch(self, relative_path, contents="x"):
        path = self.root_dir / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)
        return path

    def mkdir(self, relative_path):
        path = self.root_dir / relative_path
        path.mkdir(parents=True, exist_ok=True)
        return path

    def wait_for_copy(self, app):
        deadline = time.time() + 5
        while app.last_copy_execution is None and time.time() < deadline:
            self.root.update()
            time.sleep(0.02)
        self.assertIsNotNone(app.last_copy_execution, app.status_var.get())

    def test_live_preview_shows_mixed_extensions_and_same_dest_subfolder(self):
        file_b = self.touch("src/b.txt", "b")
        file_a = self.touch("src/a.jpg", "a")
        destination = file_a.parent

        app = FileRenamerApp(self.root)
        app.selected_files = (file_b, file_a)
        app.destination = destination
        app.base_name_var.set("Mix")
        self.root.update_idletasks()

        rows = [app.preview_table.item(item)["values"] for item in app.preview_table.get_children()]
        self.assertEqual(
            rows,
            [
                ["a.jpg", str(destination / "Mix Files" / "Mix_001.jpg")],
                ["b.txt", str(destination / "Mix Files" / "Mix_002.txt")],
            ],
        )
        self.assertIn("Output subfolder", app.status_var.get())

    def test_success_ux_shows_open_folder_button(self):
        source = self.touch("src/a.txt", "aaa")
        destination = self.mkdir("dest")

        app = FileRenamerApp(self.root)
        app.selected_files = (source,)
        app.destination = destination
        app.base_name_var.set("Batch")
        app.copy_renamed_files()
        self.wait_for_copy(app)

        self.assertEqual(app.status_var.get(), "Copy complete: 1 succeeded, 0 failed.")
        self.assertEqual(app.error_var.get(), "")
        self.assertTrue(app.open_folder_button.grid_info())
        self.assertEqual((destination / "Batch_001.txt").read_text(), "aaa")
        self.assertEqual(source.read_text(), "aaa")

    def test_failure_ux_shows_file_error_and_hides_open_folder(self):
        missing_source = self.root_dir / "missing.txt"
        destination = self.mkdir("dest")

        app = FileRenamerApp(self.root)
        app.selected_files = (missing_source,)
        app.destination = destination
        app.base_name_var.set("Batch")
        app.copy_renamed_files()
        self.wait_for_copy(app)

        self.assertEqual(app.status_var.get(), "Copy complete: 0 succeeded, 1 failed.")
        self.assertIn("Errors:", app.error_var.get())
        self.assertIn("missing.txt", app.error_var.get())
        self.assertFalse(app.open_folder_button.grid_info())


if __name__ == "__main__":
    unittest.main()
