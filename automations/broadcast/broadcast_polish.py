"""방송 출연 기록 — 자막에서 말한 사람을 나누고, 방송 전체 영상에서는 의원이 나온 대목을 고른다.

**클로드는 글을 다시 쓰지 않는다.** 자막은 짧은 조각들로 오므로 조각마다 번호를 붙여 주고,
"몇 번 조각부터 누가 말했나"의 목록만 받는다. 다듬은 글은 원본 조각을 그대로 이어 붙이고 화자 표시만
끼워 만든다 — 그래서 낱말이 바뀌거나 빠지거나 더해질 수가 없다(기록 보관이 목적이라 이것이 가장 중요하다).
명백한 받아쓰기 오류도 고치지 않는다.

설계: docs/superpowers/specs/2026-12-01-방송-출연-기록-design.md (5.4절 · 5.5절)
"""
from __future__ import annotations

from broadcast_caption import Caption, Segments

HOST, OTHER = "진행자", "다른 출연자"
MIN_CLIP_SEC, MAX_CLIP_SEC = 5 * 60, 90 * 60      # 고른 대목이 이 밖이면 잘못 고른 것으로 본다
BUCKET_SEC = 30                                   # 대목을 찾을 때 자막을 이만큼씩 묶어 보낸다(입력을 줄이려고)

TURNS_SCHEMA = {
    "type": "object", "required": ["turns"],
    "properties": {"turns": {"type": "array", "items": {
        "type": "object", "required": ["at", "speaker"],
        "properties": {"at": {"type": "integer"}, "speaker": {"type": "string"}}}}},
}
SPAN_SCHEMA = {
    "type": "object", "required": ["start_sec", "end_sec"],
    "properties": {"start_sec": {"type": "integer"}, "end_sec": {"type": "integer"}},
}


class PolishFailed(RuntimeError):
    """화자 나누기·대목 고르기 실패. 메시지는 이유의 종류만 담는다(자막·이름을 싣지 않는다)."""


def _stamp(ms: int) -> str:
    sec = ms // 1000
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def raw_text(segments: Segments) -> str:
    """자막 원본 파일의 내용 — 조각마다 "[mm:ss] 글" 한 줄."""
    return "\n".join(f"[{_stamp(ms)}] {text}" for ms, text in segments)


def number_lines(segments: Segments) -> str:
    """클로드에게 주는 입력 — "번호|글" 한 줄씩."""
    return "\n".join(f"{i}|{' '.join(text.split())}" for i, (_, text) in enumerate(segments))


def check_turns(turns, n_segments: int, member: str) -> list[tuple[int, str]]:
    """클로드가 준 자리 목록을 검사한다: 0번에서 시작, 번호가 커지는 순서, 범위 안, 화자는 셋 중 하나."""
    if not isinstance(turns, list) or not turns:
        raise PolishFailed("자리 목록 없음")
    allowed = {HOST, member, OTHER}
    out: list[tuple[int, str]] = []
    for t in turns:
        at, speaker = (t.get("at"), t.get("speaker")) if isinstance(t, dict) else (None, None)
        if not isinstance(at, int) or isinstance(at, bool):
            raise PolishFailed("자리가 숫자가 아님")
        if speaker not in allowed:
            raise PolishFailed("모르는 화자")
        if at < 0 or at >= n_segments:
            raise PolishFailed("자리가 범위 밖")
        if out and at <= out[-1][0]:
            raise PolishFailed("순서 어긋남")
        out.append((at, speaker))
    if out[0][0] != 0:
        raise PolishFailed("처음부터 시작하지 않음")
    return out


def assemble(segments: Segments, turns: list[tuple[int, str]]) -> str:
    """화자 표시를 끼운 글. 조각의 글자는 바꾸지 않는다 — 차례마다 그 조각들을 공백으로 이을 뿐이다."""
    parts: list[str] = []
    for i, (at, speaker) in enumerate(turns):
        end = turns[i + 1][0] if i + 1 < len(turns) else len(segments)
        parts.append(f"**{speaker}**: " + " ".join(text for _, text in segments[at:end]))
    return "\n\n".join(parts)


def split_speakers(segments: Segments, member: str, llm) -> str:
    """말한 사람을 나눈 글. 클로드의 답이 검사를 통과하지 못하면 PolishFailed."""
    system = (
        f"방송 인터뷰의 자동 자막을 줄마다 '번호|글'로 드립니다. 진행자와 {member} 의원이 번갈아 말합니다.\n"
        "말하는 사람이 바뀌는 자리를 찾아 주세요. 글은 고치지도 옮겨 적지도 않습니다 — 자리만 알려 주세요.\n"
        f"화자 이름은 \"{HOST}\", \"{member}\", \"{OTHER}\" 셋 중 하나만 씁니다(다른 사람이 나오면 \"{OTHER}\").\n"
        "답은 JSON 객체 하나: {\"turns\": [{\"at\": 0, \"speaker\": \"" + HOST + "\"}, {\"at\": 12, \"speaker\": \"" + member + "\"}]}\n"
        "at 은 그 사람이 말하기 시작하는 줄의 번호입니다. 첫 항목의 at 은 반드시 0, 번호는 커지는 순서입니다."
    )
    answer = llm.json(system=system, user=number_lines(segments), schema=TURNS_SCHEMA)
    if not isinstance(answer, dict):
        raise PolishFailed("답 모양 이상")
    return assemble(segments, check_turns(answer.get("turns"), len(segments), member))


def clip_segments(segments: Segments, start_sec: int, end_sec: int) -> Segments:
    """start_sec 이상 end_sec 미만에 시작하는 조각들."""
    return tuple((ms, text) for ms, text in segments if start_sec * 1000 <= ms < end_sec * 1000)


def _bucketed(segments: Segments) -> str:
    """자막을 30초씩 묶어 "[mm:ss] 글" 로. 방송 전체(2시간)는 조각이 수천 개라 그대로 보내면 너무 길다."""
    lines: list[tuple[int, list[str]]] = []
    for ms, text in segments:
        bucket = ms // 1000 // BUCKET_SEC * BUCKET_SEC
        if not lines or lines[-1][0] != bucket:
            lines.append((bucket, []))
        lines[-1][1].append(" ".join(text.split()))
    return "\n".join(f"[{_stamp(sec * 1000)}] {' '.join(parts)}" for sec, parts in lines)


def find_interview(caption: Caption, member: str, minute_hint: int, llm) -> Segments:
    """방송 전체 자막에서 의원 인터뷰 대목의 조각들. 고른 대목이 이상하면 PolishFailed."""
    hint = f"참고: {member} 의원은 방송이 시작하고 대략 {minute_hint}분쯤 뒤에 나왔습니다.\n\n" if minute_hint >= 0 else ""
    system = (
        f"라디오·TV 시사 프로그램 한 회 전체의 자동 자막입니다. 줄 앞의 [시:분:초]는 방송 시작부터의 시각입니다.\n"
        f"{member} 의원이 출연해 진행자와 이야기하는 대목이 시작하는 시각과 끝나는 시각을 찾아 주세요.\n"
        "진행자가 그 의원을 소개하는 곳부터 인사하고 보내는 곳까지입니다. 다른 출연자의 순서는 넣지 않습니다.\n"
        "답은 JSON 객체 하나: {\"start_sec\": 2520, \"end_sec\": 3720} (방송 시작부터의 초)"
    )
    answer = llm.json(system=system, user=hint + _bucketed(caption.segments), schema=SPAN_SCHEMA)
    start, end = (answer.get("start_sec"), answer.get("end_sec")) if isinstance(answer, dict) else (None, None)
    if not all(isinstance(x, int) and not isinstance(x, bool) for x in (start, end)):
        raise PolishFailed("대목 시각 모양 이상")
    if not MIN_CLIP_SEC <= end - start <= MAX_CLIP_SEC:
        raise PolishFailed("대목 길이 이상")
    clip = clip_segments(caption.segments, start, end)
    if not clip or member not in " ".join(text for _, text in clip):
        raise PolishFailed("대목에 의원 이름 없음")       # 없는 인터뷰를 지어낸 경우
    return clip
