"""Core naming, safe copy execution, and GUI code for File Renamer."""

from __future__ import annotations

import os
import platform
import queue
import re
import shutil
import subprocess
import threading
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


@dataclass(frozen=True)
class CopyResult:
    """Result for one attempted file copy."""

    source: Path
    target: Path
    success: bool
    error: str | None = None


@dataclass(frozen=True)
class CopyExecution:
    """Result for a complete copy run."""

    plan: CopyPlan
    results: tuple[CopyResult, ...]

    @property
    def success_count(self) -> int:
        return sum(1 for result in self.results if result.success)

    @property
    def failure_count(self) -> int:
        return sum(1 for result in self.results if not result.success)

    @property
    def failures(self) -> tuple[CopyResult, ...]:
        return tuple(result for result in self.results if not result.success)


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


def copy_selected_files(
    selected_files: Iterable[str | PathLike[str]],
    base_name: str,
    destination: str | PathLike[str],
) -> CopyExecution:
    """Recompute targets, create needed folders, and copy without overwriting."""

    sources = tuple(selected_files)
    plan = _create_execution_plan(sources, base_name, destination)
    results = _copy_plan_files(plan)
    executed_plan = CopyPlan(
        cleaned_base_name=plan.cleaned_base_name,
        destination=plan.destination,
        output_dir=plan.output_dir,
        uses_output_subfolder=plan.uses_output_subfolder,
        copies=tuple(PlannedCopy(result.source, result.target) for result in results),
    )

    return CopyExecution(plan=executed_plan, results=results)


def _create_execution_plan(
    selected_files: Iterable[str | PathLike[str]],
    base_name: str,
    destination: str | PathLike[str],
) -> CopyPlan:
    last_error: Exception | None = None

    for _attempt in range(100):
        plan = create_copy_plan(selected_files, base_name, destination)
        try:
            if plan.uses_output_subfolder:
                plan.output_dir.mkdir(parents=True, exist_ok=False)
            else:
                plan.output_dir.mkdir(parents=True, exist_ok=True)
        except FileExistsError as error:
            if not plan.uses_output_subfolder:
                raise
            last_error = error
            continue

        return plan

    raise RuntimeError("Could not create a unique output subfolder.") from last_error


def _copy_plan_files(plan: CopyPlan) -> tuple[CopyResult, ...]:
    results: list[CopyResult] = []
    reserved_target_keys: set[str] = set()
    next_number = 1

    for planned_copy in plan.copies:
        source = planned_copy.source

        while True:
            target = plan.output_dir / f"{plan.cleaned_base_name}_{next_number:03d}{source.suffix}"
            next_number += 1
            target_key = _path_key(target)

            if target_key in reserved_target_keys or target.exists():
                continue

            try:
                _copy_file_without_overwrite(source, target)
            except FileExistsError:
                continue
            except OSError as error:
                results.append(
                    CopyResult(source=source, target=target, success=False, error=str(error))
                )
                break

            reserved_target_keys.add(target_key)
            results.append(CopyResult(source=source, target=target, success=True))
            break

    return tuple(results)


def _copy_file_without_overwrite(source: Path, target: Path) -> None:
    target_created = False

    with source.open("rb") as source_file:
        try:
            with target.open("xb") as target_file:
                target_created = True
                shutil.copyfileobj(source_file, target_file, length=1024 * 1024)
        except Exception:
            if target_created:
                try:
                    target.unlink()
                except OSError:
                    pass
            raise

    try:
        shutil.copystat(source, target, follow_symlinks=True)
    except OSError:
        pass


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
        self.error_var = tk.StringVar()
        self.current_plan: CopyPlan | None = None
        self.last_copy_execution: CopyExecution | None = None
        self.copy_result_queue: queue.Queue[CopyExecution | Exception] = queue.Queue()
        self.copy_thread: threading.Thread | None = None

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

        self.error_label = ttk.Label(
            self.root,
            textvariable=self.error_var,
            foreground="red",
            justify="left",
            wraplength=820,
        )
        self.error_label.grid(row=5, column=0, sticky="ew", padx=12, pady=(0, 12))

    def choose_files(self) -> None:
        file_names = filedialog.askopenfilenames(title="Choose Files")
        if not file_names:
            return

        self.selected_files = tuple(Path(file_name) for file_name in file_names)
        file_count = len(self.selected_files)
        self.file_count_var.set(f"{file_count} file{'s' if file_count != 1 else ''} selected")
        self._hide_open_folder_button()
        self.update_preview()

    def choose_destination(self) -> None:
        folder_name = filedialog.askdirectory(title="Choose Destination Folder")
        if not folder_name:
            return

        self.destination = Path(folder_name)
        self.destination_var.set(str(self.destination))
        self._hide_open_folder_button()
        self.update_preview()

    def update_preview(self) -> None:
        self._clear_preview_table()
        self.error_var.set("")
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
        self._show_plan(plan)

        if plan.uses_output_subfolder:
            self.status_var.set(
                f"Preview ready: {len(plan.copies)} file(s). Output subfolder will be created: {plan.output_dir}"
            )
        else:
            self.status_var.set(f"Preview ready: {len(plan.copies)} file(s).")

    def _show_plan(self, plan: CopyPlan) -> None:
        self._clear_preview_table()
        for old_name, new_path in preview_rows(plan):
            self.preview_table.insert("", "end", values=(old_name, new_path))

    def _clear_preview_table(self) -> None:
        for item_id in self.preview_table.get_children():
            self.preview_table.delete(item_id)

    def _on_input_changed(self, *_args: object) -> None:
        self._hide_open_folder_button()
        self.update_preview()

    def copy_renamed_files(self) -> None:
        self.update_preview()
        if self.current_plan is None or self.destination is None:
            return

        selected_files = self.selected_files
        base_name = self.base_name_var.get()
        destination = self.destination

        self._hide_open_folder_button()
        self.error_var.set("")
        self.copy_button.state(["disabled"])
        self.status_var.set(f"Copying {len(selected_files)} file(s)...")

        self.copy_thread = threading.Thread(
            target=self._copy_worker,
            args=(selected_files, base_name, destination),
            daemon=True,
        )
        self.copy_thread.start()
        self.root.after(100, self._poll_copy_result)

    def _copy_worker(
        self,
        selected_files: tuple[Path, ...],
        base_name: str,
        destination: Path,
    ) -> None:
        try:
            execution = copy_selected_files(selected_files, base_name, destination)
        except Exception as error:
            self.copy_result_queue.put(error)
        else:
            self.copy_result_queue.put(execution)

    def _poll_copy_result(self) -> None:
        try:
            outcome = self.copy_result_queue.get_nowait()
        except queue.Empty:
            self.root.after(100, self._poll_copy_result)
            return

        self.copy_button.state(["!disabled"])

        if isinstance(outcome, Exception):
            self.status_var.set("Copy failed.")
            self.error_var.set(str(outcome))
            return

        self.last_copy_execution = outcome
        self.current_plan = outcome.plan
        self._show_plan(outcome.plan)
        self._show_copy_outcome(outcome)

    def _show_copy_outcome(self, execution: CopyExecution) -> None:
        self.status_var.set(
            f"Copy complete: {execution.success_count} succeeded, {execution.failure_count} failed."
        )

        if execution.failure_count:
            self.error_var.set(self._format_copy_errors(execution.failures))
            self._hide_open_folder_button()
            return

        self.error_var.set("")
        self._show_open_folder_button()

    def _format_copy_errors(self, failures: Sequence[CopyResult]) -> str:
        lines = ["Errors:"]
        for failure in failures:
            lines.append(f"- {failure.source.name}: {failure.error}")
        return "\n".join(lines)

    def _show_open_folder_button(self) -> None:
        if not self.open_folder_button.winfo_ismapped():
            self.open_folder_button.grid(row=0, column=2, sticky="e", padx=(10, 0))

    def _hide_open_folder_button(self) -> None:
        self.open_folder_button.grid_remove()

    def open_output_folder(self) -> None:
        if self.last_copy_execution is None:
            return

        output_dir = self.last_copy_execution.plan.output_dir
        try:
            _open_folder(output_dir)
        except OSError as error:
            self.error_var.set(f"Could not open folder: {error}")


def run_app() -> None:
    root = tk.Tk()
    FileRenamerApp(root)
    root.mainloop()


def _open_folder(folder: Path) -> None:
    system = platform.system()
    if system == "Darwin":
        subprocess.run(["open", str(folder)], check=True)
    elif system == "Windows":
        os.startfile(folder)  # type: ignore[attr-defined]
    else:
        subprocess.run(["xdg-open", str(folder)], check=True)


def _normalize_path(path: str | PathLike[str]) -> Path:
    return Path(path).expanduser().resolve(strict=False)


def _path_key(path: Path) -> str:
    return os.path.normcase(str(_normalize_path(path)))


if __name__ == "__main__":
    run_app()
