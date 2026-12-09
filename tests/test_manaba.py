import asyncio

import pytest

from manaba.cache import CourseCache
from manaba.client import ManabaClient
from manaba.fetcher import ManabaFetcher
from manaba.model import (
    Course,
    ParseError,
    ReceptionStatus,
    SessionExpired,
    Submission,
    SubmitMethod,
    TaskKind,
    Term,
    UnexpectedResponse,
)
from manaba.parser import (
    parse_assignment_detail,
    parse_content_page,
    parse_contents,
    parse_course,
    parse_grades,
    parse_news,
    parse_news_list,
    parse_projects,
    parse_quizzes,
    parse_reports,
    parse_surveys,
    parse_tasks,
)
from manaba.transport import Response

COURSE_LIST_HTML = '<a href="course_1">A</a><a href="course_2">B</a><a href="course_1">A</a>'


def course_page(course_id):
    return (
        f'<a id="coursename" title="科目{course_id}">x</a>'
        f'<span class="coursedata-info">2026 <span>秋学期 月 {course_id}限</span></span>'
    )


def task_row(title, deadline):
    return (
        '<tr class="row0"><td>レポート</td>'
        f'<td><div class="myassignments-title"><a href="course_1_report_9">{title}</a></div></td>'
        '<td><a href="course_1">科目1</a></td><td></td>'
        f"<td>{deadline}</td></tr>"
    )


class FakeFetcher:
    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    async def get(self, path):
        self.calls.append(path)
        if path == self.fail:
            raise UnexpectedResponse(path)
        if path == "home_course":
            return COURSE_LIST_HTML
        if path == "home_library_query":
            rows = task_row("期限なし", "") + task_row("期限あり", "2026-01-02 23:55")
            return f'<table class="stdlist">{rows}</table>'
        await asyncio.sleep(0.01)
        return course_page(int(path.split("_")[1]))


class FakeTransport:
    def __init__(self, response):
        self.response, self.urls = response, []

    async def send(self, url):
        self.urls.append(url)
        return self.response


def test_courses_keep_order_without_duplicates():
    courses = asyncio.run(ManabaClient(FakeFetcher()).get_courses())
    assert [(course.id, course.schedule) for course in courses] == [
        (1, "秋学期 月 1限"),
        (2, "秋学期 月 2限"),
    ]


def test_tasks_sorted_by_deadline_with_none_last():
    tasks = asyncio.run(ManabaClient(FakeFetcher()).get_pending_tasks())
    assert [task.title for task in tasks] == ["期限あり", "期限なし"]
    first = tasks[0]
    assert (first.kind, first.kind_text, first.course_id, first.course_name) == (
        TaskKind.REPORT,
        "レポート",
        1,
        "科目1",
    )


def test_missing_task_table_is_an_error():
    with pytest.raises(ParseError):
        parse_tasks("<html></html>")


def test_cache_hit_expiry_and_partial_failure(tmp_path):
    path, now = tmp_path / "data" / "courses.json", [1000.0]

    def fetch(fail=None):
        fetcher = FakeFetcher(fail)
        cache = CourseCache(path, clock=lambda: now[0])
        asyncio.run(ManabaClient(fetcher, cache).get_courses())
        return fetcher.calls

    with pytest.raises(UnexpectedResponse):
        fetch(fail="course_1")
    assert fetch() == ["home_course", "course_1"]  # course_2, which succeeded, was kept
    assert fetch() == ["home_course"]
    assert path.stat().st_mode & 0o777 == 0o600
    assert "<" not in path.read_text(encoding="utf-8")
    now[0] += 25 * 3600
    assert len(fetch()) == 3
    path.write_text('{"version": 0}')
    assert len(fetch()) == 3


@pytest.mark.parametrize(
    "path",
    [
        "logout",
        "home_favoritecourse_1_set___",
        "course_1_query_2?answer=1",
        "course_1_page?action",
        "page_1c2_3_4/file.pdf",
        "../x",
    ],
)
def test_disallowed_path_is_never_sent(path):
    transport = FakeTransport(Response(200, ""))
    with pytest.raises(ValueError):
        asyncio.run(ManabaFetcher(transport, "https://example.test/ct/").get(path))
    assert transport.urls == []


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (Response(302, "", "https://login.windows.net/x/saml2"), SessionExpired),
        (Response(302, "", "/elsewhere"), UnexpectedResponse),
        (Response(500, ""), UnexpectedResponse),
    ],
)
def test_bad_responses(response, error):
    fetcher = ManabaFetcher(FakeTransport(response), "https://example.test/ct/")
    with pytest.raises(error):
        asyncio.run(fetcher.get("home_course"))


def test_course_detail():
    html = (
        course_page(1)
        + '<div class="coursecode">123</div><span class="courseteacher">架空 太郎</span>'
    )
    course = parse_course(1, html)
    assert (course.code, course.teacher) == ("123", "架空 太郎")


def test_contents_and_empty_message():
    html = (
        '<table class="contentslist"><tr><td class="about-contents"><a href="page_5c1">第1回</a></td>'
        '<td class="info-contents">全 2 ページ<br>2026-01-02 10:00</td></tr></table>'
    )
    [content] = parse_contents(html)
    assert content.updated_at is not None
    assert (content.path, content.page_count, content.updated_at.hour) == ("page_5c1", 2, 10)
    assert parse_contents("<p>このコースにはコンテンツはありません。</p>") == []
    with pytest.raises(ParseError):
        parse_contents("<html></html>")


def test_content_page():
    html = (
        '<ul class="contentslist"><li><a href="page_5c1_2">次の回</a></li></ul>'
        '<h1 class="pagetitle">第1回</h1><div class="articletext"><p>本文</p><script>x()</script>'
        '<div class="inlineaf-description"><a href="page_5c1_2_3/a.pdf">a.pdf</a></div></div>'
    )
    page = parse_content_page("page_5c1", html)
    assert page.text == "本文\na.pdf"
    assert page.pages[0].url == "page_5c1_2"
    assert page.attachments[0].title == "a.pdf"


def test_projects():
    row = (
        '<tr class="row"><td><h3 class="project-title">{title}</h3></td><td>チーム</td>'
        "<td>受付中<br>{done}</td><td>2026-01-01 09:00</td><td></td><td>5</td></tr>"
    )
    html = (
        '<table class="stdlist"><tr class="title"><th>タイトル</th></tr>'
        + row.format(title='<a href="course_1_project_2">課題A</a>', done="<span>提出済み</span>")
        + row.format(title="課題B", done="-")
        + "</table>"
    )
    first, second = parse_projects(html)
    assert (first.path, first.submission, first.deadline) == (
        "course_1_project_2",
        Submission.SUBMITTED,
        None,
    )
    assert first.method == SubmitMethod.TEAM
    assert (second.path, second.submission, second.team_count) == (None, None, 5)
    assert parse_projects("<p>プロジェクトはありません。</p>") == []


def test_news_list_and_article():
    html = (
        '<table class="stdlist"><tr class="title"><th>タイトル</th></tr>'
        '<tr class="row1"><td class="newstext unread"><a href="course_1_news_2">お知らせ</a></td>'
        "<td>架空 太郎</td><td> 2026-01-02 10:00 </td></tr></table>"
    )
    [item] = parse_news_list(html)
    assert (item.path, item.author, item.unread) == ("course_1_news_2", "架空 太郎", True)
    assert parse_news_list("<p>ニュースはありません。</p>") == []

    article = parse_news(
        "course_1_news_2",
        '<h2 class="msg-subject"><!--id-->お知らせ</h2><span class="msg-date">2026-01-02  10:00 </span>'
        '<div class="msg-info"><span class="msg-info-caption">投稿者</span><a>架空 太郎</a></div>'
        '<div class="msg-text"><p>本文 <a href="https://example.test/">詳細</a></p>'
        '<div class="msg-lastmod">最終更新</div></div>',
    )
    assert (article.title, article.author, article.text) == ("お知らせ", "架空 太郎", "本文\n詳細")
    assert article.links[0].url == "https://example.test/"


def test_reports_and_surveys():
    html = (
        '<table class="stdlist"><tr class="title"><th>タイトル</th></tr><tr class="row">'
        '<td><h3><a href="course_1_report_2">第1回</a></h3></td>'
        "<td><div>受付終了</div><strong>提出済み</strong> (1ファイル)</td>"
        "<td>2026-01-01 09:00</td><td>2026-01-02 00:00</td></tr></table>"
    )
    [report] = parse_reports(html)
    assert (report.status, report.submission) == (ReceptionStatus.CLOSED, Submission.SUBMITTED)
    assert report.submission_text == "提出済み (1ファイル)"
    assert parse_reports("<p>このコースには現在レポートはありません。</p>") == []
    assert parse_surveys("<p>このコースには現在アンケートはありません。</p>") == []
    with pytest.raises(ParseError):
        parse_surveys("<p>このコースには現在レポートはありません。</p>")


def test_assignment_detail():
    html = (
        '<table class="stdlist stdlist-report"><tr class="title"><th colspan="2">第1回</th></tr>'
        "<tr><th>問題</th><td>提出してください。<br>期限厳守</td></tr>"
        "<tr><th>受付終了日時</th><td>2026-01-02  10:50<form><input></form></td></tr>"
        "<tr><th>状態</th><td>受付中<br></td></tr></table>"
    )
    detail = parse_assignment_detail("course_1_report_2", html)
    assert detail.description == "提出してください。\n期限厳守"
    assert (detail.status, detail.submission, detail.start) == (ReceptionStatus.OPEN, None, None)
    assert detail.deadline is not None
    assert detail.deadline.minute == 50


def test_grades():
    html = (
        '<table class="stdlist"><tr><td><h3 class="grade-title">Unit 1</h3></td>'
        '<td class="grade"> 95 <br><a href="course_1_query_2">回答の確認</a></td>'
        "<td><table><tr><td>95</td></tr></table></td></tr></table>"
    )
    [grade] = parse_grades(html)
    assert (grade.title, grade.score, grade.result_path) == ("Unit 1", "95", "course_1_query_2")
    assert parse_grades("<p>現在公開されている成績はありません。</p>") == []


@pytest.mark.parametrize("path", ["course_1_survey_2", "course_1_report", "logout"])
def test_report_detail_rejects_other_paths(path):
    fetcher = FakeFetcher()
    with pytest.raises(ValueError):
        asyncio.run(ManabaClient(fetcher).get_report(path))
    assert fetcher.calls == []


def test_unknown_wording_is_kept_as_text():
    html = (
        '<table class="stdlist"><tr class="row"><td><h3>課題</h3></td>'
        "<td>審査中<br>保留</td><td></td><td></td></tr></table>"
    )
    [item] = parse_reports(html)
    assert (item.status, item.status_text) == (ReceptionStatus.UNKNOWN, "審査中")
    assert (item.submission, item.submission_text) == (Submission.UNKNOWN, "保留")


def test_courses_filtered_by_term():
    client = ManabaClient(FakeFetcher())
    assert len(asyncio.run(client.get_courses(Term.AUTUMN))) == 2
    assert asyncio.run(client.get_courses(Term.SPRING)) == []


@pytest.mark.parametrize(
    ("schedule", "spring", "autumn"),
    [("春学期前半 水 1限", True, False), ("秋学期 月 1限", False, True), (None, False, False)],
)
def test_in_term(schedule, spring, autumn):
    course = Course(1, "科目", schedule=schedule)
    assert (course.in_term(Term.SPRING), course.in_term(Term.AUTUMN)) == (spring, autumn)


def test_quiz_list_and_detail():
    assert parse_quizzes("<p>このコースには現在小テストはありません。</p>") == []
    detail = parse_assignment_detail(
        "course_1_query_2",
        '<table class="stdlist stdlist-query"><tr class="title"><th colspan="2">Unit 1</th></tr>'
        "<tr><th>制限時間</th><td>10分間</td></tr>"
        '<tr><th>状態</th><td>受付終了<br>提出しませんでした。<a href="x">正解はこちら</a></td></tr>'
        "</table>",
    )
    assert (detail.time_limit, detail.pass_condition) == ("10分間", None)
    assert detail.submission == Submission.NOT_SUBMITTED
    assert detail.submission_text is not None
    assert "正解" not in detail.submission_text


def test_text_skips_comments_scripts_and_ruby_and_decodes_entities():
    article = parse_news(
        "course_1_news_2",
        '<h2 class="msg-subject">お知<b>ら</b>せ<!--x--></h2><span class="msg-date">2026-01-02 10:00</span>'
        '<div class="msg-info"><ruby>架空<rt>かくう</rt></ruby>&nbsp;太郎</div>'
        '<div class="msg-text"><p>一行目<br>二<b>行</b>目</p><style>p{}</style><!--hidden-->'
        '<a href="course_1?a=1&amp;b=2">A &amp; B</a></div>',
    )
    assert (article.title, article.author) == ("お知 ら せ", "架空 太郎")
    assert article.text == "一行目\n二\n行\n目\nA & B"
    assert article.links[0].url == "course_1?a=1&b=2"


def test_selectors_do_not_match_the_node_itself():
    html = (
        '<table class="stdlist"><tr class="row"><td><a class="project-title" href="x">P</a></td>'
        "<td>個人</td><td>受付中</td><td></td><td></td><td></td></tr></table>"
    )
    [project] = parse_projects(html)
    assert (project.title, project.path) == ("P", None)
