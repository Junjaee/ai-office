"""방송 출연 기록 — 화자 나누기. 클로드는 자리만 알려 주고 글은 원본 조각 그대로다. 가짜 LLM, 네트워크 없음."""
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from broadcast_caption import Caption  # noqa: E402
from broadcast_polish import (  # noqa: E402
    HOST, OTHER, PolishFailed, assemble, check_turns, clip_segments, find_interview, number_lines, raw_text, split_speakers,
)

SEG = ((0, "네. 안녕하세요."), (2100, "이준석 의원 나오셨습니다."), (5000, "안녕하세요."), (7000, "부동산 얘기부터"), (9000, "네, 그건"))


class FakeLLM:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.calls = answer, error, []

    def json(self, *, system, user, schema=None, retries=1):
        self.calls.append({"system": system, "user": user, "schema": schema})
        if self.error:
            raise self.error
        return self.answer


def caption_of(minutes, member_at_min):
    """30초마다 조각 하나. member_at_min 부터 20분 동안만 '이준석' 이 나온다."""
    segs = []
    for i in range(minutes * 2):
        minute = i // 2
        inside = member_at_min <= minute < member_at_min + 20
        segs.append((i * 30_000, f"이준석 의원 말씀 {i}" if inside else f"다른 순서 {i}"))
    return Caption("full", "제목", "채널", "UC" + "a" * 22, minutes * 60, tuple(segs))


def test_assemble_keeps_every_character():
    out = assemble(SEG, [(0, HOST), (2, "이준석"), (3, HOST), (4, "이준석")])
    assert out == ("**진행자**: 네. 안녕하세요. 이준석 의원 나오셨습니다.\n\n**이준석**: 안녕하세요.\n\n"
                   "**진행자**: 부동산 얘기부터\n\n**이준석**: 네, 그건")
    strip = lambda t: re.sub(r"\*\*[^*]+\*\*: |\s", "", t)  # noqa: E731
    assert strip(out) == re.sub(r"\s", "", " ".join(t for _, t in SEG))          # 낱말이 하나도 바뀌지 않는다


@pytest.mark.parametrize("turns,why", [
    ([], "빈 목록"),
    ([{"at": 1, "speaker": HOST}], "0 에서 시작 안 함"),
    ([{"at": 0, "speaker": HOST}, {"at": 0, "speaker": "이준석"}], "같은 자리 둘"),
    ([{"at": 0, "speaker": HOST}, {"at": 3, "speaker": "이준석"}, {"at": 2, "speaker": HOST}], "순서"),
    ([{"at": 0, "speaker": HOST}, {"at": 5, "speaker": "이준석"}], "범위 밖"),
    ([{"at": 0, "speaker": "앵커"}], "모르는 화자"),
    ([{"at": "0", "speaker": HOST}], "숫자가 아님"),
    ([{"speaker": HOST}], "자리 없음"),
    ("turns", "목록이 아님"),
])
def test_check_turns_rejects(turns, why):
    with pytest.raises(PolishFailed):
        check_turns(turns, len(SEG), "이준석")


def test_check_turns_accepts_three_speakers():
    turns = [{"at": 0, "speaker": HOST}, {"at": 2, "speaker": "이준석"}, {"at": 4, "speaker": OTHER}]
    assert check_turns(turns, len(SEG), "이준석") == [(0, HOST), (2, "이준석"), (4, OTHER)]


def test_split_speakers_uses_llm_turns_only():
    llm = FakeLLM({"turns": [{"at": 0, "speaker": HOST}, {"at": 2, "speaker": "이준석"}]})
    out = split_speakers(SEG, "이준석", llm)
    assert out.startswith("**진행자**: 네. 안녕하세요.") and "**이준석**: 안녕하세요. 부동산 얘기부터 네, 그건" in out
    assert "0|네. 안녕하세요." in llm.calls[0]["user"] and "이준석" in llm.calls[0]["system"]


def test_split_speakers_bad_answer_fails():
    with pytest.raises(PolishFailed):
        split_speakers(SEG, "이준석", FakeLLM({"turns": [{"at": 9, "speaker": HOST}]}))
    with pytest.raises(PolishFailed):
        split_speakers(SEG, "이준석", FakeLLM(["목록으로 답함"]))


def test_number_lines_one_segment_per_line():
    assert number_lines(((0, "첫 줄"), (1000, "둘째\n줄"))) == "0|첫 줄\n1|둘째 줄"


def test_clip_segments_by_seconds():
    assert clip_segments(SEG, 2, 7) == ((2100, "이준석 의원 나오셨습니다."), (5000, "안녕하세요."))


def test_find_interview_checks_length_and_name():
    cap = caption_of(minutes=100, member_at_min=42)
    got = find_interview(cap, "이준석", 15, FakeLLM({"start_sec": 2520, "end_sec": 3720}))
    assert got[0][0] >= 2_520_000 and got[-1][0] < 3_720_000
    with pytest.raises(PolishFailed):
        find_interview(cap, "이준석", 15, FakeLLM({"start_sec": 2520, "end_sec": 2640}))   # 2분
    with pytest.raises(PolishFailed):
        find_interview(cap, "이준석", 15, FakeLLM({"start_sec": 0, "end_sec": 1200}))      # 이름 없음
    with pytest.raises(PolishFailed):
        find_interview(cap, "이준석", 15, FakeLLM({"start_sec": 0, "end_sec": 5700}))      # 95분
    with pytest.raises(PolishFailed):
        find_interview(cap, "이준석", 15, FakeLLM({"start_sec": "처음"}))                  # 모양 이상


def test_find_interview_sends_bucketed_transcript_and_hint():
    cap = caption_of(minutes=100, member_at_min=42)
    llm = FakeLLM({"start_sec": 2520, "end_sec": 3720})
    find_interview(cap, "이준석", 15, llm)
    user = llm.calls[0]["user"]
    assert "[42:00] 이준석 의원 말씀 84" in user and "15분" in user
    assert len(user.splitlines()) < 260                                                   # 조각 200개가 그대로(묶여서) 간다


def test_raw_text_has_timestamps():
    assert raw_text(SEG).splitlines()[1] == "[00:02] 이준석 의원 나오셨습니다."
    assert raw_text(((3_725_000, "한 시간 넘어"),)) == "[1:02:05] 한 시간 넘어"
