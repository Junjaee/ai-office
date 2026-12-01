"""방송 출연 기록 — 캘린더에서 끝난 방송 일정만 고른다. 가짜 캘린더, 네트워크 없음."""
import sys
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from broadcast_calendar import KST, airings, fetch_events  # noqa: E402
from broadcast_programs import load_rules  # noqa: E402

RULES = load_rules(HERE.parent / "programs.yaml")
NOW = datetime(2026, 11, 12, 10, 20, tzinfo=KST)


def ev(id, title, start, end):
    return {"id": id, "summary": title, "start": {"dateTime": start}, "end": {"dateTime": end}}


class FakeCalendar:
    """events().list(**kw).execute() 만 흉내 낸다. 부른 인자를 calls 에 모은다."""

    def __init__(self, pages):
        self.pages, self.calls = list(pages), []

    def events(self):
        return self

    def list(self, **kw):
        self.calls.append(kw)
        return self

    def execute(self):
        return self.pages[len(self.calls) - 1]


def test_only_finished_broadcasts():
    items = [ev("a", "KBS1-R 전격시사", "2026-11-12T07:30:00+09:00", "2026-11-12T08:00:00+09:00"),
             ev("b", "재경위 전체회의", "2026-11-12T10:00:00+09:00", "2026-11-12T12:00:00+09:00"),
             ev("c", "16시 도착) KBS1 사사건건", "2026-11-12T16:30:00+09:00", "2026-11-12T17:00:00+09:00")]   # 아직 안 끝남
    got = airings(items, RULES, NOW)
    assert [a.event_id for a in got] == ["a"]
    assert got[0].program.name == "KBS 전격시사" and got[0].start.hour == 7
    assert got[0].title == "KBS1-R 전격시사"


def test_all_day_event_is_skipped():                         # Review Focus 2
    items = [{"id": "d", "summary": "KBS1-R 전격시사", "start": {"date": "2026-11-12"}, "end": {"date": "2026-11-13"}},
             {"id": "e", "start": {"dateTime": "2026-11-12T07:30:00+09:00"}, "end": {"dateTime": "2026-11-12T08:00:00+09:00"}}]  # 제목 없음
    assert airings(items, RULES, NOW) == []


def test_unknown_broadcast_has_no_program():
    got = airings([ev("u", "9:50 도착) OBS 뉴스 오늘 출연", "2026-11-11T09:50:00+09:00", "2026-11-11T10:30:00+09:00")], RULES, NOW)
    assert len(got) == 1 and got[0].program is None


def test_times_are_converted_to_kst():
    got = airings([ev("z", "KBS1-R 전격시사", "2026-11-11T22:30:00Z", "2026-11-11T23:00:00Z")], RULES, NOW)   # UTC 로 적힌 일정
    assert got[0].start == datetime(2026, 11, 12, 7, 30, tzinfo=KST)


def test_fetch_asks_only_needed_fields_and_pages():
    T = ("2026-11-12T07:30:00+09:00", "2026-11-12T08:00:00+09:00")
    svc = FakeCalendar(pages=[{"items": [ev("a", "x", *T)], "nextPageToken": "p2"}, {"items": [ev("b", "y", *T)]}])
    assert [e["id"] for e in fetch_events(svc, "cal", NOW - timedelta(days=14), NOW)] == ["a", "b"]
    assert all(c["fields"] == "nextPageToken,items(id,summary,start,end)" for c in svc.calls)   # 메모를 요청하지 않는다
    assert svc.calls[1]["pageToken"] == "p2" and svc.calls[0]["calendarId"] == "cal"
    assert svc.calls[0]["singleEvents"] is True
