"""의원실 메일 자동화 — 공용 메일함에서 전달돼 온 메일을 갈래별로 정리해 개인 텔레그램으로 알린다.

사용:
  python run_officemail.py                       # 실제 실행 (끝나면 상태 파일 커밋·push)
  python run_officemail.py --dry-run             # 읽기·분류만 (전송·라벨·상태 파일 없음)
  옵션: --config 경로 (기본: 이 파일 옆 config.actions.yaml)

설계: docs/superpowers/specs/2026-12-01-의원실-메일-정리-design.md

**공개 저장소 주의**: 화면 출력(워크플로 로그)·상태 파일·일지에는 건수만 남긴다.
제목·보낸 사람·요점은 텔레그램 개인 대화방으로만 간다. 메일은 지우지 않는다.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
# AI 오피스 공통 모듈 (automations/common): 오류 문구, 상태 보고, 텔레그램, 글 생성기
sys.path.insert(0, str(HERE.parent / "common"))
from errors import to_korean  # noqa: E402
try:
    from report_status import report as report_status  # noqa: E402
except ImportError:  # 보고 모듈이 없으면 보고 없이 동작
    report_status = None

from officemail_rules import (  # noqa: E402
    CATEGORIES, CATEGORY_LABELS, DONE_LABEL, SCHEMA, SYSTEM, WAIT_LABEL, WAIT_QUERY,
    OfficeMail, new_query, notice_text, pick, raw_notice, roundup_text, user_prompt,
)

KST = timezone(timedelta(hours=9))
AUTOMATION_ID = "officemail"
AUTOMATION_NAME = "의원실 메일"
DEPT = "qa"


# ───────────────────────── 메일 한 묶음 처리 (순수 — I/O 는 받아 쓴다) ─────────────────────────

def claimed(ids: list[str], *, claim, read):
    """한 통씩: 먼저 대기 라벨을 붙이고(claim) 그다음에 읽는다.

    읽다가 실행이 통째로 죽어도(깨진 첨부·메모리 부족) 그 메일은 이미 대기 라벨이 있어 Worker 검색에서 빠진다 —
    라벨 없는 메일 하나가 5분마다 끝없이 깨우는 일을 막는다. 읽기가 예외로 끝나면 자리표시 메일을 내놓는다.
    """
    for mail_id in ids:
        claim(mail_id)
        try:
            yield read(mail_id)
        except Exception as exc:  # noqa: BLE001 - 한 통을 못 읽어도 나머지는 계속한다. 내용이 섞일 수 있어 종류만 찍는다
            print(f"  · 메일 읽기 실패 ({type(exc).__name__})")
            yield OfficeMail(id=mail_id, subject="(메일을 읽지 못함)", sender="(알 수 없음)", when="", body="", files=(), broken=True)


def process(mails, *, classify, send, mark_done, mark_waiting) -> dict:
    """갈래를 정하고, 알릴 것은 보내고, 라벨로 끝낸다. 본 메일은 반드시 mark_done 이나 mark_waiting 으로 끝난다.

    - 알릴 갈래: 한 통씩 전송 → mark_done. 전송이 안 되면 mark_waiting(다음에 다시).
    - AI 가 못 읽은 메일: 원래 제목 그대로 전송 → mark_done (묻어 두지 않는다).
    - 무시(junk): 전송 없이 mark_done. 기타(etc): 제목을 한 메시지로 묶어 전송.
    """
    counts = {"sent": 0, "ignored": 0, "etc": 0, "unread": 0, "waiting": 0}
    etc: list[OfficeMail] = []
    for m in mails:
        try:
            verdict = None if m.broken else classify(m)
        except Exception as exc:  # noqa: BLE001 - AI 실패는 그 메일만의 일이다. 내용이 섞일 수 있어 종류만 찍는다
            print(f"  · 분류 실패 ({type(exc).__name__})")
            verdict = None
        cat = verdict["category"] if verdict else None
        if cat == "junk":
            mark_done(m, cat)
            counts["ignored"] += 1
            continue
        if cat == "etc":
            etc.append(m)
            continue
        try:
            send(notice_text(m, verdict) if verdict else raw_notice(m))
        except Exception as exc:  # noqa: BLE001 - 알릴 길이 없으면 대기로 두고 다음 메일로
            print(f"  · 전송 실패 ({type(exc).__name__})")
            mark_waiting(m)
            counts["waiting"] += 1
            continue
        mark_done(m, cat)
        counts["sent" if verdict else "unread"] += 1
    if etc:
        try:
            send(roundup_text([m.subject for m in etc]))
            sent = True
        except Exception as exc:  # noqa: BLE001
            print(f"  · 묶음 전송 실패 ({type(exc).__name__})")
            sent = False
        for m in etc:
            mark_done(m, "etc") if sent else mark_waiting(m)
        counts["etc" if sent else "waiting"] += len(etc)
    return counts


def build_result(total: int, counts: dict) -> dict:
    """상태 파일에 남길 것 — 건수만(제목·보낸 사람·갈래별 건수 없음)."""
    if total == 0:
        idle = (True, "새 메일 없음")
        # 빈 실행은 상태 파일을 쓰지 않는다 — 직전 실행의 오류 표시를 "새 메일 없음"이 덮지 않게(상임위 메일과 같은 방식)
        return {"counts": {**counts, "failed": 0}, "lines": ["새 메일 없음"], "tasks": {"sort": idle, "brief": idle, "file": idle},
                "skip_report": True}
    unread, waiting = counts["unread"], counts["waiting"]
    labelled = total - waiting
    return {
        "counts": {**counts, "failed": unread + waiting},
        "lines": [f"새 메일 {total}통 · 알림 {counts['sent']} · 무시 {counts['ignored']} · 기타 {counts['etc']}"],
        "tasks": {
            "sort": (unread == 0, f"{total}통 분류" if unread == 0 else f"{total}통 중 {unread}통 못 읽음"),
            "brief": (waiting == 0, f"알림 {counts['sent']}건" if waiting == 0 else f"보류 {waiting}건 (다음에 다시)"),
            "file": (True, f"라벨 {labelled}건 · 무시 {counts['ignored']}건"),
        },
    }


# ───────────────────────── 실제 작업 ─────────────────────────

def do_work(cfg: dict, args: argparse.Namespace, progress) -> dict:
    from officemail_gmail import read_mail, set_labels   # 먼저 — automations/mail·sort 를 찾는 길을 여기서 연다
    from llm import LLM
    from mail_gmail import ensure_label, gmail_service, search_messages
    from telegram_bot import send_message, telegram_env

    limit = int(cfg.get("max_per_run") or 20)
    service = gmail_service()
    new_ids = list(reversed(search_messages(service, new_query(int(cfg.get("lookback_days") or 7)), limit)))   # 오래된 것부터
    ids = pick(new_ids, search_messages(service, WAIT_QUERY, limit), limit)
    progress(f"볼 메일 {len(ids)}통")
    if not ids:
        return build_result(0, {"sent": 0, "ignored": 0, "etc": 0, "unread": 0, "waiting": 0})

    # 제보·민원인 개인정보가 들어 있다 → Claude 구독 하나만 쓴다(무료 Gemini 로 넘기지 않는다)
    llm = LLM(["claude_cli"])
    local = not os.environ.get("GITHUB_ACTIONS")     # 이 PC 에서만 갈래·제목을 화면에 보인다(워크플로 로그는 공개)
    if local and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")       # 제목의 그림 문자가 화면 출력을 죽이지 않게

    def classify(m: OfficeMail) -> dict:
        verdict = llm.json(system=SYSTEM, user=user_prompt(m), schema=SCHEMA)
        if local:
            print(f"    [{CATEGORIES[verdict['category']]}] {m.subject[:50]}")
        return verdict

    read = lambda i: read_mail(service, i)  # noqa: E731
    if args.dry_run:
        counts = process(claimed(ids, claim=lambda i: None, read=read), classify=classify, send=lambda text: None,
                         mark_done=lambda m, cat: None, mark_waiting=lambda m: None)
        return build_result(len(ids), counts)

    def send(text: str) -> None:
        # 개인 대화방만 — 단체방으로 보내지 않는다. 설정이 없으면 여기서 예외 → 그 메일은 대기(실행을 죽여 끝없이 깨우지 않는다)
        token, chat = telegram_env("TELEGRAM_MY_CHAT_ID", "NOTICE_530_BOT_TOKEN")
        send_message(token, chat, text)

    cache: dict = {}
    label = lambda name: ensure_label(service, name, cache)  # noqa: E731

    def mark_done(m: OfficeMail, cat: str | None) -> None:
        add = [label(DONE_LABEL)] + ([label(CATEGORY_LABELS[cat])] if cat in CATEGORY_LABELS else [])
        set_labels(service, m.id, add, [label(WAIT_LABEL)])

    wait = label(WAIT_LABEL)
    counts = process(claimed(ids, claim=lambda i: set_labels(service, i, [wait]), read=read), classify=classify, send=send,
                     mark_done=mark_done, mark_waiting=lambda m: None)      # 대기 라벨은 읽기 전에 이미 붙였다
    return build_result(len(ids), counts)


# ───────────────────────── 아래는 템플릿 그대로 (요약 이름표만 더했다) ─────────────────────────

def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=AUTOMATION_NAME)
    p.add_argument("--dry-run", action="store_true", help="읽기·분류만 하고 전송·라벨·상태 파일은 건드리지 않는다")
    p.add_argument("--config", default=str(HERE / "config.actions.yaml"), help="설정 파일 경로")
    return p.parse_args(argv)


def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def build_summary(counts: dict, elapsed_sec: float) -> str:
    """카드 부제 한 줄. 0건인 항목은 적지 않는다."""
    names = {"sent": "알림", "ignored": "무시", "etc": "기타", "unread": "정리 못 함", "waiting": "보류"}
    parts = [f"{names[k]} {v}건" for k, v in counts.items() if k in names and v]
    parts.append(f"{elapsed_sec / 60:.1f}분" if elapsed_sec >= 60 else f"{int(elapsed_sec)}초")
    return ", ".join(parts)


def build_tasks(cfg: dict, task_results: dict) -> list[dict]:
    """상태 JSON v2 의 tasks[]. 설정 `tasks:` 에 있는 id 만 만든다(원천은 app/workspaces/assembly.ts)."""
    out: list[dict] = []
    for tid in cfg.get("tasks") or []:
        ok, text = task_results.get(tid, (True, ""))
        out.append({"id": tid, "status": "done" if ok else "error", "summary": text})
    return out


def _report(cfg: dict, **kw) -> None:
    """office_repo 가 설정돼 있고 보고 모듈이 있을 때만 상태 파일을 쓰고 push 한다."""
    repo = (cfg.get("office_repo") or "").strip()
    if repo and report_status:
        report_status(repo, automation_id=AUTOMATION_ID, name=AUTOMATION_NAME, dept=DEPT,
                      next_run=cfg.get("next_run", ""), link=cfg.get("result_link", ""),
                      workspace=cfg.get("office_workspace", "assembly"), **kw)


def run(argv: list[str], work=None) -> int:
    """실행. 실패해도 상태 파일에 한국어 원인을 남긴 뒤 1 을 돌려준다. dry-run 은 보고하지 않는다."""
    args = parse_args(argv)
    cfg = load_config(args.config)
    started_at = datetime.now(KST).isoformat(timespec="seconds")
    started = time.monotonic()
    work = work or do_work
    progress = lambda m: print(f"  · {m}")  # noqa: E731

    try:
        result = work(cfg, args, progress)
    except Exception as exc:  # noqa: BLE001 - 원인을 상태 파일에 남기고 실패로 끝낸다
        traceback.print_exc()
        summary = to_korean(exc)
        detail = f"{type(exc).__name__}: {str(exc)[:300]}"
        print(f"{summary} ({detail})", file=sys.stderr)
        if not args.dry_run:
            _report(cfg, ok=False, summary=summary, log_lines=[summary, detail],
                    started_at=started_at, duration_sec=int(time.monotonic() - started))
        return 1

    counts = dict(result.get("counts") or {})
    lines = list(result.get("lines") or [])
    task_results = dict(result.get("tasks") or {})
    ok = counts.get("failed", 0) == 0 and all(v[0] for v in task_results.values())
    summary = build_summary(counts, time.monotonic() - started)
    print(summary)
    if not args.dry_run and not result.get("skip_report"):
        _report(cfg, ok=ok, summary=summary, counts=counts, log_lines=[summary] + lines[:4],
                tasks=build_tasks(cfg, task_results), started_at=started_at,
                duration_sec=int(time.monotonic() - started))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
