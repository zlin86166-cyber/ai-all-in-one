"""Local CLI account profiles and read-only GitHub project binding."""

from __future__ import annotations

import json
import base64
import os
import re
import shutil
import subprocess
import threading
import urllib.parse
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import AppPaths
from .providers import _find_command, _process_command, _runtime_environment


CLI_PROVIDERS = {"codex", "gemini"}
GITHUB_HOST = "github.com"


class AccountError(ValueError):
    pass


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AccountManager:
    """Tracks account labels and CLI-owned credential directories, never tokens."""

    def __init__(self, paths: AppPaths):
        self.paths = paths
        self.registry_path = paths.data / "cli-accounts.json"
        local_app_data = os.environ.get("LOCALAPPDATA")
        data_root = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
        self.profile_root = data_root / "AIHub" / "accounts"
        self._lock = threading.RLock()
        self._state = self._load()

    def _load(self) -> dict[str, Any]:
        try:
            value = json.loads(self.registry_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            value = {}
        if not isinstance(value, dict):
            value = {}
        profiles = value.get("profiles")
        if not isinstance(profiles, dict):
            profiles = {}
        active = value.get("active")
        if not isinstance(active, dict):
            active = {}
        links = value.get("github_project_links")
        if not isinstance(links, dict):
            links = {}
        cleaned_profiles = {
            provider: [
                {
                    "id": item["id"],
                    "label": str(item.get("label") or "CLI 帳號")[:48],
                    "created_at": item.get("created_at"),
                }
                for item in profiles.get(provider, [])
                if isinstance(item, dict) and self._valid_profile_id(item.get("id"))
            ] if isinstance(profiles.get(provider, []), list) else []
            for provider in CLI_PROVIDERS
        }
        active_profiles = {
            provider: str(active.get(provider) or "default")
            for provider in CLI_PROVIDERS
        }
        for provider in CLI_PROVIDERS:
            if active_profiles[provider] != "default" and not any(
                item["id"] == active_profiles[provider] for item in cleaned_profiles[provider]
            ):
                active_profiles[provider] = "default"
        return {
            "version": 1,
            "profiles": cleaned_profiles,
            "active": active_profiles,
            "github_project_links": {
                str(key): item for key, item in links.items() if isinstance(item, dict)
            },
        }

    @staticmethod
    def _valid_profile_id(value: Any) -> bool:
        return isinstance(value, str) and bool(re.fullmatch(r"[a-f0-9]{32}", value))

    def _save(self) -> None:
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.registry_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self._state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, self.registry_path)

    def _profile_home(self, provider: str, profile_id: str) -> Path:
        if not self._valid_profile_id(profile_id):
            raise AccountError("帳號設定無效。")
        return self.profile_root / provider / profile_id

    def active_profile_homes(self) -> dict[str, str]:
        with self._lock:
            result: dict[str, str] = {}
            for provider in CLI_PROVIDERS:
                profile_id = self._state["active"].get(provider, "default")
                if profile_id != "default" and self._valid_profile_id(profile_id):
                    result[provider] = str(self._profile_home(provider, profile_id))
            return result

    @staticmethod
    def environment_for(provider: str, home: str | Path | None,
                        base_environment: dict[str, str] | None = None) -> dict[str, str]:
        environment = dict(base_environment or os.environ)
        if not home:
            return environment
        profile_home = str(Path(home).resolve())
        if provider == "codex":
            environment["CODEX_HOME"] = profile_home
            environment.pop("OPENAI_API_KEY", None)
            environment.pop("CODEX_API_KEY", None)
        elif provider == "gemini":
            # Node's os.homedir() on Windows resolves USERPROFILE; Gemini CLI stores
            # Google OAuth credentials below ~/.gemini.
            environment["USERPROFILE"] = profile_home
            environment["HOME"] = profile_home
            for name in (
                "GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI",
                "GOOGLE_GENAI_USE_GCA", "GOOGLE_APPLICATION_CREDENTIALS",
            ):
                environment.pop(name, None)
        return environment

    def _launch_console(self, command: list[str], cwd: Path, environment: dict[str, str]) -> int:
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) if os.name == "nt" else 0
        process = subprocess.Popen(
            command,
            cwd=str(cwd),
            env=environment,
            creationflags=flags,
            start_new_session=os.name != "nt",
        )
        return int(process.pid)

    def _launch_background_auth(self, command: list[str], cwd: Path, environment: dict[str, str]) -> int:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        process = subprocess.Popen(
            command,
            cwd=str(cwd),
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            start_new_session=os.name != "nt",
        )
        return int(process.pid)

    def start_google_unified_login(self, label: str = "Google 統一登入") -> dict[str, Any]:
        """Compatibility response: provider CLI credentials cannot be unified or copied."""
        clean_label = str(label or "Google 統一登入").strip()[:48] or "Google 統一登入"
        return {
            "unified": False,
            "status": "separate_cli_login_required",
            "label": clean_label,
            "providers": {},
            "message": "Codex CLI 與 Gemini CLI 使用各自的官方登入流程，不能以單一 Google 登入互相授權；AI Hub 不會複製 OAuth 憑證。請分別啟動各 CLI 登入。",
        }

    def start_cli_login(self, provider: str, label: str) -> dict[str, Any]:
        if provider not in CLI_PROVIDERS:
            raise AccountError("不支援的 CLI 帳號類型。")
        label = str(label or "").strip()
        if not label or len(label) > 48:
            raise AccountError("請輸入 1 至 48 個字元的帳號標籤。")
        executable = _find_command(provider, self.paths)
        if executable is None:
            raise AccountError(f"找不到 {provider} CLI，請先到「模型與連線」安裝。")
        with self._lock:
            profiles = self._state["profiles"][provider]
            if len(profiles) >= 12:
                raise AccountError("單一 CLI 最多管理 12 個隔離帳號。")
            profile_id = uuid.uuid4().hex
            home = self._profile_home(provider, profile_id)
            previous_active = self._state["active"].get(provider, "default")
            try:
                home.mkdir(parents=True, exist_ok=False)
            except OSError as error:
                raise AccountError(f"無法建立 {provider} 帳號資料夾：{error}") from error
            arguments = ["login"] if provider == "codex" else []
            if provider == "codex":
                try:
                    (home / "config.toml").write_text(
                        'cli_auth_credentials_store = "file"\n', encoding="utf-8"
                    )
                except OSError as error:
                    raise AccountError(f"無法準備 Codex 帳號設定：{error}") from error
            environment = self.environment_for(provider, home, _runtime_environment(self.paths))
            profiles.append({"id": profile_id, "label": label, "created_at": _utcnow()})
            # Keep the existing working account active until the new CLI login has
            # completed and the user explicitly selects the new profile.
            self._save()
            try:
                pid = self._launch_console(
                    _process_command(executable, arguments), self.paths.root, environment
                )
            except OSError as error:
                profiles[:] = [item for item in profiles if item["id"] != profile_id]
                self._state["active"][provider] = previous_active
                self._save()
                raise AccountError(f"無法開啟 {provider} 登入視窗：{error}") from error
        return {"provider": provider, "profile_id": profile_id, "label": label, "pid": pid}

    def activate(self, provider: str, profile_id: str) -> dict[str, Any]:
        if provider not in CLI_PROVIDERS:
            raise AccountError("不支援的 CLI 帳號類型。")
        with self._lock:
            if profile_id != "default" and not any(
                item["id"] == profile_id for item in self._state["profiles"][provider]
            ):
                raise AccountError("找不到這個 CLI 帳號。")
            self._state["active"][provider] = profile_id
            self._save()
        return {"provider": provider, "active_profile_id": profile_id}

    @staticmethod
    def _email_from_text(value: str) -> str | None:
        match = re.search(r"(?<![A-Z0-9._%+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![A-Z0-9._%+-])", value, re.IGNORECASE)
        return match.group(0) if match else None

    @classmethod
    def _google_account_email(cls, path: Path) -> str | None:
        """Read only an allowlisted email field; never return credential/token values."""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return None

        identity_keys = {"email", "emailaddress", "useremail", "activeemail", "accountemail", "active", "selected"}
        secret_keys = {"access_token", "refreshtoken", "idtoken", "token", "credentials", "password", "client_secret", "apikey"}

        def find(value: Any) -> str | None:
            if isinstance(value, dict):
                for key, item in value.items():
                    normalized = re.sub(r"[^a-z]", "", str(key).lower())
                    if normalized in identity_keys and isinstance(item, str):
                        email = cls._email_from_text(item)
                        if email:
                            return email
                for key, item in value.items():
                    normalized = re.sub(r"[^a-z]", "", str(key).lower())
                    if normalized not in secret_keys:
                        email = find(item)
                        if email:
                            return email
            elif isinstance(value, list):
                for item in value:
                    email = find(item)
                    if email:
                        return email
            return None

        return find(data)

    @classmethod
    def _codex_auth_email(cls, home: str | None) -> str | None:
        """Extract only the email claim from Codex's local ID token, never the token."""
        codex_home = Path(home) if home else Path(
            os.environ.get("CODEX_HOME") or (Path.home() / ".codex")
        )
        try:
            data = json.loads((codex_home / "auth.json").read_text(encoding="utf-8"))
            token = data.get("tokens", {}).get("id_token") if isinstance(data, dict) else None
            if not isinstance(token, str):
                return None
            segments = token.split(".")
            if len(segments) < 2:
                return None
            payload = segments[1].encode("ascii")
            payload += b"=" * (-len(payload) % 4)
            claims = json.loads(base64.urlsafe_b64decode(payload))
            email = claims.get("email") if isinstance(claims, dict) else None
            return cls._email_from_text(email) if isinstance(email, str) else None
        except (OSError, UnicodeError, ValueError, TypeError, json.JSONDecodeError):
            return None

    def _cli_snapshot(self, provider: str, include_usage: bool) -> dict[str, Any]:
        executable = _find_command(provider, self.paths)
        with self._lock:
            profiles = [dict(item) for item in self._state["profiles"][provider]]
            active_id = self._state["active"].get(provider, "default")
        profiles.insert(0, {"id": "default", "label": "系統預設帳號", "created_at": None})
        accounts: list[dict[str, Any]] = []
        auth_by_id: dict[str, bool] = {}
        identity_by_id: dict[str, str] = {}
        usage_by_id: dict[str, dict[str, Any]] = {}
        usage_errors: dict[str, str] = {}

        def codex_status(home: str | None) -> tuple[bool, str | None]:
            assert executable is not None
            env = self.environment_for(provider, home, _runtime_environment(self.paths))
            try:
                result = subprocess.run(
                    _process_command(executable, ["login", "status"]),
                    cwd=str(self.paths.root), env=env,
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=8, check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                identity = self._email_from_text((result.stdout or "") + "\n" + (result.stderr or ""))
                if result.returncode == 0 and not identity:
                    identity = self._codex_auth_email(home)
                return result.returncode == 0, identity
            except (OSError, subprocess.TimeoutExpired):
                return False, None

        if provider == "codex" and executable:
            with ThreadPoolExecutor(max_workers=4, thread_name_prefix="codex-login-check") as pool:
                checks = {}
                for item in profiles:
                    home = None if item["id"] == "default" else str(self._profile_home(provider, item["id"]))
                    checks[pool.submit(codex_status, home)] = item["id"]
                for future in as_completed(checks):
                    try:
                        authenticated, identity = future.result()
                        auth_by_id[checks[future]] = authenticated
                        if identity:
                            identity_by_id[checks[future]] = identity
                    except Exception:
                        auth_by_id[checks[future]] = False

        if include_usage and provider == "codex" and executable:
            from .cli_usage import CliUsageError, query_codex_usage

            usage_futures: dict[Any, dict[str, Any]] = {}
            with ThreadPoolExecutor(max_workers=4, thread_name_prefix="codex-account-usage") as pool:
                for item in profiles:
                    if not auth_by_id.get(item["id"], False):
                        continue
                    home = None if item["id"] == "default" else str(self._profile_home(provider, item["id"]))
                    env = self.environment_for(provider, home, _runtime_environment(self.paths))
                    future = pool.submit(query_codex_usage, self.paths, self.paths.root, 12.0, env)
                    usage_futures[future] = item
                for future in as_completed(usage_futures):
                    item = usage_futures[future]
                    try:
                        usage_by_id[item["id"]] = future.result()
                    except Exception as error:
                        usage_errors[item["id"]] = str(error) if isinstance(error, CliUsageError) else "用量暫時無法取得"

        for item in profiles:
            home = None if item["id"] == "default" else str(self._profile_home(provider, item["id"]))
            identity: str | None = None
            if not executable:
                state, detail = "missing_cli", f"找不到 {provider} CLI"
            elif provider == "codex":
                authenticated = auth_by_id.get(item["id"], False)
                state = "authenticated" if authenticated else "not_authenticated"
                identity = identity_by_id.get(item["id"])
                detail = f"CLI 已確認登入 · {identity}" if authenticated and identity else (
                    "CLI 已確認登入" if authenticated else "尚未確認登入"
                )
            else:
                gemini_home = Path(home) if home else Path.home()
                credential_dir = gemini_home / ".gemini"
                credential_present = any(
                    (credential_dir / name).is_file()
                    for name in ("oauth_creds.json", "google_accounts.json")
                )
                state = "credentials_present" if credential_present else "not_detected"
                identity = self._google_account_email(credential_dir / "google_accounts.json")
                detail = "尚未偵測到本機憑證"
                if credential_present:
                    detail = f"偵測到 Gemini CLI 本機憑證 · {identity}" if identity else "偵測到 Gemini CLI 本機憑證；尚未驗證服務授權"
            account = {
                "id": item["id"],
                "label": item["label"],
                "active": item["id"] == active_id,
                "state": state,
                "authenticated": state == "authenticated",
                "identity": identity or (item["label"] if state in {"authenticated", "credentials_present"} else None),
                "detail": detail,
                "created_at": item.get("created_at"),
                "usage": usage_by_id.get(item["id"]),
            }
            if item["id"] in usage_errors:
                account["usage_error"] = usage_errors[item["id"]]
            accounts.append(account)

        return {
            "provider": provider,
            "installed": executable is not None,
            "active_profile_id": active_id,
            "accounts": accounts,
            "quota_note": (
                "Codex CLI 回報的帳號速率限制。"
                if provider == "codex"
                else "Gemini CLI 未提供可驗證的帳號總剩餘配額；不以單次對話統計冒充。"
            ),
        }

    def cli_status(self) -> dict[str, Any]:
        """Return account metadata for Codex and Gemini without querying usage or GitHub."""
        return {provider: self._cli_snapshot(provider, False) for provider in ("codex", "gemini")}

    @staticmethod
    def _github_executable() -> Path | None:
        found = shutil.which("gh")
        if not found and os.name == "nt":
            local_app_data = os.environ.get("LOCALAPPDATA")
            if local_app_data:
                candidate = Path(local_app_data) / "Programs" / "GitHub CLI" / "gh.exe"
                if candidate.is_file():
                    return candidate
            for program_files in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
                if program_files:
                    candidate = Path(program_files) / "GitHub CLI" / "gh.exe"
                    if candidate.is_file():
                        return candidate
        return Path(found) if found else None

    @staticmethod
    def _github_accounts(executable: Path) -> tuple[list[dict[str, Any]], str | None]:
        try:
            result = subprocess.run(
                [str(executable), "auth", "status", "--no-refresh", "--json", "hosts"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=12, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired):
            return [], None
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError:
            return [], None
        hosts = payload.get("hosts", {}) if isinstance(payload, dict) else {}
        host = hosts.get(GITHUB_HOST, {}) if isinstance(hosts, dict) else {}
        users: Any = host.get("users", host.get("accounts", [])) if isinstance(host, dict) else host
        if isinstance(users, dict):
            users = list(users.values())
        if not isinstance(users, list):
            users = []
        rows: list[dict[str, Any]] = []
        active = host.get("active") if isinstance(host, dict) else None
        for item in users:
            if isinstance(item, str):
                login, is_active = item, item == active
            elif isinstance(item, dict):
                login = str(item.get("login") or item.get("username") or item.get("name") or "")
                is_active = bool(item.get("active")) or login == active
            else:
                continue
            if login and not any(row["login"] == login for row in rows):
                rows.append({"login": login, "active": is_active})
        if not active:
            active_item = next((row for row in rows if row["active"]), None)
            active = active_item["login"] if active_item else None
        return rows, str(active) if active else None

    @staticmethod
    def _github_remote(project_path: str | Path) -> dict[str, str] | None:
        try:
            result = subprocess.run(
                ["git", "-C", str(project_path), "remote", "get-url", "origin"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=5, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode:
            return None
        value = result.stdout.strip()
        if value.startswith("git@github.com:"):
            path = value.split(":", 1)[1]
        else:
            try:
                parsed = urllib.parse.urlsplit(value)
            except ValueError:
                return None
            if parsed.hostname != GITHUB_HOST:
                return None
            path = parsed.path.lstrip("/")
        path = path.removesuffix(".git").strip("/")
        parts = path.split("/")
        if len(parts) != 2 or not all(re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in parts):
            return None
        return {"repo": f"{parts[0]}/{parts[1]}", "url": f"https://{GITHUB_HOST}/{parts[0]}/{parts[1]}"}

    def status(self, project_id: str | None = None, project_path: str | Path | None = None,
               include_usage: bool = False) -> dict[str, Any]:
        codex = self._cli_snapshot("codex", include_usage)
        gemini = self._cli_snapshot("gemini", False)
        executable = self._github_executable()
        users: list[dict[str, Any]] = []
        active_user = None
        if executable:
            users, active_user = self._github_accounts(executable)
        remote = self._github_remote(project_path) if project_path else None
        with self._lock:
            project_link = self._state["github_project_links"].get(str(project_id or ""))
            if project_link:
                project_link = dict(project_link)
                project_link["stale"] = not remote or project_link.get("repo") != remote.get("repo")
        return {
            "codex": codex,
            "gemini": gemini,
            "github": {
                "installed": executable is not None,
                "accounts": users,
                "active_login": active_user,
                "project_remote": remote,
                "project_link": project_link,
                "note": "專案連結只指定本機 GitHub CLI 帳號；不會公開 repository、邀請協作者或修改 GitHub 權限。",
            },
        }

    def start_github_login(self) -> dict[str, Any]:
        executable = self._github_executable()
        if executable is None:
            raise AccountError("尚未安裝 GitHub CLI；請先安裝 GitHub CLI 再登入。")
        pid = self._launch_console(
            [str(executable), "auth", "login"], self.paths.root, _runtime_environment(self.paths)
        )
        return {"pid": pid, "command": "gh auth login"}

    def activate_github_account(self, login: str) -> dict[str, Any]:
        executable = self._github_executable()
        if executable is None:
            raise AccountError("尚未安裝 GitHub CLI。")
        login = str(login or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", login):
            raise AccountError("GitHub 帳號名稱格式無效。")
        try:
            result = subprocess.run(
                [str(executable), "auth", "switch", "--hostname", GITHUB_HOST, "--user", login],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=15, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise AccountError("無法切換 GitHub CLI 帳號。") from error
        if result.returncode:
            raise AccountError(f"GitHub CLI 無法切換到 {login}；請確認該帳號已登入。")
        return {"active_login": login}

    def activate_project_github_account(self, project_id: str, project_path: str | Path) -> dict[str, Any]:
        with self._lock:
            link = self._state["github_project_links"].get(str(project_id))
            login = str(link.get("login") or "").strip() if isinstance(link, dict) else ""
            repo = str(link.get("repo") or "") if isinstance(link, dict) else ""
        if not login:
            return {"active_login": None, "repo": None}
        remote = self._github_remote(project_path)
        if not remote or remote.get("repo") != repo:
            return {"active_login": None, "repo": repo, "stale": True}
        return {**self.activate_github_account(login), "repo": repo}

    def start_github_install(self) -> dict[str, Any]:
        if os.name != "nt":
            raise AccountError("自動安裝 GitHub CLI 僅支援 Windows。")
        executable = shutil.which("winget")
        if not executable:
            raise AccountError("找不到 winget；請從 GitHub CLI 官方網站安裝。")
        pid = self._launch_console(
            [executable, "install", "--id", "GitHub.cli", "--exact", "--source", "winget"],
            self.paths.root,
            _runtime_environment(self.paths),
        )
        return {"pid": pid, "command": "winget install --id GitHub.cli --exact"}

    def bind_github_project(self, project_id: str, project_path: str | Path, login: str) -> dict[str, Any]:
        executable = self._github_executable()
        if executable is None:
            raise AccountError("尚未安裝 GitHub CLI。")
        login = str(login or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", login):
            raise AccountError("GitHub 帳號名稱格式無效。")
        remote = self._github_remote(project_path)
        if not remote:
            raise AccountError("目前專案沒有可辨識的 github.com origin。")
        self.activate_github_account(login)
        try:
            identity = subprocess.run(
                [str(executable), "api", "user", "--jq", ".login"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=15, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if identity.returncode or identity.stdout.strip().lower() != login.lower():
                raise AccountError("GitHub CLI 回報的目前帳號與選取帳號不符。")
            repo_check = subprocess.run(
                [str(executable), "repo", "view", remote["repo"], "--json", "nameWithOwner,url"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=20, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as error:
            raise AccountError("GitHub 專案存取驗證逾時。") from error
        if repo_check.returncode:
            raise AccountError(f"GitHub 帳號 {login} 尚無法讀取 {remote['repo']}；未建立專案連結。")
        record = {"login": login, "repo": remote["repo"], "url": remote["url"], "checked_at": _utcnow()}
        with self._lock:
            self._state["github_project_links"][str(project_id)] = record
            self._save()
        return record
