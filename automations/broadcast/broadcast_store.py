"""방송 출연 기록 — 드라이브 저장과 기록 파일.

    01. 의정활동/13. 방송_인터뷰/
      _기록.json                       어느 일정을 어디까지 했나(아래)
      2026/20261112_KBS 전격시사/
        방송 정보.md · 자막 원본.txt · 다듬은 글.md

기록(_기록.json)이 이 자동화의 상태다. 일정 id 마다 { video_id, saved_at, polished, folder_id, notified[] }.
일정 제목은 적지 않는다. 드라이브에만 있고 저장소에는 올라가지 않는다.
기록과 파일이 어긋날 수 있어(파일을 올리고 기록을 쓰기 전에 끝난 경우) 파일 올리기는 같은 이름이면 덮어쓴다.

설계: docs/superpowers/specs/2026-12-01-방송-출연-기록-design.md (5.6절 · 5.7절)
"""
from __future__ import annotations

import json
import re
from datetime import datetime

from broadcast_calendar import Airing
from broadcast_youtube import Video

ROOT_NAME, LEDGER_NAME = "13. 방송_인터뷰", "_기록.json"
INFO, RAW, POLISHED = "방송 정보.md", "자막 원본.txt", "다듬은 글.md"


class LedgerBroken(RuntimeError):
    """기록 파일이 있는데 읽을 수 없다. 빈 기록으로 덮어쓰면 지난 방송을 전부 다시 받고 알림도 다시 보내므로 멈춘다."""


def ensure_folder(drive, parent_id: str, name: str) -> str:
    """있으면 그 id, 없으면 만든다."""
    found = drive.find(parent_id, name)
    return found["id"] if found else drive.create_folder(parent_id, name)


def put(drive, folder_id: str, name: str, text: str, mime: str = "text/plain") -> str:
    """글을 파일로 올린다. 같은 이름이 있으면 덮어쓴다."""
    found = drive.find(folder_id, name)
    return drive.upload(folder_id, name, text.encode("utf-8"), mime, file_id=found["id"] if found else None)


def folder_name(airing: Airing) -> str:
    """ "20261112_KBS 전격시사" — 날짜는 캘린더의 일정 날짜(녹화는 녹화한 날). 폴더 이름에 못 쓰는 글자는 공백으로."""
    name = airing.program.name if airing.program else "방송"
    return f"{airing.start:%Y%m%d}_" + re.sub(r'[\\/:*?"<>|]', " ", name)


def airing_folder(drive, parent_id: str, airing: Airing) -> str:
    """그 방송의 폴더 id. 13. 방송_인터뷰 · 연도 · 방송 폴더를 없으면 만든다."""
    root = ensure_folder(drive, parent_id, ROOT_NAME)
    year = ensure_folder(drive, root, f"{airing.start:%Y}")
    return ensure_folder(drive, year, folder_name(airing))


def _length(sec: int) -> str:
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return (f"{h}시간 " if h else "") + f"{m}분 {s}초"


def info_md(airing: Airing, video: Video | None, saved_at: datetime, polished: bool, note: str = "") -> str:
    """방송 정보.md — 어느 방송이고 영상이 어디 있는지. 자막을 못 받은 날에도 이것만은 남긴다."""
    name = airing.program.name if airing.program else "방송"
    lines = [f"# {name} ({airing.start:%Y-%m-%d})", "",
             f"- 방송: {airing.start:%Y-%m-%d %H:%M} ~ {airing.end:%H:%M}",
             f"- 캘린더 일정: {airing.title}"]
    if video is not None:
        lines += [f"- 영상: https://www.youtube.com/watch?v={video.video_id}",
                  f"- 영상 제목: {video.title}",
                  f"- 영상 길이: {_length(video.length_sec)}",
                  f"- 영상 게시: {video.published:%Y-%m-%d %H:%M}"]
    lines += [f"- 저장한 때: {saved_at:%Y-%m-%d %H:%M}",
              f"- 화자를 나눈 글: {'있음 (' + POLISHED + ')' if polished else '없음'}"]
    if note:
        lines += ["", f"> {note}"]
    lines += ["", "자막은 유튜브가 기계로 받아쓴 것이라 틀린 낱말이 섞여 있을 수 있습니다. 의심스러우면 영상을 확인하세요."]
    return "\n".join(lines) + "\n"


def load_ledger(drive, root_id: str) -> dict:
    """기록을 읽는다. 파일이 없으면 빈 기록, 있는데 못 읽으면 LedgerBroken."""
    found = drive.find(root_id, LEDGER_NAME)
    if not found:
        return {"version": 1, "events": {}}
    try:
        data = json.loads(drive.download(found["id"]).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise LedgerBroken("기록 파일을 읽을 수 없음") from None
    if not isinstance(data, dict) or not isinstance(data.get("events"), dict):
        raise LedgerBroken("기록 파일 모양 이상")
    return data


def save_ledger(drive, root_id: str, ledger: dict) -> None:
    put(drive, root_id, LEDGER_NAME, json.dumps(ledger, ensure_ascii=False, indent=2), "application/json")


def entry(ledger: dict, event_id: str) -> dict:
    """그 일정의 기록. 없으면 빈 것을 만들어 돌려준다."""
    return ledger["events"].setdefault(event_id, {"notified": []})


def used_videos(ledger: dict) -> set[str]:
    """이미 어느 방송의 기록으로 쓴 영상들 — 같은 영상을 두 일정이 집지 않게 한다."""
    return {e["video_id"] for e in ledger["events"].values() if e.get("video_id")}
