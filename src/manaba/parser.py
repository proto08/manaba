"""Functions that turn HTML into values. They never communicate."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime
from zoneinfo import ZoneInfo

from selectolax.lexbor import LexborHTMLParser, LexborNode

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


# Text under these tags is not body text (BeautifulSoup's get_text skipped it too).
NOT_TEXT = frozenset({"script", "style", "template", "rt", "rp"})


def _soup(html: str) -> LexborNode:
    root = LexborHTMLParser(html).root
    if root is None:
        raise ParseError("HTML を解析できない")
    return root


def _select(node: LexborNode, selector: str) -> list[LexborNode]:
    """Like node.css, but only descendants. Lexbor also matches the node itself."""
    # Compare node identity: LexborNode == serializes both subtrees to HTML, which is quadratic.
    return [match for match in node.css(selector) if match.mem_id != node.mem_id]


def _select_one(node: LexborNode, selector: str) -> LexborNode | None:
    return next((match for match in node.css(selector) if match.mem_id != node.mem_id), None)


def _strings(node: LexborNode) -> Iterator[str]:
    """Yield the text nodes in document order, without comments and NOT_TEXT."""
    for descendant in node.traverse(include_text=True):
        text = descendant.text_content
        if text is None:
            continue
        parent = descendant.parent
        while parent is not None and parent.tag not in NOT_TEXT:
            parent = parent.parent
        if parent is None:
            yield text


def _stripped(node: LexborNode) -> list[str]:
    return [stripped for text in _strings(node) if (stripped := text.strip())]


def _text(node: LexborNode) -> str:
    return " ".join(word for text in _strings(node) for word in text.split())


def _attribute(node: LexborNode, name: str) -> str:
    """Return an attribute as a single string. An attribute without a value is empty."""
    attributes = node.attributes
    if name not in attributes:
        raise ParseError(f"<{node.tag}> に {name} がない")
    return attributes[name] or ""


def _children(node: LexborNode, tag: str) -> Iterator[LexborNode]:
    return (child for child in node.iter() if child.tag == tag)


def parse_course_ids(html: str) -> list[int]:
    matches = (
        re.fullmatch(r"course_(\d+)", _attribute(anchor, "href"))
        for anchor in _select(_soup(html), "a[href]")
    )
    course_ids = list(dict.fromkeys(int(match[1]) for match in matches if match is not None))
    if not course_ids:
        raise ParseError("コースが見つからない")
    return course_ids


def parse_course(course_id: int, html: str) -> Course:
    soup = _soup(html)
    name = _select_one(soup, "#coursename[title]")
    if name is None:
        raise ParseError(f"course_{course_id}: コース名がない")
    information = _select_one(soup, ".coursedata-info")
    parts = _text(information).split(" ", 1) if information is not None else []
    year = int(parts[0]) if parts and parts[0].isdigit() else None
    code = _select_one(soup, ".coursecode")
    teachers = [_text(teacher) for teacher in _select(soup, ".courseteacher") if _text(teacher)]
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


def _table_or_empty(soup: LexborNode, selector: str, empty_message: str) -> LexborNode | None:
    """Return the table. Only a screen that says there is nothing counts as empty."""
    table = _select_one(soup, selector)
    if table is None and empty_message not in "".join(_strings(soup)):
        raise ParseError(f"{selector} がない")
    return table


def parse_contents(html: str) -> list[Content]:
    table = _table_or_empty(
        _soup(html), "table.contentslist", "このコースにはコンテンツはありません"
    )
    contents = []
    for row in _select(table, "tr") if table is not None else []:
        link = _select_one(row, ".about-contents a[href]")
        information = _select_one(row, ".info-contents")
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


def _lines(node: LexborNode) -> str:
    """Extract the body text while keeping paragraph breaks."""
    lines = (" ".join(line.split()) for line in "\n".join(_strings(node)).splitlines())
    return "\n".join(line for line in lines if line)


def parse_news_list(html: str) -> list[NewsSummary]:
    table = _table_or_empty(_soup(html), "table.stdlist", "ニュースはありません")
    news = []
    for row in _select(table, "tr:not(.title)") if table is not None else []:
        cells = _select(row, "td")
        link = _select_one(row, "td.newstext a[href]")
        if len(cells) < 3 or link is None:
            raise ParseError("ニュースの行が想定と違う")
        news.append(
            NewsSummary(
                _attribute(link, "href"),
                _text(link),
                _text(cells[1]),
                _datetime(_text(cells[2])),
                _select_one(row, "td.newstext.unread") is not None,
            )
        )
    return news


def parse_news(path: str, html: str) -> News:
    soup = _soup(html)
    title = _select_one(soup, "h2.msg-subject")
    body = _select_one(soup, ".msg-text")
    information = _select_one(soup, ".msg-info")
    date = _select_one(soup, ".msg-date")
    if title is None or body is None or information is None or date is None:
        raise ParseError(f"{path}: ニュースの構造が想定と違う")
    for modified in _select(body, ".msg-lastmod"):
        modified.decompose()
    for caption in _select(information, ".msg-info-caption"):
        caption.decompose()
    links = [Link(_text(anchor), _attribute(anchor, "href")) for anchor in _select(body, "a[href]")]
    return News(path, _text(title), _text(information), _datetime(_text(date)), _lines(body), links)


def parse_content_page(path: str, html: str) -> ContentPage:
    soup = _soup(html)
    title = _select_one(soup, "h1.pagetitle")
    if title is None:
        raise ParseError(f"{path}: ページのタイトルがない")
    body = _select_one(soup, ".articletext")
    pages = [
        Link(_text(anchor), _attribute(anchor, "href"))
        for anchor in _select(soup, "ul.contentslist li a[href]")
    ]
    attachments = [
        Link(_text(anchor), _attribute(anchor, "href"))
        for anchor in _select(soup, ".inlineaf-description a[href]")
    ]
    return ContentPage(
        path, _text(title), _lines(body) if body is not None else "", pages, attachments
    )


def parse_projects(html: str) -> list[Project]:
    table = _table_or_empty(_soup(html), "table.stdlist", "プロジェクトはありません")
    projects = []
    for row in _select(table, "tr:not(.title)") if table is not None else []:
        cells = _select(row, "td")
        heading = _select_one(row, ".project-title")
        if len(cells) < 6 or heading is None:
            raise ParseError("プロジェクトの行が想定と違う")
        link = _select_one(heading, "a[href]")
        status = _stripped(cells[2])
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
    table = _select_one(_soup(html), "table.stdlist")
    if table is None:
        # The screen for zero tasks has not been observed. Do not silently return an empty list.
        raise ParseError("未提出課題の表がない")
    tasks = []
    for row in _select(table, "tr.row0, tr.row1"):
        cells = _select(row, "td")
        link = _select_one(row, ".myassignments-title a[href]")
        if len(cells) < 5 or link is None:
            raise ParseError("未提出課題の行が想定と違う")
        course = _select_one(cells[2], "a[href]")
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


def _status(cell: LexborNode) -> tuple[str, str | None]:
    """Split a cell such as "受付終了 / 提出済み (1ファイル)" into status and submission."""
    parts = [" ".join(string.split()) for string in _stripped(cell)]
    submission = " ".join(parts[1:])
    return (parts[0] if parts else ""), (None if submission in ("", "-") else submission)


def _assignments(html: str, empty_message: str) -> list[Assignment]:
    table = _table_or_empty(_soup(html), "table.stdlist", empty_message)
    assignments = []
    for row in _select(table, "tr:not(.title)") if table is not None else []:
        cells = _select(row, "td")
        heading = _select_one(row, "td h3")
        if len(cells) < 4 or heading is None:
            raise ParseError("課題の行が想定と違う")
        link = _select_one(heading, "a[href]")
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
    table = _select_one(_soup(html), "table.stdlist-report, table.stdlist-query")
    title = _select_one(table, "tr.title th") if table is not None else None
    if table is None or title is None:
        raise ParseError(f"{path}: 課題の表がない")
    for form in _select(table, "form"):  # Such as the add-to-calendar button
        form.decompose()
    fields = {}
    for row in _select(table, "tr"):
        header, cell = next(_children(row, "th"), None), next(_children(row, "td"), None)
        if header is not None and cell is not None:
            fields[_text(header)] = cell
    if "状態" not in fields:
        raise ParseError(f"{path}: 状態の欄がない")
    # Links such as "see the answers" are not part of the status
    for link in _select(fields["状態"], "a"):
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
    for title in _select(table, "h3.grade-title"):
        row = title.parent
        while row is not None and row.tag != "tr":
            row = row.parent
        cell = _select_one(row, "td.grade") if row is not None else None
        if cell is None:
            raise ParseError("成績の行が想定と違う")
        link = _select_one(cell, "a[href]")
        path = _attribute(link, "href") if link is not None else None
        if link is not None:
            link.decompose()  # The "review answers" link is not a score
        grades.append(Grade(_text(title), _text(cell) or None, path))
    if not grades:
        raise ParseError("成績の表に項目がない")
    return grades
