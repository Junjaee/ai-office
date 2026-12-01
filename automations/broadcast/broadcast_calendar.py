"""방송 출연 기록 — 530호 캘린더에서 끝난 방송 일정을 읽는다.

일정의 메모에는 담당 작가·PD 의 연락처가 적혀 있다. 그래서 조회할 때부터 필요한 칸만 받는다(fields) —
메모·장소·참석자는 요청하지 않는다. 제목(title)도 드라이브와 텔레그램에만 쓰고 로그에 찍지 않는다.
설계: docs/superpowers/specs/2026-12-01-방송-출연-기록-design.md (5.2절 ① · 6절)
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from broadcast_programs import Program, Rules, classify

KST = timezone(timedelta(hours=9))
FIELDS = "nextPageToken,items(id,summary,start,end)"


@dataclass(frozen=True)
class Airing:
    event_id: str
    title: str                         # 드라이브·텔레그램에만 쓴다. 출력 금지
    start: datetime                    # KST
    end: datetime
    program: Program | None            # None = 목록에 없는 방송 일정("unknown")


def fetch_events(service, calendar_id: str, since: datetime, until: datetime) -> list[dict]:
    """since~until 의 일정(반복 일정은 하나씩, 시작 순). 제목과 시각만 받는다."""
    items: list[dict] = []
    token = None
    while True:
        res = service.events().list(
            calendarId=calendar_id, timeMin=since.isoformat(), timeMax=until.isoformat(),
            singleEvents=True, orderBy="startTime", maxResults=250, pageToken=token, fields=FIELDS,
        ).execute()
        items += res.get("items", [])
        token = res.get("nextPageToken")
        if not token:
            return items


def _when(value: dict | None) -> datetime | None:
    """일정의 start/end → KST 시각. 종일 일정(date 만 있음)이면 None."""
    text = (value or {}).get("dateTime")
    if not text:
        return None
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(KST)


def airings(items: list[dict], rules: Rules, now: datetime) -> list[Airing]:
    """이미 끝난 방송 일정만, 시작 순으로. 종일 일정·아직 안 끝난 일정·방송이 아닌 일정은 뺀다."""
    out: list[Airing] = []
    for e in items:
        start, end = _when(e.get("start")), _when(e.get("end"))
        if start is None or end is None or end > now:
            continue
        title = e.get("summary") or ""
        kind = classify(title, rules)
        if kind is None:
            continue
        out.append(Airing(event_id=e.get("id") or "", title=title, start=start, end=end,
                          program=None if kind == "unknown" else kind))
    return sorted(out, key=lambda a: a.start)
