from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class ReceptionStatus(StrEnum):
    UPCOMING = "upcoming"
    OPEN = "open"
    CLOSED = "closed"
    UNKNOWN = "unknown"


class Submission(StrEnum):
    SUBMITTED = "submitted"
    NOT_SUBMITTED = "not_submitted"
    UNKNOWN = "unknown"


class TaskKind(StrEnum):
    QUERY = "query"  # Quiz
    SURVEY = "survey"
    REPORT = "report"
    PROJECT = "project"
    DRILL = "drill"
    UNKNOWN = "unknown"


class SubmitMethod(StrEnum):
    INDIVIDUAL = "individual"
    TEAM = "team"
    UNKNOWN = "unknown"


class Term(StrEnum):
    SPRING = "spring"  # Spring term (including the first and second halves)
    AUTUMN = "autumn"  # Autumn term


@dataclass(frozen=True)
class Course:
    id: int
    name: str
    year: int | None = None
    schedule: str | None = None  # Example: "秋学期 金 1限" (autumn term, Friday, 1st period)
    code: str | None = None
    teacher: str | None = None

    def in_term(self, term: Term) -> bool:
        """A course without schedule information belongs to no term."""
        schedule = self.schedule or ""
        prefix = {Term.SPRING: "春学期", Term.AUTUMN: "秋学期"}[term]
        return schedule.startswith((prefix, "通年"))


@dataclass(frozen=True)
class Task:
    kind: TaskKind
    kind_text: str  # The wording shown on the screen
    title: str
    course_id: int
    course_name: str
    path: str
    deadline: datetime | None


@dataclass(frozen=True)
class Content:
    """One entry in the course contents list."""

    path: str
    title: str
    page_count: int | None
    updated_at: datetime | None


@dataclass(frozen=True)
class Link:
    title: str
    url: str  # Relative to /ct/, or an absolute external URL


@dataclass(frozen=True)
class ContentPage:
    path: str
    title: str
    text: str
    pages: list[Link]  # Table of contents within the same content
    attachments: list[Link]  # Listed only. Nothing is downloaded.


@dataclass(frozen=True)
class Project:
    title: str
    path: str | None  # Some projects have no link to a detail page
    method: SubmitMethod | None
    method_text: str
    status: ReceptionStatus
    status_text: str
    submission: Submission | None
    submission_text: str | None
    start: datetime | None
    deadline: datetime | None
    team_count: int | None


@dataclass(frozen=True)
class NewsSummary:
    path: str
    title: str
    author: str
    published_at: datetime | None
    unread: bool


@dataclass(frozen=True)
class News:
    path: str
    title: str
    author: str
    published_at: datetime | None
    text: str
    links: list[Link]


@dataclass(frozen=True)
class Assignment:
    """One entry in a list of quizzes, reports or surveys."""

    title: str
    path: str | None
    status: ReceptionStatus
    status_text: str
    submission: Submission | None
    submission_text: str | None  # Example: "提出済み (1ファイル)" (submitted, 1 file)
    start: datetime | None
    deadline: datetime | None


@dataclass(frozen=True)
class AssignmentDetail:
    path: str
    title: str
    description: str  # May be empty
    status: ReceptionStatus
    status_text: str
    submission: Submission | None
    submission_text: str | None
    start: datetime | None
    deadline: datetime | None
    time_limit: str | None = None  # Quizzes only
    pass_condition: str | None = None  # Quizzes only


@dataclass(frozen=True)
class Grade:
    title: str
    score: str | None  # Kept as a string because it can be a letter grade or another wording
    result_path: str | None


class ManabaError(Exception):
    pass


class SessionExpired(ManabaError):
    """The cookie has expired."""


class UnexpectedResponse(ManabaError):
    """An unexpected status code or redirect."""


class ParseError(ManabaError):
    """The structure of the screen differs from what was expected."""
