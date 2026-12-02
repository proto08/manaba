from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from .model import Course

VERSION = 2  # Bump this when the fields of Course change


class CourseCache:
    """Store parsed courses. The raw HTML is never kept."""

    def __init__(
        self, path: Path, max_age_seconds: float = 24 * 3600, clock: Callable[[], float] = time.time
    ) -> None:
        self._path, self._clock = path, clock
        self._max_age_seconds = max_age_seconds
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
            self._data = stored["courses"] if stored["version"] == VERSION else {}
        except (FileNotFoundError, ValueError, KeyError, TypeError):
            self._data = {}  # Missing, corrupted or from another version: fetch again

    def get(self, course_id: int) -> Course | None:
        entry = self._data.get(str(course_id))
        if not entry or self._clock() - entry["at"] >= self._max_age_seconds:
            return None
        return Course(**entry["course"])

    def put(self, course: Course) -> None:
        self._data[str(course.id)] = {"at": self._clock(), "course": asdict(course)}

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self._path.with_suffix(".tmp")
        file_descriptor = os.open(temp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as file:
            json.dump({"version": VERSION, "courses": self._data}, file, ensure_ascii=False)
        os.replace(temp_path, self._path)
