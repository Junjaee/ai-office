"""방송 출연 기록 — 유튜브 공식 창구(Data API v3)로 그 방송의 영상을 찾는다.

공식 창구는 영상 목록·게시 시각·길이만 준다(자막은 영상 주인만 받을 수 있다 → broadcast_caption.py).
검색 대신 채널의 "올린 영상 목록"을 쓴다: 50개에 1단위라 싸고, 게시 시각이 정확해 캘린더의 방송과
같은 날 것인지 가릴 수 있다. 영상을 고르는 규칙(window·candidates·rank)은 순수 함수다.

공개 저장소라 예외 문구에 주소·열쇠·영상 제목을 싣지 않는다(HTTP 상태와 오류 종류만).
설계: docs/superpowers/specs/2026-12-01-방송-출연-기록-design.md (3.1절 · 5.2절 ②)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

import requests

from broadcast_calendar import KST, Airing

API = "https://www.googleapis.com/youtube/v3"
MIN_SEC, FULL_SEC = 600, 3600      # 10분 미만은 발췌, 60분 이상은 방송 전체
LIVE_DAYS, RECORDED_DAYS = 3, 14   # 방송 뒤 며칠 안에 올라온 영상까지 보나
MAX_PAGES = 200                    # 올린 영상 목록을 넘겨 보는 상한(50개씩 → 1만 개)


@dataclass(frozen=True)
class Video:
    video_id: str
    title: str
    published: datetime            # KST
    channel_id: str
    length_sec: int = 0            # durations() 를 거치기 전에는 0


class YoutubeError(RuntimeError):
    """공식 창구 호출 실패. 메시지에는 HTTP 상태와 오류 종류만 담는다."""


def _get(session, path: str, params: dict, what: str) -> dict:
    try:
        res = session.get(f"{API}/{path}", params=params, timeout=25)
    except requests.RequestException as exc:
        # requests 의 예외 문구에는 주소(열쇠 포함)가 들어 있다 — 원인 사슬까지 끊는다
        raise YoutubeError(f"{what} 연결 실패 ({type(exc).__name__})") from None
    if res.status_code != 200:
        raise YoutubeError(f"{what} HTTP {res.status_code}")
    return res.json()


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(KST)


def uploads(channel_id: str, since: datetime, api_key: str, session, max_pages: int = MAX_PAGES) -> list[Video]:
    """채널이 올린 영상을 최신순으로. 한 쪽이 전부 since 보다 오래됐으면 그 쪽까지만 받는다.

    몇 쪽을 넘길지는 채널마다 크게 다르다 — KBS 1라디오는 하루 15개쯤, 뉴스TVCHOSUN 은 하루 150개쯤 올려서
    2주 전 방송에 닿으려면 40쪽을 넘겨야 한다(2026-12-01 실측). 그래서 since 에 닿을 때까지 넘기고,
    max_pages 는 끝없이 도는 것만 막는 상한이다(한 쪽에 1단위라 비용은 작다).
    """
    playlist = "UU" + channel_id[2:]            # 채널 id UC… 의 올린 영상 목록은 UU…
    out: list[Video] = []
    token = None
    for _ in range(max_pages):
        params = {"part": "snippet,contentDetails", "playlistId": playlist, "maxResults": 50, "key": api_key}
        if token:
            params["pageToken"] = token
        data = _get(session, "playlistItems", params, "영상 목록")
        batch: list[Video] = []
        for it in data.get("items") or []:
            snippet, detail = it.get("snippet") or {}, it.get("contentDetails") or {}
            vid = detail.get("videoId") or (snippet.get("resourceId") or {}).get("videoId")
            at = detail.get("videoPublishedAt") or snippet.get("publishedAt")
            if vid and at:
                batch.append(Video(vid, snippet.get("title") or "", _time(at), channel_id))
        out += batch
        token = data.get("nextPageToken")
        if not token or (batch and all(v.published < since for v in batch)):
            break
    return out


def _seconds(iso: str) -> int:
    """ISO 8601 길이(PT24M10S · PT1H26M33S · P1DT2H) → 초."""
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", iso or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def durations(videos: list[Video], api_key: str, session) -> list[Video]:
    """영상 길이를 채운 새 목록(50개씩 한 번에). 응답에 없는 영상은 0 그대로다."""
    found: dict[str, int] = {}
    for i in range(0, len(videos), 50):
        ids = ",".join(v.video_id for v in videos[i:i + 50])
        data = _get(session, "videos", {"part": "contentDetails", "id": ids, "key": api_key}, "영상 길이")
        for it in data.get("items") or []:
            found[it.get("id")] = _seconds((it.get("contentDetails") or {}).get("duration") or "")
    return [replace(v, length_sec=found.get(v.video_id, 0)) for v in videos]


def window(airing: Airing) -> tuple[datetime, datetime]:
    """그 방송의 영상이 올라왔을 시각 범위.

    생방송은 방송일 0시부터 본다 — 방송 전체를 생중계로 올리는 채널은 게시 시각이 프로그램이 시작한 때라,
    의원이 나온 시각인 일정 시작보다 이를 수 있다. 녹화는 캘린더 날짜가 녹화일이라 그 뒤 2주를 본다.
    """
    if airing.program is not None and airing.program.recorded:
        return airing.start, airing.start + timedelta(days=RECORDED_DAYS)
    midnight = airing.start.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight, airing.start + timedelta(days=LIVE_DAYS)


def candidates(airing: Airing, videos: list[Video], member: str, used: set[str]) -> list[Video]:
    """그 방송의 영상일 수 있는 것: 범위 안에 올라왔고, 제목에 의원 이름이 있고, 아직 쓰지 않은 것."""
    lo, hi = window(airing)
    return [v for v in videos if lo <= v.published <= hi and member in v.title and v.video_id not in used]


def rank(videos: list[Video]) -> list[Video]:
    """고를 순서: 10분 미만은 빼고, 출연분만 자른 영상(60분 미만)을 방송 전체보다 먼저, 그 안에서는 긴 것부터.

    맨 앞 둘이 같은 쪽이고 길이도 같으면 어느 것이 본편인지 알 수 없다 — 빈 목록(이번에는 고르지 않는다).
    """
    kept = [v for v in videos if v.length_sec >= MIN_SEC]
    ordered = sorted(kept, key=lambda v: (v.length_sec >= FULL_SEC, -v.length_sec))
    if len(ordered) >= 2:
        a, b = ordered[0], ordered[1]
        if a.length_sec == b.length_sec and (a.length_sec >= FULL_SEC) == (b.length_sec >= FULL_SEC):
            return []
    return ordered
