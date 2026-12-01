"""방송 출연 기록 — 드라이브 폴더·파일과 기록 파일(_기록.json). 가짜 드라이브, 네트워크 없음."""
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from broadcast_calendar import KST, Airing  # noqa: E402
from broadcast_fakes import FakeDrive  # noqa: E402
from broadcast_programs import Program  # noqa: E402
from broadcast_store import (  # noqa: E402
    INFO, LEDGER_NAME, RAW, ROOT_NAME, LedgerBroken, airing_folder, ensure_folder, entry, folder_name, info_md,
    load_ledger, put, save_ledger, used_videos,
)
from broadcast_youtube import Video  # noqa: E402

KBS = "UCMLJc_D3jgFcS_48G7i4V0A"
AIR = Airing("a", "KBS1-R 전격시사", datetime(2026, 11, 12, 7, 30, tzinfo=KST), datetime(2026, 11, 12, 8, 0, tzinfo=KST),
             Program("KBS 전격시사", ("전격시사",), (KBS,)))
VID = Video("9-6kcT2y2xs", "[전격시사] 이준석 개혁신당 의원", datetime(2026, 11, 12, 7, 58, tzinfo=KST), KBS, 1450)
SAVED = datetime(2026, 11, 12, 10, 21, tzinfo=KST)


def test_folder_path_and_name():
    d = FakeDrive()
    fid = airing_folder(d, "PARENT", AIR)
    assert d.path(fid) == "PARENT/13. 방송_인터뷰/2026/20261112_KBS 전격시사"
    assert airing_folder(d, "PARENT", AIR) == fid and d.created == 3          # 두 번째에는 만들지 않는다


def test_folder_name_strips_bad_characters():
    a = replace(AIR, program=Program('중앙일보 "불편한 여의도": 라이브/1부', ("x",), ("UC" + "a" * 22,)))
    assert folder_name(a) == "20261112_중앙일보  불편한 여의도   라이브 1부"


def test_ensure_folder_reuses_existing():
    d = FakeDrive()
    assert ensure_folder(d, "P", "x") == ensure_folder(d, "P", "x") and d.created == 1


def test_put_overwrites_same_name():
    d = FakeDrive()
    f = d.create_folder("P", "x")
    a = put(d, f, RAW, "하나")
    b = put(d, f, RAW, "둘")
    assert a == b and d.download(a).decode("utf-8") == "둘" and len(d.files_in(f)) == 1


def test_ledger_roundtrip_and_used_videos():
    d = FakeDrive()
    root = d.create_folder("P", ROOT_NAME)
    led = load_ledger(d, root)
    assert led == {"version": 1, "events": {}}
    entry(led, "a").update(video_id="main", saved_at="2026-11-12T10:21:00+09:00", polished=True)
    entry(led, "u")["notified"].append("unknown")                              # 영상 없이 알림만 보낸 일정
    save_ledger(d, root, led)
    again = load_ledger(d, root)
    assert used_videos(again) == {"main"} and again["events"]["u"] == {"notified": ["unknown"]}
    assert entry(again, "zz") == {"notified": []}
    assert d.path_exists(f"P/{ROOT_NAME}/{LEDGER_NAME}")


def test_broken_ledger_raises():                             # Review Focus 3
    d = FakeDrive()
    root = d.create_folder("P", ROOT_NAME)
    put(d, root, LEDGER_NAME, "{ 깨짐")
    with pytest.raises(LedgerBroken):
        load_ledger(d, root)
    put(d, root, LEDGER_NAME, '{"version": 1, "events": []}')
    with pytest.raises(LedgerBroken):
        load_ledger(d, root)


def test_info_md_with_video():
    md = info_md(AIR, VID, SAVED, True, note="녹화 방송 — 영상이 맞는지 확인해 주세요")
    for expected in ("KBS 전격시사", "2026-11-12", "KBS1-R 전격시사", "https://www.youtube.com/watch?v=9-6kcT2y2xs",
                     "[전격시사] 이준석 개혁신당 의원", "24분 10초", "2026-11-12 10:21", "영상이 맞는지 확인해 주세요"):
        assert expected in md, expected


def test_info_md_without_video():
    md = info_md(AIR, None, SAVED, False, note="영상을 찾지 못했습니다")
    assert "youtube.com" not in md and "영상을 찾지 못했습니다" in md and "KBS 전격시사" in md


def test_info_file_name():
    assert INFO == "방송 정보.md"
