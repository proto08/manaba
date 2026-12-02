"""Communication rules specific to manaba."""

from __future__ import annotations

import asyncio
import re
from typing import Protocol
from urllib.parse import urlsplit

from .model import SessionExpired, UnexpectedResponse
from .transport import Transport

# Read-only screens only. Before adding one, check that it does not change any state.
ALLOWED = re.compile(
    r"home_course|home_library_query|course_\d+(_page|_project|_grade|_(news|query|report|survey)(_\d+)?)?|page_\d+c\d+(_\d+)?"
)
LOGIN_HOSTS = frozenset({"login.windows.net", "login.microsoftonline.com"})


class Fetcher(Protocol):
    async def get(self, path: str) -> str: ...


class ManabaFetcher:
    def __init__(self, transport: Transport, base_url: str, limit: int = 5) -> None:
        self._transport = transport
        self._base = base_url.rstrip("/") + "/"
        self._slots = asyncio.Semaphore(limit)

    async def get(self, path: str) -> str:
        if not ALLOWED.fullmatch(path):
            raise ValueError(f"許可していないパス: {path}")
        async with self._slots:
            response = await self._transport.send(self._base + path)
        if 300 <= response.status < 400 and urlsplit(response.location).hostname in LOGIN_HOSTS:
            raise SessionExpired(path)
        if response.status != 200:
            raise UnexpectedResponse(f"{path}: HTTP {response.status}")
        return response.text
