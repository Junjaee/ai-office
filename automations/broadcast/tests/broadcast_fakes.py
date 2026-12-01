"""방송 출연 기록 테스트가 함께 쓰는 가짜들 — 드라이브. 네트워크 없음."""
from __future__ import annotations


class FakeDrive:
    """DriveClient 의 find·create_folder·upload·download 를 dict 로 흉내 낸다."""

    def __init__(self):
        self.nodes: dict[str, dict] = {}
        self.created = 0          # 만든 폴더 수
        self.writes = 0           # 폴더 만들기 + 파일 올리기
        self._n = 0

    # ── DriveClient 와 같은 모양 ──
    def find(self, parent_id, name):
        for fid, n in self.nodes.items():
            if n["parent"] == parent_id and n["name"] == name:
                return {"id": fid, "name": name}
        return None

    def create_folder(self, parent_id, name):
        self.created += 1
        self.writes += 1
        return self._add(parent_id, name, folder=True)

    def upload(self, parent_id, name, data, mime, file_id=None):
        self.writes += 1
        if file_id:
            self.nodes[file_id]["data"] = data
            return file_id
        return self._add(parent_id, name, folder=False, data=data)

    def download(self, file_id):
        return self.nodes[file_id]["data"]

    # ── 테스트가 들여다보는 도우미 ──
    def _add(self, parent_id, name, folder, data=b""):
        self._n += 1
        fid = f"id{self._n}"
        self.nodes[fid] = {"parent": parent_id, "name": name, "folder": folder, "data": data}
        return fid

    def path(self, fid):
        parts = []
        while fid in self.nodes:
            parts.append(self.nodes[fid]["name"])
            fid = self.nodes[fid]["parent"]
        return "/".join([fid] + parts[::-1])

    def _by_path(self, path):
        return next((fid for fid in self.nodes if self.path(fid) == path), None)

    def path_exists(self, path):
        return self._by_path(path) is not None

    def read(self, path):
        return self.nodes[self._by_path(path)]["data"].decode("utf-8")

    def files_in(self, folder_id):
        return [fid for fid, n in self.nodes.items() if n["parent"] == folder_id and not n["folder"]]

    def folders_under(self, path):
        parent = self._by_path(path)
        return [fid for fid, n in self.nodes.items() if n["parent"] == parent and n["folder"]]
