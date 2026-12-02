"""Functions that turn HTML into values. They never communicate."""

from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Comment, Tag

from .model import (
    Assignment,
    AssignmentDetail,
    Content,
    ContentPage,
    Course,
    Grade,
    Link,
    News,
    NewsSummary,
    ParseError,
    Project,
    ReceptionStatus,
    Submission,
    SubmitMethod,
    Task,
    TaskKind,
)

JST = ZoneInfo("Asia/Tokyo")

# Mapping from the wording on the screen to enums. Anything not listed becomes UNKNOWN.
RECEPTION = {
    "受付開始待ち": ReceptionStatus.UPCOMING,
    "受付中": ReceptionStatus.OPEN,
    "受付終了": ReceptionStatus.CLOSED,
}
TASK_KINDS = {
    "小テスト": TaskKind.QUERY,
    "アンケート": TaskKind.SURVEY,
    "レポート": TaskKind.REPORT,
    "プロジェクト": TaskKind.PROJECT,
    "ドリル": TaskKind.DRILL,
}
METHODS = {"個人": SubmitMethod.INDIVIDUAL, "チーム": SubmitMethod.TEAM}


def _submission(text: str | None) -> Submission | None:
    if text is None:
        return None
    if text.startswith("提出済み"):
        return Submission.SUBMITTED
    if text.startswith(("未提出", "まだ提出していません", "提出しませんでした")):
        return Submission.NOT_SUBMITTED
    return Submission.UNKNOWN


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def _text(tag: Tag) -> str:
    return " ".join(tag.get_text(" ", strip=True).split())


def _attribute(tag: Tag, name: str) -> str:
    """Return an attribute as a single string."""
    value = tag.get(name)
    if not isinstance(value, str):
        raise ParseError(f"<{tag.name}> に {name} がない")
    return value


def parse_course_ids(html: str) -> list[int]:
    matches = (
        re.fullmatch(r"course_(\d+)", _attribute(anchor, "href"))
        for anchor in _soup(html).select("a[href]")
    )
    course_ids = list(dict.fromkeys(int(match[1]) for match in matches if match is not None))
    if not course_ids:
        raise ParseError("コースが見つからない")
    return course_ids


def parse_course(course_id: int, html: str) -> Course:
    soup = _soup(html)
    name = soup.select_one("#coursename[title]")
    if name is None:
        raise ParseError(f"course_{course_id}: コース名がない")
    information = soup.select_one(".coursedata-info")
    parts = _text(information).split(" ", 1) if information is not None else []
    year = int(parts[0]) if parts and parts[0].isdigit() else None
    code = soup.select_one(".coursecode")
    teachers = [_text(teacher) for teacher in soup.select(".courseteacher") if _text(teacher)]
    return Course(
        course_id,
        _attribute(name, "title"),
        year,
        parts[1] if len(parts) > 1 else None,
        _text(code) or None if code is not None else None,
        "、".join(teachers) or None,
    )


def _integer(text: str) -> int | None:
    return int(text) if text.isdigit() else None


def _table_or_empty(soup: BeautifulSoup, selector: str, empty_message: str) -> Tag | None:
    """Return the table. Only a screen that says there is nothing counts as empty."""
    table = soup.select_one(selector)
    if table is None and empty_message not in soup.get_text():
        raise ParseError(f"{selector} がない")
    return table


def parse_contents(html: str) -> list[Content]:
    table = _table_or_empty(
        _soup(html), "table.contentslist", "このコースにはコンテンツはありません"
    )
    contents = []
    for row in table.select("tr") if table is not None else []:
        link = row.select_one(".about-contents a[href]")
        information = row.select_one(".info-contents")
        if link is None or information is None:
            raise ParseError("コンテンツの行が想定と違う")
        count = re.search(r"全\s*(\d+)\s*ページ", _text(information))
        updated = re.search(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", _text(information))
        contents.append(
            Content(
                _attribute(link, "href"),
                _text(link),
                int(count[1]) if count else None,
                _datetime(updated[0]) if updated else None,
            )
        )
    return contents


def _lines(tag: Tag) -> str:
    """Extract the body text while keeping paragraph breaks."""
    for hidden in tag(["script", "style"]):
        hidden.decompose()
    lines = (" ".join(line.split()) for line in tag.get_text("\n").splitlines())
    return "\n".join(line for line in lines if line)


def parse_news_list(html: str) -> list[NewsSummary]:
    table = _table_or_empty(_soup(html), "table.stdlist", "ニュースはありません")
    news = []
    for row in table.select("tr:not(.title)") if table is not None else []:
        cells = row.find_all("td")
        link = row.select_one("td.newstext a[href]")
        if len(cells) < 3 or link is None:
            raise ParseError("ニュースの行が想定と違う")
        news.append(
            NewsSummary(
                _attribute(link, "href"),
                _text(link),
                _text(cells[1]),
                _datetime(_text(cells[2])),
                row.select_one("td.newstext.unread") is not None,
            )
        )
    return news


def parse_news(path: str, html: str) -> News:
    soup = _soup(html)
    title = soup.select_one("h2.msg-subject")
    body = soup.select_one(".msg-text")
    information = soup.select_one(".msg-info")
    date = soup.select_one(".msg-date")
    if title is None or body is None or information is None or date is None:
        raise ParseError(f"{path}: ニュースの構造が想定と違う")
    for comment in title.find_all(string=lambda string: isinstance(string, Comment)):
        comment.extract()
    for modified in body.select(".msg-lastmod"):
        modified.decompose()
    for caption in information.select(".msg-info-caption"):
        caption.decompose()
    links = [Link(_text(anchor), _attribute(anchor, "href")) for anchor in body.select("a[href]")]
    return News(path, _text(title), _text(information), _datetime(_text(date)), _lines(body), links)


def parse_content_page(path: str, html: str) -> ContentPage:
    soup = _soup(html)
    title = soup.select_one("h1.pagetitle")
    if title is None:
        raise ParseError(f"{path}: ページのタイトルがない")
    body = soup.select_one(".articletext")
    pages = [
        Link(_text(anchor), _attribute(anchor, "href"))
        for anchor in soup.select("ul.contentslist li a[href]")
    ]
    attachments = [
        Link(_text(anchor), _attribute(anchor, "href"))
        for anchor in soup.select(".inlineaf-description a[href]")
    ]
    return ContentPage(
        path, _text(title), _lines(body) if body is not None else "", pages, attachments
    )


def parse_projects(html: str) -> list[Project]:
    table = _table_or_empty(_soup(html), "table.stdlist", "プロジェクトはありません")
    projects = []
    for row in table.select("tr:not(.title)") if table is not None else []:
        cells = row.find_all("td")
        heading = row.select_one(".project-title")
        if len(cells) < 6 or heading is None:
            raise ParseError("プロジェクトの行が想定と違う")
        link = heading.select_one("a[href]")
        status = list(cells[2].stripped_strings)
        submission = " ".join(status[1:])
        method = _text(cells[1])
        status_text = status[0] if status else ""
        submission_text = None if submission in ("", "-") else submission
        projects.append(
            Project(
                _text(heading),
                _attribute(link, "href") if link is not None else None,
                None if method in ("", "-") else METHODS.get(method, SubmitMethod.UNKNOWN),
                method,
                RECEPTION.get(status_text, ReceptionStatus.UNKNOWN),
                status_text,
                _submission(submission_text),
                submission_text,
                _datetime(_text(cells[3])),
                _datetime(_text(cells[4])),
                _integer(_text(cells[5])),
            )
        )
    return projects


def _datetime(text: str) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=JST)
    except ValueError as error:
        raise ParseError(f"日時の形式が想定と違う: {text!r}") from error


def parse_tasks(html: str) -> list[Task]:
    table = _soup(html).select_one("table.stdlist")
    if table is None:
        # The screen for zero tasks has not been observed. Do not silently return an empty list.
        raise ParseError("未提出課題の表がない")
    tasks = []
    for row in table.select("tr.row0, tr.row1"):
        cells = row.find_all("td")
        link = row.select_one(".myassignments-title a[href]")
        if len(cells) < 5 or link is None:
            raise ParseError("未提出課題の行が想定と違う")
        course = cells[2].select_one("a[href]")
        if course is None:
            raise ParseError("未提出課題のコースが分からない")
        course_id = re.fullmatch(r"course_(\d+)", _attribute(course, "href"))
        if course_id is None:
            raise ParseError("未提出課題のコースが分からない")
        kind = _text(cells[0])
        tasks.append(
            Task(
                TASK_KINDS.get(kind, TaskKind.UNKNOWN),
                kind,
                _text(link),
                int(course_id[1]),
                _text(course),
                _attribute(link, "href"),
                _datetime(_text(cells[4])),
            )
        )
    return tasks


def _status(cell: Tag) -> tuple[str, str | None]:
    """Split a cell such as "受付終了 / 提出済み (1ファイル)" into status and submission."""
    parts = [" ".join(string.split()) for string in cell.stripped_strings]
    submission = " ".join(parts[1:])
    return (parts[0] if parts else ""), (None if submission in ("", "-") else submission)


def _assignments(html: str, empty_message: str) -> list[Assignment]:
    table = _table_or_empty(_soup(html), "table.stdlist", empty_message)
    assignments = []
    for row in table.select("tr:not(.title)") if table is not None else []:
        cells = row.find_all("td")
        heading = row.select_one("td h3")
        if len(cells) < 4 or heading is None:
            raise ParseError("課題の行が想定と違う")
        link = heading.select_one("a[href]")
        status, submission = _status(cells[1])
        assignments.append(
            Assignment(
                _text(heading),
                _attribute(link, "href") if link is not None else None,
                RECEPTION.get(status, ReceptionStatus.UNKNOWN),
                status,
                _submission(submission),
                submission,
                _datetime(_text(cells[2])),
                _datetime(_text(cells[3])),
            )
        )
    return assignments


def parse_quizzes(html: str) -> list[Assignment]:
    return _assignments(html, "このコースには現在小テストはありません")


def parse_reports(html: str) -> list[Assignment]:
    return _assignments(html, "このコースには現在レポートはありません")


def parse_surveys(html: str) -> list[Assignment]:
    return _assignments(html, "このコースには現在アンケートはありません")


def parse_assignment_detail(path: str, html: str) -> AssignmentDetail:
    table = _soup(html).select_one("table.stdlist-report, table.stdlist-query")
    title = table.select_one("tr.title th") if table is not None else None
    if table is None or title is None:
        raise ParseError(f"{path}: 課題の表がない")
    for form in table.select("form"):  # Such as the add-to-calendar button
        form.decompose()
    fields = {}
    for row in table.select("tr"):
        header, cell = row.find("th", recursive=False), row.find("td", recursive=False)
        if header is not None and cell is not None:
            fields[_text(header)] = cell
    if "状態" not in fields:
        raise ParseError(f"{path}: 状態の欄がない")
    for link in fields["状態"].select(
        "a"
    ):  # Links such as "see the answers" are not part of the status
        link.decompose()
    status, submission = _status(fields["状態"])

    def date(label: str) -> datetime | None:
        if label not in fields:
            return None
        text = _text(fields[label])
        found = re.search(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", text)
        return _datetime(found[0]) if found else None

    body = fields.get("問題")
    if body is None:
        body = fields.get("課題に関する説明")
    description = _lines(body) if body is not None else ""

    def optional(label: str) -> str | None:
        return _text(fields[label]) or None if label in fields else None

    return AssignmentDetail(
        path,
        _text(title),
        description,
        RECEPTION.get(status, ReceptionStatus.UNKNOWN),
        status,
        _submission(submission),
        submission,
        date("受付開始日時"),
        date("受付終了日時"),
        optional("制限時間"),
        optional("合格条件"),
    )


def parse_grades(html: str) -> list[Grade]:
    soup = _soup(html)
    table = _table_or_empty(soup, "table.stdlist", "現在公開されている成績はありません")
    if table is None:
        return []
    grades = []
    for title in table.select("h3.grade-title"):
        row = title.find_parent("tr")
        cell = row.select_one("td.grade") if row is not None else None
        if cell is None:
            raise ParseError("成績の行が想定と違う")
        link = cell.select_one("a[href]")
        path = _attribute(link, "href") if link is not None else None
        if link is not None:
            link.decompose()  # The "review answers" link is not a score
        grades.append(Grade(_text(title), _text(cell) or None, path))
    if not grades:
        raise ParseError("成績の表に項目がない")
    return grades
