from __future__ import annotations

import argparse
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import Database, utcnow

BOARD_FILENAME = "ai-live-board.json"
PROJECT_BOARD_FILENAME = ".aihub-live.json"
_SKIP_DIRS = {
    ".git",
    ".runtime",
    ".build",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "downloads",
}


def _parse_iso(value: str | None) -> float:
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


class LiveActivityBoard:
    """Shared real-time activity blackboard for internal AI Hub tasks and external AI agents."""

    def __init__(self, database: Database, data_dir: Path, root_dir: Path | None = None):
        self.database = database
        self.data_dir = Path(data_dir).resolve()
        self.root_dir = Path(root_dir or self.data_dir.parent).resolve()
        self.board_file = self.data_dir / BOARD_FILENAME
        self._lock = threading.RLock()
        self._ensure_table()

    def _ensure_table(self) -> None:
        self.database._execute(
            """CREATE TABLE IF NOT EXISTS ai_live_presence (
                agent_id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'agent',
                status TEXT NOT NULL DEFAULT 'running',
                stage TEXT NOT NULL DEFAULT '',
                detail TEXT NOT NULL DEFAULT '',
                progress REAL,
                project_path TEXT,
                task_id TEXT,
                active_files_json TEXT NOT NULL DEFAULT '[]',
                metadata_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL
            )"""
        )

    def update_presence(
        self,
        agent_id: str,
        *,
        label: str | None = None,
        kind: str = "agent",
        status: str = "running",
        stage: str = "",
        detail: str = "",
        progress: float | None = None,
        project_path: str | Path | None = None,
        task_id: str | None = None,
        active_files: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        sync_files: bool = True,
    ) -> dict[str, Any]:
        clean_id = str(agent_id or "").strip()
        if not clean_id:
            raise ValueError("agent_id 不可為空。")
        now = utcnow()
        with self._lock:
            existing = self.get_presence(clean_id) or {}
            resolved_label = str(label or existing.get("label") or clean_id)[:120]
            resolved_kind = str(kind or existing.get("kind") or "agent")[:40]
            resolved_status = str(status or existing.get("status") or "running")[:40]
            resolved_stage = str(stage if stage != "" else existing.get("stage") or "")[:240]
            resolved_detail = str(detail if detail != "" else existing.get("detail") or "")[:2000]
            resolved_progress = progress if progress is not None else existing.get("progress")
            resolved_project = (
                str(Path(project_path).resolve())
                if project_path
                else existing.get("project_path")
            )
            resolved_task = str(task_id or existing.get("task_id") or "") or None
            resolved_files = (
                [str(item) for item in active_files[:30]]
                if active_files is not None
                else list(existing.get("active_files") or [])
            )
            resolved_meta = {
                **(existing.get("metadata") if isinstance(existing.get("metadata"), dict) else {}),
                **(metadata or {}),
            }
            self.database._execute(
                """INSERT INTO ai_live_presence(
                    agent_id, label, kind, status, stage, detail, progress,
                    project_path, task_id, active_files_json, metadata_json, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(agent_id) DO UPDATE SET
                    label=excluded.label,
                    kind=excluded.kind,
                    status=excluded.status,
                    stage=excluded.stage,
                    detail=excluded.detail,
                    progress=excluded.progress,
                    project_path=excluded.project_path,
                    task_id=excluded.task_id,
                    active_files_json=excluded.active_files_json,
                    metadata_json=excluded.metadata_json,
                    updated_at=excluded.updated_at""",
                (
                    clean_id,
                    resolved_label,
                    resolved_kind,
                    resolved_status,
                    resolved_stage,
                    resolved_detail,
                    resolved_progress,
                    resolved_project,
                    resolved_task,
                    json.dumps(resolved_files, ensure_ascii=False),
                    json.dumps(resolved_meta, ensure_ascii=False),
                    now,
                ),
            )
            entry = self.get_presence(clean_id) or {}
            if sync_files:
                self.sync_board_files(resolved_project)
            return entry

    def remove_presence(self, agent_id: str, project_path: str | Path | None = None) -> bool:
        clean_id = str(agent_id or "").strip()
        if not clean_id:
            return False
        with self._lock:
            existing = self.get_presence(clean_id)
            if not existing:
                return False
            self.database._execute("DELETE FROM ai_live_presence WHERE agent_id = ?", (clean_id,))
            self.sync_board_files(project_path or existing.get("project_path"))
            return True

    def get_presence(self, agent_id: str) -> dict[str, Any] | None:
        row = self.database._one("SELECT * FROM ai_live_presence WHERE agent_id = ?", (agent_id,))
        return self.database._decode(row)

    def list_presence(self, limit: int = 60) -> list[dict[str, Any]]:
        rows = self.database._all(
            "SELECT * FROM ai_live_presence ORDER BY updated_at DESC LIMIT ?", (limit,)
        )
        return [self.database._decode(row) or {} for row in rows]

    def record_task_state(
        self,
        task: dict[str, Any],
        *,
        provider_label: str | None = None,
        detail: str | None = None,
        project_path: str | Path | None = None,
        selected_files: list[str] | None = None,
        sync_files: bool = True,
    ) -> None:
        if not task or not task.get("id"):
            return
        task_id = str(task["id"])
        provider_id = str(task.get("provider_id") or "ai")
        title = str(task.get("title") or provider_id)
        label = f"{provider_label or provider_id} · {title}"
        metadata = task.get("metadata") if isinstance(task.get("metadata"), dict) else {}
        files = selected_files if selected_files is not None else metadata.get("selected_files")
        latest_detail = detail
        if latest_detail is None:
            events = self.database.list_task_events(task_id)
            if events:
                latest_detail = str(events[-1].get("message") or "")
            elif task.get("error"):
                latest_detail = str(task.get("error") or "")
            elif task.get("result"):
                latest_detail = str(task.get("result") or "")[:400]
            else:
                latest_detail = str(task.get("prompt") or "")[:300]
        self.update_presence(
            f"task:{task_id}",
            label=label,
            kind=provider_id,
            status=str(task.get("status") or "running"),
            stage=str(task.get("stage") or ""),
            detail=str(latest_detail or "")[:1200],
            progress=float(task.get("progress") or 0.0),
            project_path=project_path,
            task_id=task_id,
            active_files=list(files) if isinstance(files, list) else [],
            metadata={
                "provider_id": provider_id,
                "parent_task_id": task.get("parent_task_id"),
                "conversation_id": task.get("conversation_id"),
            },
            sync_files=sync_files,
        )

    def _ingest_external_file_entries(self, path: Path) -> None:
        if not path.is_file():
            return
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(payload, dict):
            return
        external_items = payload.get("external_agents") or payload.get("agents") or []
        if not isinstance(external_items, list):
            return
        known = {item["agent_id"]: item for item in self.list_presence(limit=100) if item.get("agent_id")}
        for raw in external_items[:30]:
            if not isinstance(raw, dict):
                continue
            agent_id = str(raw.get("agent_id") or "").strip()
            if not agent_id or agent_id.startswith("task:"):
                continue
            incoming_ts = _parse_iso(raw.get("updated_at"))
            existing = known.get(agent_id)
            existing_ts = _parse_iso(existing.get("updated_at")) if existing else 0.0
            if existing and incoming_ts and incoming_ts <= existing_ts:
                continue
            if not existing or incoming_ts > existing_ts:
                self.update_presence(
                    agent_id,
                    label=str(raw.get("label") or agent_id),
                    kind=str(raw.get("kind") or "external_ai"),
                    status=str(raw.get("status") or "running"),
                    stage=str(raw.get("stage") or ""),
                    detail=str(raw.get("detail") or ""),
                    progress=float(raw["progress"]) if isinstance(raw.get("progress"), (int, float)) else None,
                    project_path=raw.get("project_path"),
                    active_files=raw.get("active_files") if isinstance(raw.get("active_files"), list) else [],
                    metadata=raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {},
                    sync_files=False,
                )

    def _ingest_work_continuations(self, project_root: Path) -> None:
        work_dir = project_root / "work"
        if not work_dir.is_dir():
            return
        cutoff = time.time() - 7200
        for cont_file in work_dir.glob("*/continuation.md"):
            try:
                stat = cont_file.stat()
            except OSError:
                continue
            if stat.st_mtime < cutoff:
                continue
            try:
                text = cont_file.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            task_slug = cont_file.parent.name
            stage = "working"
            detail_lines: list[str] = []
            section = ""
            for raw_line in text.splitlines():
                line = raw_line.strip()
                if line.startswith("## "):
                    section = line[3:].strip().lower()
                    continue
                if not line:
                    continue
                clean_bullet = line.lstrip("-* ").strip()
                if clean_bullet.lower().startswith("stage:"):
                    stage = clean_bullet.split(":", 1)[1].strip(" `")[:120]
                elif section == "stage" and stage == "working":
                    stage = clean_bullet[:120]
                elif section in {"what remains", "completed so far", "inputs", "current state", "remaining"} and len(detail_lines) < 3:
                    detail_lines.append(clean_bullet)
                elif any(clean_bullet.lower().startswith(k) for k in ("remaining:", "completed:", "selected candidate:", "spline scene:")) and len(detail_lines) < 3:
                    detail_lines.append(clean_bullet)
            try:
                rel_cont = cont_file.relative_to(project_root).as_posix()
            except ValueError:
                rel_cont = str(cont_file)
            self.update_presence(
                f"work:{task_slug}",
                label=f"External Agent · work/{task_slug}",
                kind="external_work",
                status="running" if (time.time() - stat.st_mtime) <= 3600 else "idle",
                stage=stage,
                detail=" | ".join(detail_lines)[:1000] or f"Updating {rel_cont}",
                project_path=project_root,
                active_files=[rel_cont],
                sync_files=False,
            )

    def scan_recent_workspace_activity(
        self,
        project_path: str | Path | None = None,
        *,
        within_seconds: int = 1800,
        limit: int = 16,
    ) -> list[dict[str, Any]]:
        target_root = Path(project_path).resolve() if project_path else self.root_dir
        if not target_root.is_dir():
            return []
        cutoff = time.time() - max(60, within_seconds)
        recent: list[tuple[float, Path, int]] = []
        visited_dirs = 0
        for current_root, dirs, files in os.walk(target_root):
            visited_dirs += 1
            if visited_dirs > 400:
                break
            dirs[:] = [
                d
                for d in dirs
                if d not in _SKIP_DIRS and not d.startswith(".pytest")
            ]
            current_path = Path(current_root)
            for name in files:
                if name in {BOARD_FILENAME, PROJECT_BOARD_FILENAME} or name.startswith("ai-hub.sqlite3"):
                    continue
                if name.endswith((".pyc", ".tmp", ".part")):
                    continue
                file_path = current_path / name
                try:
                    stat = file_path.stat()
                except OSError:
                    continue
                if stat.st_mtime >= cutoff:
                    recent.append((stat.st_mtime, file_path, stat.st_size))
        recent.sort(key=lambda item: item[0], reverse=True)
        output: list[dict[str, Any]] = []
        for mtime, file_path, size in recent[:limit]:
            try:
                rel = file_path.relative_to(target_root).as_posix()
            except ValueError:
                rel = str(file_path)
            output.append(
                {
                    "path": rel,
                    "size": size,
                    "modified_at": datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat(timespec="seconds"),
                    "seconds_ago": max(0, int(time.time() - mtime)),
                }
            )
        return output

    def snapshot(
        self,
        project_path: str | Path | None = None,
        *,
        include_workspace_scan: bool = True,
    ) -> dict[str, Any]:
        resolved_project = Path(project_path).resolve() if project_path else self.root_dir
        project_board = resolved_project / PROJECT_BOARD_FILENAME if resolved_project.is_dir() else None
        with self._lock:
            self._ingest_external_file_entries(self.board_file)
            if project_board and project_board != self.board_file:
                self._ingest_external_file_entries(project_board)
            if resolved_project.is_dir():
                self._ingest_work_continuations(resolved_project)

            active_tasks = self.database.list_tasks(active_only=True, limit=40)
            for task in active_tasks:
                self.record_task_state(task, project_path=resolved_project, sync_files=False)

            presence = self.list_presence(limit=50)
            active_agents: list[dict[str, Any]] = []
            recent_agents: list[dict[str, Any]] = []
            now_ts = time.time()
            for item in presence:
                status = str(item.get("status") or "").lower()
                age = max(0.0, now_ts - _parse_iso(item.get("updated_at")))
                entry = {
                    **item,
                    "seconds_ago": int(age),
                }
                if status in {"running", "queued", "cancelling", "active", "working"} and age <= 3600:
                    active_agents.append(entry)
                elif age <= 7200:
                    recent_agents.append(entry)

            workspace_files = (
                self.scan_recent_workspace_activity(resolved_project)
                if include_workspace_scan
                else []
            )
            return {
                "updated_at": utcnow(),
                "board_file": str(self.board_file),
                "project_board_file": str(project_board) if project_board else None,
                "active_count": len(active_agents),
                "active_agents": active_agents,
                "recent_agents": recent_agents[:15],
                "workspace_recent_files": workspace_files,
            }

    def sync_board_files(self, project_path: str | Path | None = None) -> dict[str, Any]:
        snap = self.snapshot(project_path, include_workspace_scan=True)
        payload = json.dumps(snap, ensure_ascii=False, indent=2)
        self._safe_write(self.board_file, payload)
        resolved_project = Path(project_path).resolve() if project_path else self.root_dir
        if resolved_project.is_dir():
            project_board = resolved_project / PROJECT_BOARD_FILENAME
            if project_board != self.board_file:
                self._safe_write(project_board, payload)
        return snap

    @staticmethod
    def _safe_write(target: Path, content: str) -> None:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text(content, encoding="utf-8")
            os.replace(tmp, target)
        except OSError:
            try:
                target.write_text(content, encoding="utf-8")
            except OSError:
                pass

    def format_peer_context(
        self,
        *,
        exclude_agent_id: str | None = None,
        exclude_task_id: str | None = None,
        project_path: str | Path | None = None,
    ) -> str:
        snap = self.snapshot(project_path, include_workspace_scan=True)
        peers: list[dict[str, Any]] = []
        for item in [*snap["active_agents"], *snap["recent_agents"][:6]]:
            if exclude_agent_id and item.get("agent_id") == exclude_agent_id:
                continue
            if exclude_task_id and (
                item.get("task_id") == exclude_task_id
                or item.get("agent_id") == f"task:{exclude_task_id}"
            ):
                continue
            peers.append(item)

        lines: list[str] = [
            "=== 多 AI 即時共享狀態板 (AI Hub Live Activity Board) ===",
            f"共用狀態檔：{snap.get('project_board_file') or snap.get('board_file')}",
            "說明：以下為目前工作區內其他 AI 的即時工作狀態與近期異動檔案；請協同配合、避免覆寫其他 AI 正在編輯的檔案。",
        ]
        if peers:
            lines.append("【其他 AI 目前動態】")
            for item in peers[:12]:
                pct = (
                    f" ({float(item['progress']):.0f}%)"
                    if isinstance(item.get("progress"), (int, float))
                    else ""
                )
                stage = f" · 階段：{item.get('stage')}" if item.get("stage") else ""
                detail = f" · 內容：{str(item.get('detail')).splitlines()[0][:180]}" if item.get("detail") else ""
                files = item.get("active_files") or []
                files_str = f" · 處理檔案：{', '.join(Path(f).name for f in files[:5])}" if files else ""
                lines.append(
                    f"- [{item.get('status', 'running').upper()}] {item.get('label')} ({item.get('agent_id')}){pct}{stage}{detail}{files_str} [更新於 {item.get('seconds_ago', 0)}s 前]"
                )
        else:
            lines.append("【其他 AI 目前動態】目前無其他 AI 正在並行執行任務。")

        recent_files = snap.get("workspace_recent_files") or []
        if recent_files:
            lines.append("【工作區近期異動檔案 (最近 30 分鐘)】")
            for f in recent_files[:8]:
                lines.append(f"- {f['path']} ({f['seconds_ago']}s 前修改, {f['size']} bytes)")
        return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI Hub 多 AI 即時共享狀態板 CLI")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    sub = parser.add_subparsers(dest="cmd")

    status_p = sub.add_parser("status", help="查看所有 AI 目前的即時狀態")
    status_p.add_argument("--json", action="store_true", help="輸出 JSON 格式")

    set_p = sub.add_parser("set", help="更新某個 AI 的即時工作狀態")
    set_p.add_argument("--agent", required=True, help="AI 識別 ID，例如 antigravity / codex / gemini")
    set_p.add_argument("--label", default=None, help="顯示名稱")
    set_p.add_argument("--status", default="running", help="狀態：running / completed / idle / failed")
    set_p.add_argument("--stage", default="", help="目前階段簡述")
    set_p.add_argument("--detail", default="", help="目前詳細動作或進度")
    set_p.add_argument("--progress", type=float, default=None, help="進度百分比 0-100")
    set_p.add_argument("--files", nargs="*", default=None, help="正在處理的檔案清單")

    rm_p = sub.add_parser("remove", help="移除某個 AI 的即時狀態")
    rm_p.add_argument("--agent", required=True, help="AI 識別 ID")

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    data_dir = root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(data_dir / "ai-hub.sqlite3")
    board = LiveActivityBoard(db, data_dir, root)

    if args.cmd == "set":
        entry = board.update_presence(
            args.agent,
            label=args.label,
            kind="external_ai",
            status=args.status,
            stage=args.stage,
            detail=args.detail,
            progress=args.progress,
            project_path=root,
            active_files=args.files,
        )
        print(json.dumps(entry, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "remove":
        removed = board.remove_presence(args.agent, project_path=root)
        print(json.dumps({"removed": removed, "agent_id": args.agent}, ensure_ascii=False))
        return 0

    snap = board.sync_board_files(root)
    if getattr(args, "json", False):
        print(json.dumps(snap, ensure_ascii=False, indent=2))
    else:
        print(board.format_peer_context(project_path=root))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
