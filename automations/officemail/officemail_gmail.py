"""의원실 메일 — 지메일에서 메일 한 통을 통째로 읽는다(본문·첨부 글자) + 라벨 붙이기.

검색·첨부 받기·라벨 만들기는 상임위 메일(automations/mail/mail_gmail.py)의 함수를,
한글 파일 글자 읽기는 수신함 정리(automations/sort/sort_drive.py)의 함수를 그대로 받아 쓴다.
메일을 지우는 기능은 없다(사용자 결정 2026-12-01).
"""
from __future__ import annotations

import base64
import io
import sys
from email.utils import parseaddr
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _dir in ("mail", "sort"):
    sys.path.insert(0, str(ROOT / _dir))

from mail_gmail import Attachment, _attachments, _hhmm, download_attachment  # noqa: E402
from sort_drive import CONTROL, _hwp_text, _hwpx_text  # noqa: E402

from officemail_rules import OfficeMail  # noqa: E402


READABLE = (".pdf", ".hwp", ".hwpx", ".txt", ".md", ".csv")


def _decode(part: dict) -> str:
    """파트 본문 → 글자. 국내 메일은 EUC-KR 이 흔하다 — 머리글의 charset 을 먼저 믿고, 틀리면 차례로 시도한다."""
    data = (part.get("body") or {}).get("data") or ""
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    ctype = next((h.get("value", "") for h in part.get("headers") or [] if h.get("name", "").lower() == "content-type"), "")
    declared = ctype.lower().split("charset=", 1)[1].split(";")[0].strip(" \"'") if "charset=" in ctype.lower() else ""
    for charset in (declared, "utf-8", "cp949"):
        if not charset:
            continue
        try:
            return raw.decode(charset)
        except Exception:  # noqa: BLE001 - charset=undefined 같은 엉뚱한 값은 UnicodeError 등 갖가지로 죽는다
            continue
    return raw.decode("utf-8", "replace")


def _collect(part: dict, mime: str, out: list[str]) -> list[str]:
    if part.get("mimeType") == mime and not part.get("filename"):
        out.append(_decode(part))
    for child in part.get("parts") or []:
        _collect(child, mime, out)
    return out


def body_text(payload: dict, max_chars: int) -> str:
    """본문 글자(앞부분). 글자 본문이 있으면 그것을, HTML 뿐이면 태그를 걷어 낸다."""
    text = "\n".join(_collect(payload, "text/plain", []))
    if not text.strip():
        html = "\n".join(_collect(payload, "text/html", []))
        if html.strip():
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(html, "lxml")
            for tag in soup(["style", "script", "head"]):
                tag.decompose()
            text = soup.get_text(" ")
    return " ".join(text.split())[:max_chars]


def _pdf_text(data: bytes, max_chars: int) -> str:
    from pypdf import PdfReader

    out, size = [], 0
    for page in PdfReader(io.BytesIO(data)).pages:      # 민원 자료는 뒤쪽에 핵심이 있기도 해서 글자 한도까지 다 읽는다
        out.append(page.extract_text() or "")
        size += len(out[-1])
        if size > max_chars:
            break
    return " ".join(out)


def file_text(name: str, data: bytes, max_chars: int) -> str:
    """첨부 글자(앞부분). 읽을 수 없는 형식이거나 깨진 파일이면 빈 문자열 — 이름만으로 판단하게 둔다."""
    ext = Path(name).suffix.lower()
    try:
        if ext == ".pdf":
            text = _pdf_text(data, max_chars)
        elif ext in (".txt", ".md", ".csv"):
            text = data.decode("utf-8", "ignore")
        elif ext == ".hwpx" or (ext == ".hwp" and data[:2] == b"PK"):   # 확장자가 .hwp 여도 내용이 hwpx 인 경우가 있다
            text = _hwpx_text(data)
        elif ext == ".hwp":
            text = _hwp_text(data)
        else:
            return ""
    except Exception:  # noqa: BLE001 - 첨부 하나를 못 읽어도 메일 정리는 계속한다
        return ""
    return " ".join(CONTROL.sub(" ", text).split())[:max_chars]


def _sender(raw: str) -> str:
    name, addr = parseaddr(raw or "")
    return name.strip() or addr or "(보낸 사람 없음)"


def read_mail(service, message_id: str, *, body_chars: int = 6000, max_files: int = 3,
              file_chars: int = 4000, max_file_mb: int = 20) -> OfficeMail:
    data = service.users().messages().get(userId="me", id=message_id, format="full").execute()
    payload = data.get("payload") or {}
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    found: list[Attachment] = []
    _attachments(payload, found)
    files, tried = [], 0
    for a in found:
        text = ""
        # 읽을 수 있는 형식만 한도에 센다 — 서명 그림이 앞에 여러 개 있어도 뒤의 문서를 읽게
        if Path(a.name).suffix.lower() in READABLE and tried < max_files and a.size <= max_file_mb * 1024 * 1024:
            tried += 1
            try:
                text = file_text(a.name, download_attachment(service, message_id, a.part_id), file_chars)
            except Exception:  # noqa: BLE001 - 첨부를 못 받아도 본문으로 정리한다
                text = ""
        files.append((a.name, text))
    return OfficeMail(id=message_id, subject=(headers.get("subject") or "").strip(), sender=_sender(headers.get("from", "")),
                      when=_hhmm(headers.get("date", "")), body=body_text(payload, body_chars), files=tuple(files))


def set_labels(service, message_id: str, add: list[str], remove: tuple[str, ...] | list[str] = ()) -> None:
    """라벨 id 를 붙이고 뗀다. 읽음 표시·받은편지함은 건드리지 않는다."""
    service.users().messages().modify(userId="me", id=message_id, body={
        "addLabelIds": list(add), "removeLabelIds": list(remove)}).execute()
