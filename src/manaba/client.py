"""Decide which screens to fetch, and in what order."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime

from .cache import CourseCache
from .fetcher import Fetcher
from .model import (
    Assignment,
    AssignmentDetail,
    Content,
    ContentPage,
    Course,
    Grade,
    News,
    NewsSummary,
    Project,
    Task,
    Term,
)
from .parser import (
    JST,
    parse_assignment_detail,
    parse_content_page,
    parse_contents,
    parse_course,
    parse_course_ids,
    parse_grades,
    parse_news,
    parse_news_list,
    parse_projects,
    parse_quizzes,
    parse_reports,
    parse_surveys,
    parse_tasks,
)


class ManabaClient:
    def __init__(self, fetcher: Fetcher, cache: CourseCache | None = None) -> None:
        self._fetcher, self._cache = fetcher, cache

    async def get_courses(self, term: Term | None = None) -> list[Course]:
        # Always fetch the list so that enrollment changes are reflected
        course_ids = parse_course_ids(await self._fetcher.get("home_course"))
        # Wait for the rest even if one fails, and keep what was fetched in the cache
        results = await asyncio.gather(
            *(self._course(course_id) for course_id in course_ids), return_exceptions=True
        )
        if self._cache:
            self._cache.save()
        courses: list[Course] = []
        for result in results:
            if isinstance(result, BaseException):
                raise result
            courses.append(result)
        return [course for course in courses if term is None or course.in_term(term)]

    async def get_course(self, course_id: int) -> Course:
        course = await self._course(course_id)
        if self._cache:
            self._cache.save()
        return course

    async def get_contents(self, course_id: int) -> list[Content]:
        return parse_contents(await self._fetcher.get(f"course_{int(course_id)}_page"))

    async def get_content_page(self, path: str) -> ContentPage:
        """Read the body. manaba may mark it as read."""
        if not path.startswith("page_"):
            raise ValueError(f"コンテンツのパスではない: {path}")
        return parse_content_page(path, await self._fetcher.get(path))

    async def get_projects(self, course_id: int) -> list[Project]:
        return parse_projects(await self._fetcher.get(f"course_{int(course_id)}_project"))

    async def get_news_list(self, course_id: int) -> list[NewsSummary]:
        return parse_news_list(await self._fetcher.get(f"course_{int(course_id)}_news"))

    async def get_news(self, path: str) -> News:
        """Read the body. manaba may mark it as read."""
        if "_news_" not in path:
            raise ValueError(f"ニュースのパスではない: {path}")
        return parse_news(path, await self._fetcher.get(path))

    async def get_grades(self, course_id: int) -> list[Grade]:
        return parse_grades(await self._fetcher.get(f"course_{int(course_id)}_grade"))

    async def get_quizzes(self, course_id: int) -> list[Assignment]:
        return parse_quizzes(await self._fetcher.get(f"course_{int(course_id)}_query"))

    async def get_quiz(self, path: str) -> AssignmentDetail:
        """Read the period and status only. Never starts the quiz or reads its questions."""
        return await self._detail("query", path)

    async def get_reports(self, course_id: int) -> list[Assignment]:
        return parse_reports(await self._fetcher.get(f"course_{int(course_id)}_report"))

    async def get_report(self, path: str) -> AssignmentDetail:
        return await self._detail("report", path)

    async def get_surveys(self, course_id: int) -> list[Assignment]:
        return parse_surveys(await self._fetcher.get(f"course_{int(course_id)}_survey"))

    async def get_survey(self, path: str) -> AssignmentDetail:
        return await self._detail("survey", path)

    async def _detail(self, kind: str, path: str) -> AssignmentDetail:
        if not re.fullmatch(rf"course_\d+_{kind}_\d+", path):
            raise ValueError(f"{kind} のパスではない: {path}")
        return parse_assignment_detail(path, await self._fetcher.get(path))

    async def get_pending_tasks(self) -> list[Task]:
        tasks = parse_tasks(await self._fetcher.get("home_library_query"))
        no_deadline = datetime.max.replace(tzinfo=JST)
        return sorted(tasks, key=lambda task: task.deadline or no_deadline)

    async def _course(self, course_id: int) -> Course:
        if self._cache and (cached_course := self._cache.get(course_id)):
            return cached_course
        course = parse_course(course_id, await self._fetcher.get(f"course_{course_id}"))
        if self._cache:
            self._cache.put(course)
        return course
