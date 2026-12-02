"""Read the settings and wire the components together. This is the only place that does so."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from curl_cffi.requests import AsyncSession

from .cache import CourseCache
from .client import ManabaClient
from .fetcher import ManabaFetcher
from .model import ManabaError, SessionExpired, Term
from .parser import JST
from .transport import CurlTransport

CONCURRENCY = 5


def default_cookie_name(base_url: str) -> str:
    url = urlsplit(base_url)
    return "_shibsession_" + f"default{url.scheme}://{url.netloc}/shibboleth".encode().hex()


def _required(name: str) -> str:
    value = os.environ.get(name)
    if value is None or value == "":
        sys.exit(f"環境変数 {name} を設定してください(.env.example を参照)")
    return value


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="manaba", description="manaba を読み取り専用で取得する")
    commands = parser.add_subparsers(dest="command")
    for name, text in (
        ("course", "コース詳細"),
        ("contents", "コンテンツ一覧"),
        ("projects", "プロジェクト一覧"),
        ("news", "コースニュース一覧"),
        ("grades", "成績一覧"),
        ("quizzes", "小テスト一覧"),
        ("reports", "レポート一覧"),
        ("surveys", "アンケート一覧"),
    ):
        commands.add_parser(name, help=text).add_argument("course_id", type=int)
    commands.add_parser("page", help="コンテンツの本文(既読になる可能性)").add_argument("path")
    commands.add_parser("article", help="ニュースの本文(既読になる可能性)").add_argument("path")
    courses = commands.add_parser("courses", help="コース一覧")
    courses.add_argument("--term", type=Term, choices=list(Term), help="学期で絞る")
    commands.add_parser("quiz", help="小テスト詳細").add_argument("path")
    commands.add_parser("report", help="レポート詳細").add_argument("path")
    commands.add_parser("survey", help="アンケート詳細").add_argument("path")
    return parser.parse_args(argv)


async def fetch(client: ManabaClient, args: argparse.Namespace):
    match args.command:
        case "course":
            return asdict(await client.get_course(args.course_id))
        case "contents":
            return [asdict(content) for content in await client.get_contents(args.course_id)]
        case "projects":
            return [asdict(project) for project in await client.get_projects(args.course_id)]
        case "news":
            return [asdict(news) for news in await client.get_news_list(args.course_id)]
        case "article":
            return asdict(await client.get_news(args.path))
        case "courses":
            return [asdict(course) for course in await client.get_courses(args.term)]
        case "quizzes":
            return [asdict(quiz) for quiz in await client.get_quizzes(args.course_id)]
        case "quiz":
            return asdict(await client.get_quiz(args.path))
        case "grades":
            return [asdict(grade) for grade in await client.get_grades(args.course_id)]
        case "reports":
            return [asdict(report) for report in await client.get_reports(args.course_id)]
        case "surveys":
            return [asdict(survey) for survey in await client.get_surveys(args.course_id)]
        case "report":
            return asdict(await client.get_report(args.path))
        case "survey":
            return asdict(await client.get_survey(args.path))
        case "page":
            return asdict(await client.get_content_page(args.path))
    courses = await client.get_courses()
    tasks = await client.get_pending_tasks()
    return {
        "fetched_at": datetime.now(JST).isoformat(timespec="seconds"),
        "courses": [asdict(course) for course in courses],
        "pending_tasks": [asdict(task) for task in tasks],
    }


async def run(args: argparse.Namespace):
    base_url = _required("MANABA_BASE_URL")
    if urlsplit(base_url).scheme != "https":
        sys.exit()
    cookie_name = os.environ.get("MANABA_COOKIE_NAME") or default_cookie_name(base_url)
    cookies = {cookie_name: _required("MANABA_COOKIE_VALUE")}

    async with AsyncSession(
        impersonate="chrome", cookies=cookies, timeout=30, max_clients=CONCURRENCY
    ) as session:
        client = ManabaClient(
            ManabaFetcher(CurlTransport(session), base_url, limit=CONCURRENCY),
            CourseCache(Path("data/courses.json")),
        )
        return await fetch(client, args)


def main() -> None:
    args = parse_args()
    try:
        result = asyncio.run(run(args))
    except SessionExpired:
        sys.exit("cookie expired")
    except (ManabaError, ValueError) as error:
        sys.exit(f"failed to fetch: {type(error).__name__}: {error}")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=datetime.isoformat))


if __name__ == "__main__":
    main()
