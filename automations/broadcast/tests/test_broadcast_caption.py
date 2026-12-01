"""방송 출연 기록 — Worker 의 /api/caption 을 불러 자막을 받는다. 가짜 세션, 네트워크 없음."""
import sys
from pathlib import Path

import pytest
import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from broadcast_caption import Caption, CaptionBlocked, CaptionError, NoCaptions, fetch_caption  # noqa: E402

OK = {"videoId": "9-6kcT2y2xs", "title": "제목", "author": "KBS 1라디오", "channelId": "UCMLJc_D3jgFcS_48G7i4V0A",
      "lengthSeconds": 1450, "isLive": False, "language": "ko", "segments": [[0, "네. 안녕하세요."], [2100, "오늘은"]]}


class Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


def resp(status, body):
    return Resp(status, body)


class FakeSession:
    def __init__(self, replies, error=None):
        self.replies, self.error, self.calls = list(replies), error, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": dict(params or {}), "headers": dict(headers or {})})
        if self.error:
            raise self.error
        return self.replies[min(len(self.calls), len(self.replies)) - 1]


def test_retries_blocked_then_succeeds():
    s = FakeSession([resp(503, {"error": "blocked"}), resp(503, {"error": "blocked"}), resp(200, OK)])
    naps = []
    c = fetch_caption("https://x", "t", "9-6kcT2y2xs", s, sleep=naps.append)
    assert isinstance(c, Caption)
    assert c.segments == ((0, "네. 안녕하세요."), (2100, "오늘은")) and c.text == "네. 안녕하세요. 오늘은"
    assert c.length_sec == 1450 and c.channel_id == "UCMLJc_D3jgFcS_48G7i4V0A" and c.video_id == "9-6kcT2y2xs"
    assert len(s.calls) == 3 and naps == [4.0, 4.0]
    assert s.calls[0]["headers"]["X-Caption-Token"] == "t"
    assert s.calls[0]["url"] == "https://x/api/caption" and s.calls[0]["params"] == {"v": "9-6kcT2y2xs"}


def test_gives_up_after_five():
    s = FakeSession([resp(503, {"error": "blocked"})] * 9)
    with pytest.raises(CaptionBlocked):
        fetch_caption("https://x", "t", "9-6kcT2y2xs", s, sleep=lambda _: None)
    assert len(s.calls) == 5


def test_no_captions_and_empty_segments():                    # Worker 가 200 인데 빈 조각
    with pytest.raises(NoCaptions):
        fetch_caption("https://x", "t", "v" * 11, FakeSession([resp(404, {"error": "no_captions"})]))
    with pytest.raises(NoCaptions):
        fetch_caption("https://x", "t", "v" * 11, FakeSession([resp(200, {**OK, "segments": []})]))


def test_other_errors_carry_only_status():
    with pytest.raises(CaptionError) as e:
        fetch_caption("https://x", "tok", "v" * 11, FakeSession([resp(401, {"error": "unauthorized"})]))
    assert str(e.value) == "HTTP 401"


def test_unreadable_body_is_an_error_not_a_crash():
    with pytest.raises(CaptionError):
        fetch_caption("https://x", "t", "v" * 11, FakeSession([resp(200, None)]))


def test_connection_error_hides_token_and_video():
    boom = requests.ConnectionError("https://x/api/caption?v=9-6kcT2y2xs token=tok")
    with pytest.raises(CaptionError) as e:
        fetch_caption("https://x", "tok", "9-6kcT2y2xs", FakeSession([], error=boom))
    assert "tok" not in str(e.value) and "9-6kcT2y2xs" not in str(e.value)
    assert e.value.__cause__ is None and e.value.__suppress_context__
