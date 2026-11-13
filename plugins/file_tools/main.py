import os
import json
import csv

def count_words(file_path: str) -> dict:
    if not os.path.isfile(file_path):
        return {"status": "error", "error": f"檔案不存在: {file_path}"}
    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        text = f.read()
    lines = text.count("\n") + 1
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
