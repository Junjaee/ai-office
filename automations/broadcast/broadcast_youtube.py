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
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import requests

from broadcast_calendar import KST, Airing
from broadcast_programs import norm

API = "https://www.googleapis.com/youtube/v3"
MIN_SEC, FULL_SEC = 600, 3600      # 10분 미만은 발췌, 60분 이상은 방송 전체
LIVE_DAYS, RECORDED_DAYS = 3, 21   # 방송 뒤 며칠 안에 올라온 영상까지 보나(녹화는 녹화일부터 — 가보자GO 는 15일 뒤 방영)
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


class _Silent:
    """yt-dlp 가 아무것도 찍지 못하게 한다 — 오류 문구에 주소(채널 id·검색어)가 들어 있다."""
    debug = warning = error = staticmethod(lambda *a, **k: None)


def channel_search(channel_id: str, query: str, limit: int = 600) -> list[str]:
    """채널 안에서 검색한 영상 id 들(관련도순, limit 개까지). 지난 방송 소급에 쓴다.

    올린 영상 목록(uploads)은 최신순이라 2년 전 방송에는 닿지 못하고(뉴스 채널은 하루 150개를 올린다),
    공식 창구의 검색은 한 번에 100단위라 수백 건을 찾으면 하루 한도를 넘는다. 유튜브 누리집의 채널 안 검색은
    한도가 없다. 게시 시각은 주지 않으므로 details() 로 채운다. 2026-12-01 실측: 채널A 뉴스에서
    "이준석 정치시그널" 505개 → 캘린더의 27건 가운데 27건의 영상이 그 안에 있었다.
    """
    from yt_dlp import YoutubeDL            # 소급 때만 쓴다 — 평소 실행은 이 모듈 없이도 돈다

    url = f"https://www.youtube.com/channel/{channel_id}/search?query={quote(query)}"
    opts = {"extract_flat": True, "quiet": True, "no_warnings": True, "playlistend": limit, "logger": _Silent()}
    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False) or {}
    except Exception as exc:  # noqa: BLE001 - 문구에 주소가 들어 있다. 종류만 남긴다
        raise YoutubeError(f"채널 검색 실패 ({type(exc).__name__})") from None
    return [e["id"] for e in info.get("entries") or [] if e and e.get("id")]


def search_window(channel_id: str, query: str, after: datetime, before: datetime, api_key: str, session) -> list[str]:
    """공식 창구의 검색 — 그 채널에 그 기간에 올라온, 검색어에 맞는 영상 id 들(50개까지).

    한 번에 100단위(하루 한도 1만)라 아껴 쓴다: 채널 안 검색이 놓친 방송에만. 채널 안 검색은 관련도순 500개까지만
    줘서, 영상이 많은 채널에서는 빠지는 날이 있다(2026-12-01 실측: 뉴스쇼 2024-09-05 는 여기서만 나왔다).
    """
    stamp = lambda d: d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    data = _get(session, "search", {"part": "id", "channelId": channel_id, "q": query, "type": "video", "order": "date",
                                    "publishedAfter": stamp(after), "publishedBefore": stamp(before), "maxResults": 50,
                                    "key": api_key}, "영상 검색")
    return [it["id"]["videoId"] for it in data.get("items") or [] if (it.get("id") or {}).get("videoId")]


def details(ids: list[str], api_key: str, session) -> list[Video]:
    """영상 id 들 → 제목·게시 시각·길이(50개에 1단위). 지워졌거나 비공개가 된 영상은 빠진다."""
    out: list[Video] = []
    for i in range(0, len(ids), 50):
        data = _get(session, "videos", {"part": "snippet,contentDetails", "id": ",".join(ids[i:i + 50]), "key": api_key},
                    "영상 정보")
        for it in data.get("items") or []:
            snippet = it.get("snippet") or {}
            if it.get("id") and snippet.get("publishedAt"):
                out.append(Video(it["id"], snippet.get("title") or "", _time(snippet["publishedAt"]),
                                 snippet.get("channelId") or "",
                                 _seconds((it.get("contentDetails") or {}).get("duration") or "")))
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
    의원이 나온 시각인 일정 시작보다 이를 수 있다. 녹화는 캘린더 날짜가 녹화일이라 그 뒤 3주를 본다.
    """
    if airing.program is not None and airing.program.recorded:
        return airing.start, airing.start + timedelta(days=RECORDED_DAYS)
    midnight = airing.start.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight, airing.start + timedelta(days=LIVE_DAYS)


def candidates(airing: Airing, videos: list[Video], member: str, used: set[str],
               before: datetime | None = None) -> list[Video]:
    """그 방송의 영상일 수 있는 것: 범위 안에 올라왔고, 제목에 의원 이름이 있고, 아직 쓰지 않은 것.

    before = 같은 프로그램의 다음 방송 날 0시. 그 뒤에 올라온 것은 다음 방송의 영상이다 — 사흘 안에 두 번
    나가면 뒤 방송의 영상이 앞 방송의 기록이 됐다(검토 2026-12-01).
    제목에 프로그램 이름이 든 것이 하나라도 있으면 그것만 남긴다 — 뉴스 채널은 같은 날 다른 코너가 의원을
    다룬 영상도 올리고, 그 자막에도 의원 이름이 나온다. 하나도 없으면 가리지 않는다(제목에 프로그램 이름을 안 적는 채널).
    """
    lo, hi = window(airing)
    picked = [v for v in videos if lo <= v.published <= hi and (before is None or v.published < before)
              and member in v.title and v.video_id not in used]
    names = [norm(a) for a in (airing.program.aliases if airing.program else ())]
    named = [v for v in picked if any(a and a in norm(v.title) for a in names)]
    return named or picked


def rank(videos: list[Video], start: datetime | None = None) -> list[Video]:
    """고를 순서: 10분 미만은 빼고, 출연분만 자른 영상(60분 미만)을 방송 전체보다 먼저.

    같은 쪽에서는 방송한 날(start 의 날짜)에 올라온 것을 먼저 — 다음 날 같은 프로그램이 의원을 다룬 더 긴 영상을
    올리면 그것이 뽑혔다(2026-01-13 전격시사 실측). 그다음 긴 것부터, 길이가 초까지 같으면 먼저 올라온 것부터
    (같은 녹화를 두 번 올린 것이다 — 전에는 "어느 것인지 모른다"며 고르지 않아 그 방송을 영영 못 받았다).
    start 를 안 주면(녹화 방송 — 방송일을 모른다) 날짜는 보지 않는다.
    """
    day = start.date() if start else None
    kept = [v for v in videos if v.length_sec >= MIN_SEC]
    return sorted(kept, key=lambda v: (v.length_sec >= FULL_SEC, day is not None and v.published.date() != day,
                                       -v.length_sec, v.published))
