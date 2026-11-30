"""구글 태스크(Google Tasks) 할일 넣기·보기.

사용:
    python automations/common/google_tasks.py add "트램 법안 만들기"
    python automations/common/google_tasks.py list

환경변수: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN
토큰에 https://www.googleapis.com/auth/tasks 권한이 있어야 한다(없으면 google_auth.py 로 다시 발급).
기한(due)은 구글이 날짜만 보고 시각은 버리므로 한국 날짜의 자정을 보낸다.
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SCOPE = "https://www.googleapis.com/auth/tasks"
KST = timezone(timedelta(hours=9))


def today_kst() -> date:
    return datetime.now(KST).date()


def due_rfc3339(day: date) -> str:
    """구글 태스크의 기한 형식. 시각은 무시되므로 자정으로 고정한다."""
    return f"{day.isoformat()}T00:00:00.000Z"


# 이 PC 의 환경변수 GOOGLE_REFRESH_TOKEN 은 할일 권한이 없던 옛 토큰이라서, 있으면 이 파일을 먼저 쓴다.
# GitHub Actions 에는 이 파일이 없으므로 그대로 환경변수(Secrets)를 쓴다.
LOCAL_ENV = Path(__file__).resolve().parents[2] / "ai-home" / "01_가계부" / "google_token.env"


def _load_local_env() -> None:
    if not LOCAL_ENV.exists():
        return
    for line in LOCAL_ENV.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ[key.strip()] = value.strip()


def _service():
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    _load_local_env()
    missing = [k for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN") if not os.environ.get(k)]
    if missing:
        raise SystemExit(f"Google 인증 환경변수가 없습니다: {', '.join(missing)}")
    creds = Credentials(
        token=None,
        refresh_token=os.environ["GOOGLE_REFRESH_TOKEN"],
        client_id=os.environ["GOOGLE_CLIENT_ID"],
        client_secret=os.environ["GOOGLE_CLIENT_SECRET"],
        token_uri="https://oauth2.googleapis.com/token",
        scopes=[SCOPE],
    )
    return build("tasks", "v1", credentials=creds, cache_discovery=False)


def add(title: str, day: date | None = None, service=None) -> dict:
    """기본 목록에 할일 한 줄을 넣는다. day 를 주지 않으면 오늘(한국)."""
    svc = service or _service()
    body = {"title": title, "due": due_rfc3339(day or today_kst())}
    return svc.tasks().insert(tasklist="@default", body=body).execute()


def pending(service=None) -> list[dict]:
    """끝나지 않은 할일 목록."""
    svc = service or _service()
    res = svc.tasks().list(tasklist="@default", showCompleted=False, maxResults=100).execute()
    return res.get("items", [])


def main(argv: list[str]) -> None:
    if len(argv) >= 2 and argv[0] == "add":
        task = add(" ".join(argv[1:]))
        print(f"넣었습니다: {task.get('title')} (기한 {task.get('due', '')[:10]})")
    elif argv[:1] == ["list"]:
        items = pending()
        print(f"남은 할일 {len(items)}건")
        for t in items:
            print(f"  - {t.get('title')} {('(' + t['due'][:10] + ')') if t.get('due') else ''}")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
