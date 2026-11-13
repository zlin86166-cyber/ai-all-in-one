from __future__ import annotations

import json
import http.client
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ai_hub.accounts import AccountError, AccountManager
from ai_hub.config import AppPaths
from ai_hub.providers import ProviderContext, _cli_environment
from ai_hub.server import create_server


class AccountManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.paths = AppPaths.create(self.root / "app")
        local_app_data = self.root / "local"
        local_app_data.mkdir()
        self.env_patch = patch.dict("os.environ", {"LOCALAPPDATA": str(local_app_data)})
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        self.manager = AccountManager(self.paths)

    def test_new_cli_login_creates_isolated_profile_without_storing_tokens(self) -> None:
        executable = self.root / "codex.exe"
        executable.touch()
        with patch("ai_hub.accounts._find_command", return_value=executable), patch.object(
            self.manager, "_launch_console", return_value=4321
        ) as launch:
            result = self.manager.start_cli_login("codex", "work")

        self.assertEqual(result["pid"], 4321)
        self.assertEqual(result["label"], "work")
        home = Path(self.manager.active_profile_homes()["codex"])
        self.assertTrue(home.is_dir())
        self.assertEqual(launch.call_args.args[0][-1:], ["login"])
        self.assertEqual(launch.call_args.args[2]["CODEX_HOME"], str(home.resolve()))
        self.assertIn('cli_auth_credentials_store = "file"', (home / "config.toml").read_text(encoding="utf-8"))
        saved = self.manager.registry_path.read_text(encoding="utf-8")
        self.assertIn('"label": "work"', saved)
        self.assertNotIn("token", saved.lower())

    def test_activation_switches_profile_for_future_cli_processes(self) -> None:
        profile_id = "a" * 32
        self.manager._state["profiles"]["gemini"].append({"id": profile_id, "label": "personal"})
        self.manager.activate("gemini", profile_id)
        home = Path(self.manager.active_profile_homes()["gemini"])
        env = AccountManager.environment_for("gemini", home, {
            "PATH": "cli-path", "GEMINI_API_KEY": "secret", "GOOGLE_API_KEY": "secret"
        })
        self.assertEqual(env["USERPROFILE"], str(home.resolve()))
        self.assertEqual(env["HOME"], str(home.resolve()))
        self.assertEqual(env["PATH"], "cli-path")
        self.assertNotIn("GEMINI_API_KEY", env)
        self.assertNotIn("GOOGLE_API_KEY", env)
        self.manager.activate("gemini", "default")
        self.assertNotIn("gemini", self.manager.active_profile_homes())

    def test_unknown_profile_cannot_be_activated(self) -> None:
        with self.assertRaises(AccountError):
            self.manager.activate("codex", "b" * 32)

    def test_provider_environment_uses_selected_profile_and_drops_competing_keys(self) -> None:
        home = self.root / "isolated" / "codex"
        context = ProviderContext(
            prompt="test", project_path=self.root, permission_mode="observe",
            metadata={"cli_profile_homes": {"codex": str(home)}},
        )
        with patch.dict("os.environ", {"OPENAI_API_KEY": "secret", "CODEX_API_KEY": "secret"}):
            environment = _cli_environment(self.paths, context, "codex")
        self.assertEqual(environment["CODEX_HOME"], str(home.resolve()))
        self.assertNotIn("OPENAI_API_KEY", environment)
        self.assertNotIn("CODEX_API_KEY", environment)

    def test_status_is_explicit_when_cli_dependencies_are_missing(self) -> None:
        with patch("ai_hub.accounts._find_command", return_value=None), patch.object(
            AccountManager, "_github_executable", return_value=None
        ):
            snapshot = self.manager.status()
        self.assertFalse(snapshot["codex"]["installed"])
        self.assertFalse(snapshot["gemini"]["installed"])
        self.assertFalse(snapshot["github"]["installed"])
        self.assertIn("不會公開", snapshot["github"]["note"])

    def test_project_account_auto_switch_requires_remote_to_match_saved_link(self) -> None:
        project_id = "project-1"
        self.manager._state["github_project_links"][project_id] = {
            "login": "alice", "repo": "acme/old-name"
        }
        with patch.object(AccountManager, "_github_remote", return_value={"repo": "acme/new-name"}), patch.object(
            self.manager, "activate_github_account"
        ) as activate:
            result = self.manager.activate_project_github_account(project_id, self.root)
        self.assertTrue(result["stale"])
        activate.assert_not_called()

    def test_accounts_api_requires_local_session_and_returns_selected_project(self) -> None:
        app = SimpleNamespace(
            session_token="test-session",
            account_status=lambda project_id, include_usage: {
                "project_id": project_id, "include_usage": include_usage
            },
        )
        server = create_server(app, "127.0.0.1", 0)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), worker.join(timeout=2)))
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=3)
        self.addCleanup(connection.close)
        connection.request("GET", "/api/accounts?project_id=demo&usage=1", headers={
            "Cookie": "ai_hub_session=test-session",
        })
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(json.loads(response.read()), {"project_id": "demo", "include_usage": True})

        connection.request("GET", "/api/accounts")
        unauthorized = connection.getresponse()
        self.assertEqual(unauthorized.status, 401)

    def test_github_remote_sanitizes_embedded_credentials(self) -> None:
        result = SimpleNamespace(returncode=0, stdout="https://someone:secret@github.com/acme/widget.git\n")
        with patch("ai_hub.accounts.subprocess.run", return_value=result):
            remote = AccountManager._github_remote(self.root)
        self.assertEqual(remote, {
            "repo": "acme/widget",
            "url": "https://github.com/acme/widget",
        })
        self.assertNotIn("secret", json.dumps(remote))

    def test_github_account_parser_returns_only_login_and_active_state(self) -> None:
        executable = self.root / "gh.exe"
        executable.touch()
        result = SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"hosts": {"github.com": {"active": "alice", "users": [
                {"login": "alice", "active": True, "oauth_token": "must-not-return"},
                {"login": "bob", "active": False},
            ]}}}),
        )
        with patch("ai_hub.accounts.subprocess.run", return_value=result):
            users, active = AccountManager._github_accounts(executable)
        self.assertEqual(users, [{"login": "alice", "active": True}, {"login": "bob", "active": False}])
        self.assertEqual(active, "alice")
        self.assertNotIn("oauth_token", json.dumps(users))


if __name__ == "__main__":
    unittest.main()
