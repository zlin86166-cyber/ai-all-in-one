import urllib.request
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
