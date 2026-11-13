from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .db import Database, utcnow
from .live_board import LiveActivityBoard
from .providers import ProviderContext, ProviderRegistry, ProviderResult
from .workspace_guard import ScopedWorkspaceGuard


def future_iso(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec="seconds")


class TaskManager:
    def __init__(self, database: Database, providers: ProviderRegistry, live_board: LiveActivityBoard | None = None):
        self.live_board = live_board
        self.database = database
        self.providers = providers
        self._cancel_events: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.RLock()
        self._recovery_done = False
        self.cli_profile_resolver = lambda: {}

    def current_cli_profile_homes(self) -> dict[str, str]:
        try:
            values = self.cli_profile_resolver()
        except Exception:
            return {}
        return dict(values) if isinstance(values, dict) else {}

    def launch(self, provider_id: str, title: str, prompt: str, project: dict[str, Any],
               conversation_id: str | None, permission_mode: str, predicted_seconds: int,
               selected_files: list[str] | None = None, web_access: bool = True,
               parent_task_id: str | None = None, metadata: dict[str, Any] | None = None,
               publish_message: bool = True) -> dict[str, Any]:
        selected_files = selected_files or []
        meta = dict(metadata or {})
        meta.setdefault("cli_profile_homes", self.current_cli_profile_homes())
        attempt = int(meta.get("attempt") or 1)
        meta.setdefault("recoverable", provider_id not in {"comfyui-image"})
        meta["attempt"] = attempt
        meta["resume_payload"] = {
            "provider_id": provider_id, "title": title, "prompt": prompt,
            "project_id": project.get("id"), "conversation_id": conversation_id,
            "permission_mode": permission_mode, "predicted_seconds": predicted_seconds,
            "selected_files": selected_files, "web_access": web_access,
            "publish_message": publish_message,
        }
        task = self.database.create_task(provider_id, title, prompt, conversation_id, project.get("id"),
                                         predicted_seconds, future_iso(predicted_seconds),
                                         parent_task_id=parent_task_id, metadata=meta)
        self._sync_live_board(task["id"], project.get("path"), selected_files, "等待執行")
        self._spawn(task["id"], provider_id, prompt, project, conversation_id, permission_mode,
                    predicted_seconds, selected_files, web_access, publish_message, meta)
        return task

    def _spawn(self, task_id: str, provider_id: str, prompt: str, project: dict[str, Any],
               conversation_id: str | None, permission_mode: str, predicted_seconds: int,
               selected_files: list[str], web_access: bool, publish_message: bool,
               metadata: dict[str, Any] | None = None) -> None:
        cancel = threading.Event()
        thread = threading.Thread(target=self._worker,
            args=(task_id, provider_id, prompt, project, conversation_id, permission_mode,
                  predicted_seconds, selected_files, web_access, publish_message, metadata or {}),
            name=f"ai-task-{task_id}", daemon=True)
        with self._lock:
            self._cancel_events[task_id] = cancel
            self._threads[task_id] = thread
        thread.start()

    def recover_incomplete(self, exclude: set[str] | None = None, max_attempts: int = 2) -> list[dict[str, Any]]:
        if self._recovery_done:
            return []
        self._recovery_done = True
        exclude = exclude or set()
        recovered: list[dict[str, Any]] = []
        for old in self.database.list_tasks(active_only=True, limit=500):
            if old.get("provider_id") in exclude:
                continue
            status = str(old.get("status") or "")
            if status == "cancelling":
                self.database.update_task(
                    old["id"],
                    status="cancelled",
                    stage="已停止",
                    error="使用者在程序關閉前已要求停止；不會在重啟時自動重試。",
                    completed_at=utcnow(),
                )
                continue
            if old.get("parent_task_id"):
                self.database.update_task(
                    old["id"],
                    status="interrupted",
                    stage="父任務將負責復原",
                    error="這是父工作流程的子任務；由父任務 checkpoint 統一復原。",
                    completed_at=utcnow(),
                )
                continue
            metadata = old.get("metadata") or {}
            resume = metadata.get("resume_payload") if isinstance(metadata, dict) else None
            self.database.update_task(
                old["id"],
                status="interrupted",
                stage="程序重啟，已中斷",
                error="AI Hub 上次程序非正常結束；已進入復原流程。",
                completed_at=utcnow(),
            )
            if not isinstance(resume, dict) or not metadata.get("recoverable", True):
                continue
            attempt = int(metadata.get("attempt") or 1) + 1
            if attempt > max_attempts:
                continue
            project = self.database.get_project(str(resume.get("project_id") or ""))
            if not project or not Path(project["path"]).is_dir():
                continue
            new_meta = {"retry_of": old["id"], "attempt": attempt, "recovered_after_crash": True,
                        "cli_profile_homes": metadata.get("cli_profile_homes", {})}
            recovered.append(self.launch(
                str(resume["provider_id"]), str(resume["title"]), str(resume["prompt"]), project,
                resume.get("conversation_id"), str(resume.get("permission_mode") or "workspace"),
                int(resume.get("predicted_seconds") or 120), list(resume.get("selected_files") or []),
                bool(resume.get("web_access", True)), metadata=new_meta,
                publish_message=bool(resume.get("publish_message", True))))
        return recovered

    def _conversation_history(self, conversation_id: str | None) -> list[dict[str, Any]]:
        if not conversation_id:
            return []
        messages = self.database.list_messages(conversation_id)
        return messages[:-1] if messages and messages[-1].get("role") == "user" else messages

    def _sync_live_board(self, task_id: str, project_path: str | Path | None = None,
                         selected_files: list[str] | None = None, detail: str | None = None) -> None:
        if not self.live_board:
            return
        try:
            task = self.database.get_task(task_id)
            if task:
                label = None
                try:
                    label = self.providers.get(str(task.get("provider_id") or "")).label
                except Exception:
                    pass
                self.live_board.record_task_state(
                    task,
                    provider_label=label,
                    detail=detail,
                    project_path=project_path,
                    selected_files=selected_files,
                )
        except Exception:
            pass

    def _peer_metadata(self, task_id: str, project_path: str | Path | None, base: dict[str, Any]) -> dict[str, Any]:
        meta = dict(base)
        if self.live_board:
            try:
                resolved = Path(project_path).resolve() if project_path else self.live_board.root_dir
                meta["peer_activity"] = self.live_board.format_peer_context(
                    exclude_task_id=task_id, project_path=resolved
                )
                meta["live_board_file"] = str(self.live_board.board_file)
                meta["project_live_board_file"] = str(resolved / ".aihub-live.json")
            except Exception:
                pass
        return meta

    def _worker(self, task_id: str, provider_id: str, prompt: str, project: dict[str, Any],
                conversation_id: str | None, permission_mode: str, predicted_seconds: int,
                selected_files: list[str], web_access: bool, publish_message: bool,
                metadata: dict[str, Any]) -> None:
        started = time.monotonic()
        self.database.update_task(task_id, status="running", stage="準備上下文", progress=0, started_at=utcnow())
        self.database.add_task_event(task_id, "工作已開始", progress=None)
        cancel = self._cancel_events[task_id]
        guard: ScopedWorkspaceGuard | None = None

        def emit(stage: str, message: str, progress: float | None, level: str) -> None:
            values: dict[str, Any] = {"stage": stage}
            if progress is not None:
                values["progress"] = max(0, min(99, progress))
            self.database.update_task(task_id, **values)
            if level != "debug" or message:
                self.database.add_task_event(task_id, message, level=level, progress=progress)
                self._sync_live_board(task_id, project.get("path"), selected_files, message)

        try:
            provider = self.providers.get(provider_id)
            if selected_files and permission_mode != "observe" and getattr(provider, "kind", "") in {"cli", "system"}:
                guard = ScopedWorkspaceGuard(Path(project["path"]), selected_files)
            context = ProviderContext(prompt=prompt, project_path=Path(project["path"]),
                permission_mode=permission_mode, selected_files=selected_files,
                history=self._conversation_history(conversation_id), web_access=web_access,
                metadata=self._peer_metadata(task_id, project.get("path"), {"cli_profile_homes": metadata.get("cli_profile_homes", {})}))
            result = provider.run(context, emit, cancel)
            if guard:
                guard.enforce()
            duration = time.monotonic() - started
            current = self.database.get_task(task_id) or {}
            result_metadata = {**(current.get("metadata") or {}), **result.metadata,
                               "execution_completed": True}
            self.database.update_task(task_id, status="completed", stage="已完成", progress=100,
                session_id=result.session_id, result=result.text, metadata_json=result_metadata,
                completed_at=utcnow())
            self.database.add_task_event(task_id, "工作完成", progress=100)
            if conversation_id and publish_message:
                self.database.add_message(conversation_id, "assistant", result.text, provider_id=provider_id,
                                          metadata={"task_id": task_id, **result_metadata})
            self.database.add_metric(provider_id, self._workload(prompt), predicted_seconds, duration, True)
        except Exception as error:
            duration = time.monotonic() - started
            cancelled = cancel.is_set()
            self.database.update_task(task_id, status="cancelled" if cancelled else "failed",
                stage="已停止" if cancelled else "執行失敗", error=str(error) or error.__class__.__name__,
                completed_at=utcnow())
            self.database.add_task_event(task_id, str(error), level="warning" if cancelled else "error")
            if conversation_id and publish_message and not cancelled:
                self.database.add_message(conversation_id, "assistant", f"執行失敗：{error}", provider_id=provider_id,
                                          metadata={"task_id": task_id, "error": True})
            self.database.add_metric(provider_id, self._workload(prompt), predicted_seconds, duration, False)
        finally:
            if guard:
                guard.close()
            with self._lock:
                self._cancel_events.pop(task_id, None)
                self._threads.pop(task_id, None)
            self._sync_live_board(task_id, project.get("path"), selected_files)

    @staticmethod
    def _workload(prompt: str) -> str:
        return "small" if len(prompt) < 300 else ("medium" if len(prompt) < 1200 else "large")

    def run_inline(self, provider_id: str, title: str, prompt: str, project: dict[str, Any],
                   conversation_id: str | None, permission_mode: str, predicted_seconds: int,
                   parent_task_id: str, web_access: bool = True,
                   selected_files: list[str] | None = None) -> tuple[dict[str, Any], ProviderResult]:
        selected_files = selected_files or []
        task = self.database.create_task(provider_id, title, prompt, conversation_id, project.get("id"),
                                         predicted_seconds, future_iso(predicted_seconds), parent_task_id=parent_task_id,
                                         metadata={"selected_files": selected_files})
        task_id = task["id"]
        cancel = self._cancel_events.get(parent_task_id, threading.Event())
        started = time.monotonic()
        self.database.update_task(task_id, status="running", stage="執行中", progress=0, started_at=utcnow())
        self._sync_live_board(task_id, project.get("path"), selected_files, title)
        guard: ScopedWorkspaceGuard | None = None

        def emit(stage: str, message: str, progress: float | None, level: str) -> None:
            values: dict[str, Any] = {"stage": stage}
            if progress is not None:
                values["progress"] = max(0, min(99, progress))
            self.database.update_task(task_id, **values)
            self.database.add_task_event(task_id, message, level, progress)
            self._sync_live_board(task_id, project.get("path"), selected_files, message)

        try:
            provider = self.providers.get(provider_id)
            if selected_files and permission_mode != "observe" and getattr(provider, "kind", "") in {"cli", "system"}:
                guard = ScopedWorkspaceGuard(Path(project["path"]), selected_files)
            parent = self.database.get_task(parent_task_id) or {}
            parent_metadata = parent.get("metadata") if isinstance(parent.get("metadata"), dict) else {}
            cli_profile_homes = parent_metadata.get("cli_profile_homes") or self.current_cli_profile_homes()
            result = provider.run(ProviderContext(prompt=prompt, project_path=Path(project["path"]),
                permission_mode=permission_mode, selected_files=selected_files,
                history=self._conversation_history(conversation_id), web_access=web_access,
                metadata=self._peer_metadata(task_id, project.get("path"), {"cli_profile_homes": cli_profile_homes})), emit, cancel)
            if guard:
                guard.enforce()
            duration = time.monotonic() - started
            current = self.database.get_task(task_id) or {}
            meta = {**(current.get("metadata") or {}), **result.metadata, "execution_completed": True}
            self.database.update_task(task_id, status="completed", stage="已完成", progress=100,
                result=result.text, session_id=result.session_id, metadata_json=meta, completed_at=utcnow())
            self.database.add_metric(provider_id, self._workload(prompt), predicted_seconds, duration, True)
            return self.database.get_task(task_id) or task, result
        except Exception as error:
            self.database.update_task(task_id, status="failed", stage="執行失敗", error=str(error), completed_at=utcnow())
            self.database.add_metric(provider_id, self._workload(prompt), predicted_seconds, time.monotonic() - started, False)
            raise
        finally:
            if guard:
                guard.close()
            self._sync_live_board(task_id, project.get("path"), selected_files)

    def register_parent(self, task_id: str, cancel: threading.Event, thread: threading.Thread) -> None:
        with self._lock:
            self._cancel_events[task_id] = cancel
            self._threads[task_id] = thread

    def unregister_parent(self, task_id: str) -> None:
        with self._lock:
            self._cancel_events.pop(task_id, None)
            self._threads.pop(task_id, None)

    def cancel(self, task_id: str) -> bool:
        with self._lock:
            event = self._cancel_events.get(task_id)
        if not event:
            return False
        self.database.update_task(task_id, status="cancelling", stage="正在停止")
        event.set()
        return True

    def wait(self, task_id: str, timeout: float | None = None) -> dict[str, Any] | None:
        with self._lock:
            thread = self._threads.get(task_id)
        if thread:
            thread.join(timeout=timeout)
        return self.database.get_task(task_id)
