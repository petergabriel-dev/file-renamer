"""Core naming and copy-planning logic for File Renamer.

This module intentionally contains no GUI or file-copy side effects. The GUI can
use these functions for preview, then recompute a fresh plan before copying.
"""

from __future__ import annotations

import os
import re
import tkinter as tk
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Iterable, Sequence

INVALID_FILENAME_CHARS = set('<>:"/\\|?*')
DEFAULT_SUBFOLDER_SUFFIX = "Files"


@dataclass(frozen=True)
class PlannedCopy:
    """One source file and its planned target path."""

    source: Path
    target: Path


@dataclass(frozen=True)
class CopyPlan:
    """Pure preview plan for a copy+rename operation."""

    cleaned_base_name: str
    destination: Path
    output_dir: Path
    uses_output_subfolder: bool
    copies: tuple[PlannedCopy, ...]


def clean_base_name(base_name: str) -> str:
    """Return a safe filename base by removing invalid filename characters.

    Raises:
        ValueError: if the cleaned name is empty.
    """

    raw_name = "" if base_name is None else str(base_name)
    cleaned = "".join(
        char
        for char in raw_name
        if char not in INVALID_FILENAME_CHARS and ord(char) >= 32
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    if not cleaned:
        raise ValueError("Base name cannot be empty after removing invalid characters.")

    return cleaned


def create_copy_plan(
    selected_files: Iterable[str | PathLike[str]],
    base_name: str,
    destination: str | PathLike[str],
) -> CopyPlan:
    """Create a pure copy plan without creating folders or copying files.

    Selected files are sorted by filename A-Z before numbering. Numbering is
    global across all selected files. Existing target filenames are skipped.
    """

    sources = tuple(_normalize_path(path) for path in selected_files)
    if not sources:
        raise ValueError("Choose at least one file.")

    if destination is None or str(destination).strip() == "":
        raise ValueError("Choose a destination folder.")

    cleaned_base_name = clean_base_name(base_name)
    destination_path = _normalize_path(destination)
    output_dir, uses_output_subfolder = _resolve_output_dir(
        sources, cleaned_base_name, destination_path
    )

    sorted_sources = tuple(
        sorted(sources, key=lambda path: (path.name.casefold(), _path_key(path)))
    )
    copies = _plan_targets(sorted_sources, cleaned_base_name, output_dir)

    return CopyPlan(
        cleaned_base_name=cleaned_base_name,
        destination=destination_path,
        output_dir=output_dir,
        uses_output_subfolder=uses_output_subfolder,
        copies=copies,
    )


def preview_rows(plan: CopyPlan) -> tuple[tuple[str, str], ...]:
    """Return display-friendly old-name -> target-path rows for a plan."""

    return tuple((copy.source.name, str(copy.target)) for copy in plan.copies)


def _resolve_output_dir(
    sources: Sequence[Path], cleaned_base_name: str, destination: Path
) -> tuple[Path, bool]:
    source_parent_keys = {_path_key(source.parent) for source in sources}
    destination_matches_source = _path_key(destination) in source_parent_keys

    if not destination_matches_source:
        return destination, False

    folder_base_name = f"{cleaned_base_name} {DEFAULT_SUBFOLDER_SUFFIX}"
    return _next_available_folder(destination, folder_base_name), True


def _next_available_folder(destination: Path, folder_base_name: str) -> Path:
    candidate = destination / folder_base_name
    if not candidate.exists():
        return candidate

    counter = 2
    while True:
        candidate = destination / f"{folder_base_name} {counter}"
        if not candidate.exists():
            return candidate
        counter += 1


def _plan_targets(
    sources: Sequence[Path], cleaned_base_name: str, output_dir: Path
) -> tuple[PlannedCopy, ...]:
    planned: list[PlannedCopy] = []
    reserved_target_keys: set[str] = set()
    next_number = 1

    for source in sources:
        while True:
            candidate = output_dir / f"{cleaned_base_name}_{next_number:03d}{source.suffix}"
            next_number += 1
            candidate_key = _path_key(candidate)

            if candidate_key in reserved_target_keys or candidate.exists():
                continue

            reserved_target_keys.add(candidate_key)
            planned.append(PlannedCopy(source=source, target=candidate))
            break

    return tuple(planned)


class FileRenamerApp:
    """Tkinter GUI shell for the file renamer app."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("File Renamer")
        self.root.minsize(860, 520)

        self.selected_files: tuple[Path, ...] = ()
        self.destination: Path | None = None
        self.base_name_var = tk.StringVar()
        self.file_count_var = tk.StringVar(value="No files selected")
        self.destination_var = tk.StringVar(value="No destination selected")
        self.status_var = tk.StringVar(value="Choose files, enter a base name, choose a destination, then preview.")
        self.current_plan: CopyPlan | None = None

        self._build_widgets()
        self.base_name_var.trace_add("write", self._on_input_changed)

    def _build_widgets(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(3, weight=1)

        controls = ttk.Frame(self.root, padding=12)
        controls.grid(row=0, column=0, sticky="ew")
        controls.columnconfigure(1, weight=1)

        ttk.Button(controls, text="Choose Files", command=self.choose_files).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(controls, textvariable=self.file_count_var).grid(
            row=0, column=1, sticky="w", padx=(10, 0)
        )

        ttk.Label(controls, text="Base Name").grid(row=1, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(controls, textvariable=self.base_name_var).grid(
            row=1, column=1, sticky="ew", padx=(10, 0), pady=(10, 0)
        )

        ttk.Button(
            controls,
            text="Choose Destination Folder",
            command=self.choose_destination,
        ).grid(row=2, column=0, sticky="w", pady=(10, 0))
        ttk.Label(controls, textvariable=self.destination_var).grid(
            row=2, column=1, sticky="w", padx=(10, 0), pady=(10, 0)
        )

        preview_label = ttk.Label(self.root, text="Preview")
        preview_label.grid(row=1, column=0, sticky="w", padx=12)

        table_frame = ttk.Frame(self.root, padding=(12, 6, 12, 6))
        table_frame.grid(row=3, column=0, sticky="nsew")
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)

        self.preview_table = ttk.Treeview(
            table_frame,
            columns=("old_name", "new_path"),
            show="headings",
            height=14,
        )
        self.preview_table.heading("old_name", text="Old Name")
        self.preview_table.heading("new_path", text="New Path")
        self.preview_table.column("old_name", width=220, minwidth=160, stretch=False)
        self.preview_table.column("new_path", width=600, minwidth=300, stretch=True)
        self.preview_table.grid(row=0, column=0, sticky="nsew")

        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.preview_table.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.preview_table.configure(yscrollcommand=scrollbar.set)

        footer = ttk.Frame(self.root, padding=12)
        footer.grid(row=4, column=0, sticky="ew")
        footer.columnconfigure(1, weight=1)

        self.copy_button = ttk.Button(
            footer,
            text="Copy Renamed Files",
            command=self.copy_renamed_files,
        )
        self.copy_button.grid(row=0, column=0, sticky="w")

        ttk.Label(footer, textvariable=self.status_var).grid(
            row=0, column=1, sticky="w", padx=(10, 0)
        )

        self.open_folder_button = ttk.Button(
            footer,
            text="Open Folder",
            command=self.open_output_folder,
        )

    def choose_files(self) -> None:
        file_names = filedialog.askopenfilenames(title="Choose Files")
        if not file_names:
            return

        self.selected_files = tuple(Path(file_name) for file_name in file_names)
        file_count = len(self.selected_files)
        self.file_count_var.set(f"{file_count} file{'s' if file_count != 1 else ''} selected")
        self.update_preview()

    def choose_destination(self) -> None:
        folder_name = filedialog.askdirectory(title="Choose Destination Folder")
        if not folder_name:
            return

        self.destination = Path(folder_name)
        self.destination_var.set(str(self.destination))
        self.update_preview()

    def update_preview(self) -> None:
        self._clear_preview_table()
        self.current_plan = None

        if not self.selected_files:
            self.status_var.set("Choose at least one file.")
            return

        if self.destination is None:
            self.status_var.set("Choose a destination folder.")
            return

        try:
            plan = create_copy_plan(
                self.selected_files,
                self.base_name_var.get(),
                self.destination,
            )
        except ValueError as error:
            self.status_var.set(str(error))
            return

        self.current_plan = plan
        for old_name, new_path in preview_rows(plan):
            self.preview_table.insert("", "end", values=(old_name, new_path))

        if plan.uses_output_subfolder:
            self.status_var.set(
                f"Preview ready: {len(plan.copies)} file(s). Output subfolder will be created: {plan.output_dir}"
            )
        else:
            self.status_var.set(f"Preview ready: {len(plan.copies)} file(s).")

    def _clear_preview_table(self) -> None:
        for item_id in self.preview_table.get_children():
            self.preview_table.delete(item_id)

    def _on_input_changed(self, *_args: object) -> None:
        self.update_preview()

    def copy_renamed_files(self) -> None:
        self.status_var.set("Copy execution will be wired in later task.")

    def open_output_folder(self) -> None:
        self.status_var.set("Open Folder will be wired after copy succeeds.")


def run_app() -> None:
    root = tk.Tk()
    FileRenamerApp(root)
    root.mainloop()


def _normalize_path(path: str | PathLike[str]) -> Path:
    return Path(path).expanduser().resolve(strict=False)


def _path_key(path: Path) -> str:
    return os.path.normcase(str(_normalize_path(path)))


if __name__ == "__main__":
    run_app()
