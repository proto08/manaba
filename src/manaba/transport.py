from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from curl_cffi.requests import AsyncSession
from curl_cffi.requests import Response as CurlResponse


@dataclass(frozen=True)
class Response:
    status: int
    text: str
    location: str = ""


class Transport(Protocol):
    async def send(self, url: str) -> Response: ...


class CurlTransport:
    def __init__(self, session: AsyncSession[CurlResponse]) -> None:
        self._session = session

    async def send(self, url: str) -> Response:
        response = await self._session.get(url, allow_redirects=False)
        return Response(response.status_code, response.text, response.headers.get("location", ""))
