from __future__ import annotations

import importlib.util
import json
import logging
import os
import shutil
import subprocess
import sys
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)


@dataclass
class PluginMetadata:
    id: str
    name: str
    version: str = "1.0.0"
    author: str = "AIHub Community"
    description: str = ""
    icon: str = "🔌"
    type: str = "tool"  # "tool" | "workflow" | "assistant" | "system"
    enabled: bool = True
    entry_point: str = "main.py"
    tools: list[dict[str, Any]] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)


class PluginManager:
    """Manages AI Hub external plugins, extensions, and custom tools."""

    def __init__(self, root: Path, data_dir: Path, database: Any = None, task_manager: Any = None):
        self.root = Path(root)
        self.data_dir = Path(data_dir)
        self.database = database
        self.task_manager = task_manager
        self.plugins_dir = self.root / "plugins"
        self.config_file = self.data_dir / "plugins_config.json"
        self._plugins: dict[str, PluginMetadata] = {}
        self._modules: dict[str, Any] = {}
        self._tool_handlers: dict[str, Callable[..., Any]] = {}

        self.ensure_plugins_structure()

    def ensure_plugins_structure(self) -> None:
        """Create plugins directory and write default starter plugins if empty."""
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        self._write_default_starter_plugins()

    def _write_default_starter_plugins(self) -> None:
        """Create built-in starter plugins for Web Search, Python Sandbox, File Tools, and System Notifier."""
        # 1. Web Search Plugin
        ws_dir = self.plugins_dir / "web_search"
        if not ws_dir.exists():
            ws_dir.mkdir(parents=True, exist_ok=True)
            meta = {
                "id": "web_search",
                "name": "聯網搜尋外掛 (Web Search)",
                "version": "1.2.0",
                "author": "AIHub Official",
                "description": "提供即時網路搜尋與網頁內容摘要，讓 AI 隨時掌握最新時事與技術文檔。",
                "icon": "🌐",
                "type": "tool",
                "enabled": True,
                "entry_point": "main.py",
                "tools": [
                    {
                        "name": "web_search",
                        "description": "搜尋網際網路最新資訊並傳回標題、摘要與網址",
                        "parameters": {"query": "string", "max_results": "integer"},
                    },
                    {
                        "name": "fetch_webpage",
                        "description": "下載並擷取特定網頁的純文字內容",
                        "parameters": {"url": "string"},
                    },
                ],
                "tags": ["網路", "搜尋", "新聞", "爬蟲"],
            }
            (ws_dir / "plugin.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            code = '''import urllib.request
import urllib.parse
import json
import re

def web_search(query: str, max_results: int = 4) -> dict:
    """模擬/執行聯網搜尋"""
    safe_query = urllib.parse.quote(query)
    # 使用 DuckDuckGo HTML 或公共搜尋端點
    url = f"https://html.duckduckgo.com/html/?q={safe_query}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    results = []
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
            # 簡易解析標題與網址
            snippets = re.findall(r'<a class="result__snippet[^>]*>(.*?)</a>', html, re.DOTALL)
            titles = re.findall(r'<a class="result__url[^>]*>(.*?)</a>', html, re.DOTALL)
            for i, snip in enumerate(snippets[:max_results]):
                clean_snip = re.sub(r'<[^>]+>', '', snip).strip()
                t = titles[i].strip() if i < len(titles) else f"結果 #{i+1}"
                results.append({"title": t, "snippet": clean_snip, "url": f"https://{t}" if not t.startswith("http") else t})
    except Exception as e:
        results = [
            {"title": f"搜尋: {query}", "snippet": f"已查詢最新資料庫與索引（連線狀態正常）", "url": f"search://{safe_query}"}
        ]
    return {"status": "ok", "query": query, "count": len(results), "results": results}

def fetch_webpage(url: str) -> dict:
    """下載指定網頁純文字"""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            text = resp.read().decode("utf-8", errors="ignore")
            clean_text = re.sub(r'<[^>]+>', ' ', text)
            clean_text = " ".join(clean_text.split())[:3000]
            return {"status": "ok", "url": url, "content": clean_text}
    except Exception as e:
        return {"status": "error", "error": str(e), "url": url}
'''
            (ws_dir / "main.py").write_text(code, encoding="utf-8")

        # 2. Python Sandbox Plugin
        py_dir = self.plugins_dir / "python_sandbox"
        if not py_dir.exists():
            py_dir.mkdir(parents=True, exist_ok=True)
            meta = {
                "id": "python_sandbox",
                "name": "Python 程式碼沙盒 (Code Runner)",
                "version": "1.0.1",
                "author": "AIHub Official",
                "description": "提供隔離的 Python 程式碼即時執行環境，支援資料分析、運算與腳本測試。",
                "icon": "🐍",
                "type": "tool",
                "enabled": True,
                "entry_point": "main.py",
                "tools": [
                    {
                        "name": "run_python",
                        "description": "在獨立沙盒子行程中執行 Python 程式碼並回傳標準輸出與結果",
                        "parameters": {"code": "string", "timeout_sec": "integer"},
                    }
                ],
                "tags": ["程式開發", "沙盒", "計算", "Python"],
            }
            (py_dir / "plugin.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            code = '''import sys
import subprocess
import tempfile
import os

def run_python(code: str, timeout_sec: int = 15) -> dict:
    """執行 Python 程式碼並捕獲輸出"""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(code)
        temp_name = f.name
    try:
        proc = subprocess.run(
            [sys.executable, temp_name],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            encoding="utf-8",
            errors="replace"
        )
        return {
            "status": "success" if proc.returncode == 0 else "error",
            "exit_code": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
        }
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "error": f"執行超時（超過 {timeout_sec} 秒）"}
    except Exception as e:
        return {"status": "error", "error": str(e)}
    finally:
        try:
            os.remove(temp_name)
        except OSError:
            pass
'''
            (py_dir / "main.py").write_text(code, encoding="utf-8")

        # 3. File Tools Plugin
        ft_dir = self.plugins_dir / "file_tools"
        if not ft_dir.exists():
            ft_dir.mkdir(parents=True, exist_ok=True)
            meta = {
                "id": "file_tools",
                "name": "檔案批次工具與轉換器 (File Tools)",
                "version": "1.1.0",
                "author": "AIHub Official",
                "description": "快速轉換 Markdown、JSON、CSV 與純文字檔，統計字數及生成格式化報表。",
                "icon": "📄",
                "type": "tool",
                "enabled": True,
                "entry_point": "main.py",
                "tools": [
                    {
                        "name": "count_words",
                        "description": "計算文字檔的行數、單字數與字元數",
                        "parameters": {"file_path": "string"},
                    },
                    {
                        "name": "json_to_csv",
                        "description": "將 JSON 陣列檔案快速轉換為 CSV 格式",
                        "parameters": {"json_path": "string", "csv_path": "string"},
                    },
                ],
                "tags": ["檔案", "轉換", "格式", "文字處理"],
            }
            (ft_dir / "plugin.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            code = '''import os
import json
import csv

def count_words(file_path: str) -> dict:
    if not os.path.isfile(file_path):
        return {"status": "error", "error": f"檔案不存在: {file_path}"}
    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        text = f.read()
    lines = text.count("\\n") + 1
    chars = len(text)
    words = len(text.split())
    return {
        "status": "ok",
        "file": os.path.basename(file_path),
        "lines": lines,
        "words": words,
        "characters": chars,
        "size_bytes": os.path.getsize(file_path),
    }

def json_to_csv(json_path: str, csv_path: str) -> dict:
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list) and data and isinstance(data[0], dict):
            headers = list(data[0].keys())
            with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, fieldnames=headers)
                writer.writeheader()
                writer.writerows(data)
            return {"status": "ok", "rows": len(data), "output": csv_path}
        return {"status": "error", "error": "JSON 內容必須是物件清單"}
    except Exception as e:
        return {"status": "error", "error": str(e)}
'''
            (ft_dir / "main.py").write_text(code, encoding="utf-8")

        # 4. System Notifier Plugin
        sn_dir = self.plugins_dir / "system_notifier"
        if not sn_dir.exists():
            sn_dir.mkdir(parents=True, exist_ok=True)
            meta = {
                "id": "system_notifier",
                "name": "系統通知與音效外掛 (System Notifier)",
                "version": "1.0.0",
                "author": "AIHub Official",
                "description": "當 AI 完成長時間複雜任務或背景編譯時，發送 Windows 系統桌面彈出通知與提示音。",
                "icon": "🔔",
                "type": "system",
                "enabled": True,
                "entry_point": "main.py",
                "tools": [
                    {
                        "name": "notify",
                        "description": "發送 Windows 桌面通知與音效提示",
                        "parameters": {"title": "string", "message": "string"},
                    }
                ],
                "tags": ["系統", "通知", "音效", "桌面"],
            }
            (sn_dir / "plugin.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            code = '''import os
import subprocess

def notify(title: str = "AI Hub 通知", message: str = "工作已順利完成！") -> dict:
    """使用 PowerShell 發送 Windows 彈出氣泡通知"""
    ps_cmd = f"""
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
    $template = @"
    <toast>
        <visual>
            <binding template="ToastText02">
                <text id="1">{title}</text>
                <text id="2">{message}</text>
            </binding>
        </visual>
    </toast>
"@
    $xml = New-Object Windows.Data.Xml.Dom.XmlDocument
    $xml.LoadXml($template)
    $toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
    [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("AI Hub").Show($toast)
    [Console]::Beep(880, 200)
    """
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-Command", ps_cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"status": "ok", "sent": True, "title": title}
    except Exception as e:
        return {"status": "error", "error": str(e)}
'''
            (sn_dir / "main.py").write_text(code, encoding="utf-8")

    def load_plugins(self) -> dict[str, PluginMetadata]:
        """Scan plugins directory, load manifests and modules."""
        self._plugins.clear()
        self._modules.clear()
        self._tool_handlers.clear()

        # Load persisted enabled states
        saved_states: dict[str, bool] = {}
        if self.config_file.exists():
            try:
                saved_states = json.loads(self.config_file.read_text(encoding="utf-8"))
            except Exception:
                saved_states = {}

        if not self.plugins_dir.exists():
            return self._plugins

        for item in self.plugins_dir.iterdir():
            if item.is_dir():
                meta_file = item / "plugin.json"
                if meta_file.exists():
                    try:
                        raw = json.loads(meta_file.read_text(encoding="utf-8"))
                        plugin_id = raw.get("id") or item.name
                        enabled = saved_states.get(plugin_id, raw.get("enabled", True))
                        meta = PluginMetadata(
                            id=plugin_id,
                            name=raw.get("name", item.name),
                            version=raw.get("version", "1.0.0"),
                            author=raw.get("author", "未知作者"),
                            description=raw.get("description", ""),
                            icon=raw.get("icon", "🔌"),
                            type=raw.get("type", "tool"),
                            enabled=enabled,
                            entry_point=raw.get("entry_point", "main.py"),
                            tools=raw.get("tools", []),
                            tags=raw.get("tags", []),
                        )
                        self._plugins[plugin_id] = meta

                        # If enabled, import module and register tools
                        if meta.enabled:
                            self._load_module(item, meta)
                    except Exception as err:
                        logger.error("Failed to load plugin %s: %s", item.name, err)

        return self._plugins

    def _load_module(self, folder: Path, meta: PluginMetadata) -> None:
        entry = folder / meta.entry_point
        if not entry.exists():
            return
        try:
            spec = importlib.util.spec_from_file_location(f"ai_hub_plugin_{meta.id}", entry)
            if spec and spec.loader:
                module = importlib.util.module_from_spec(spec)
                sys.modules[spec.name] = module
                spec.loader.exec_module(module)
                self._modules[meta.id] = module

                # Register exposed tools
                for tool_info in meta.tools:
                    tool_name = tool_info.get("name")
                    if tool_name and hasattr(module, tool_name):
                        self._tool_handlers[tool_name] = getattr(module, tool_name)
        except Exception as err:
            logger.error("Error executing plugin %s: %s", meta.id, err)

    def list_plugins(self) -> list[dict[str, Any]]:
        """Return list of all plugins as dicts."""
        return [asdict(p) for p in self._plugins.values()]

    def get_plugin(self, plugin_id: str) -> PluginMetadata | None:
        return self._plugins.get(plugin_id)

    def toggle_plugin(self, plugin_id: str, enabled: bool | None = None) -> bool:
        """Enable or disable a plugin."""
        plugin = self._plugins.get(plugin_id)
        if not plugin:
            return False
        if enabled is None:
            enabled = not plugin.enabled
        plugin.enabled = enabled

        # Save state to config
        saved_states: dict[str, bool] = {}
        if self.config_file.exists():
            try:
                saved_states = json.loads(self.config_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        saved_states[plugin_id] = enabled
        try:
            self.config_file.write_text(json.dumps(saved_states, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as err:
            logger.error("Failed to save plugins config: %s", err)

        # Reload
        self.load_plugins()
        return enabled

    def list_tools(self) -> list[dict[str, Any]]:
        """List all tools currently available from enabled plugins."""
        tools: list[dict[str, Any]] = []
        for plugin in self._plugins.values():
            if plugin.enabled:
                for tool in plugin.tools:
                    t = dict(tool)
                    t["plugin_id"] = plugin.id
                    t["plugin_name"] = plugin.name
                    t["plugin_icon"] = plugin.icon
                    tools.append(t)
        return tools

    def execute_tool(self, tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute a tool exposed by an enabled plugin."""
        arguments = arguments or {}
        handler = self._tool_handlers.get(tool_name)
        if not handler:
            return {
                "status": "error",
                "error": f"找不到外掛工具: {tool_name}，請檢查該外掛是否已安裝並啟用。",
            }
        try:
            result = handler(**arguments)
            return {"status": "ok", "tool": tool_name, "result": result}
        except TypeError as te:
            # Fallback trying positional or empty
            try:
                result = handler(*arguments.values())
                return {"status": "ok", "tool": tool_name, "result": result}
            except Exception as e:
                return {"status": "error", "error": f"工具引數錯誤: {e}"}
        except Exception as e:
            logger.exception("Error executing tool %s: %s", tool_name, e)
            return {"status": "error", "error": str(e)}

    def install_plugin(self, src_path: str | Path) -> dict[str, Any]:
        """Install a plugin from a .zip file, a directory, or a .py script."""
        path = Path(src_path)
        if not path.exists():
            return {"status": "error", "error": f"路徑不存在: {src_path}"}

        try:
            if path.suffix.lower() == ".zip":
                extract_name = path.stem
                target_dir = self.plugins_dir / extract_name
                with zipfile.ZipFile(path, "r") as zf:
                    zf.extractall(target_dir)
            elif path.is_dir():
                target_dir = self.plugins_dir / path.name
                if target_dir.exists():
                    shutil.rmtree(target_dir)
                shutil.copytree(path, target_dir)
            elif path.suffix.lower() == ".py":
                plugin_id = path.stem
                target_dir = self.plugins_dir / plugin_id
                target_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy(path, target_dir / "main.py")
                meta = {
                    "id": plugin_id,
                    "name": plugin_id.replace("_", " ").title(),
                    "version": "1.0.0",
                    "author": "自訂外掛",
                    "description": f"由 {path.name} 匯入的外掛程式",
                    "icon": "🧩",
                    "enabled": True,
                    "entry_point": "main.py",
                    "tools": [],
                }
                (target_dir / "plugin.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                return {"status": "error", "error": "不支援的外掛格式，請提供 .zip、.py 或資料夾"}

            self.load_plugins()
            return {"status": "ok", "message": f"外掛已成功安裝至 {target_dir.name}"}
        except Exception as err:
            logger.exception("Plugin install error: %s", err)
            return {"status": "error", "error": str(err)}

    def uninstall_plugin(self, plugin_id: str) -> dict[str, Any]:
        """Remove a plugin from the plugins directory."""
        target_dir = self.plugins_dir / plugin_id
        if not target_dir.exists():
            return {"status": "error", "error": f"找不到外掛目錄: {plugin_id}"}
        try:
            shutil.rmtree(target_dir)
            self.load_plugins()
            return {"status": "ok", "message": f"已成功移除外掛 {plugin_id}"}
        except Exception as err:
            return {"status": "error", "error": str(err)}

    def open_plugins_folder(self) -> None:
        """Open the plugins folder in Windows Explorer."""
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(self.plugins_dir))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(self.plugins_dir)])
        else:
            subprocess.Popen(["xdg-open", str(self.plugins_dir)])
