"""Core naming and copy-planning logic for File Renamer.

This module intentionally contains no GUI or file-copy side effects. The GUI can
use these functions for preview, then recompute a fresh plan before copying.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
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


def _normalize_path(path: str | PathLike[str]) -> Path:
    return Path(path).expanduser().resolve(strict=False)


def _path_key(path: Path) -> str:
    return os.path.normcase(str(_normalize_path(path)))
