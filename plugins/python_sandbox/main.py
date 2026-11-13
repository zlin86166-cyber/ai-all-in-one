import sys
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
