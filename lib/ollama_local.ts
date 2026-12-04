type ChatTurn = { role: "user" | "assistant"; content: string };

function endpoint(route: "/api/chat" | "/api/tags"): URL {
  const port = Number(process.env.AIHUB_OLLAMA_PORT ?? 11434);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error("Ollama 連接埠設定無效。");
  }
  return new URL(`http://127.0.0.1:${port}${route}`);
}

export async function listOllamaModels(): Promise<string[]> {
  const response = await fetch(endpoint("/api/tags"), {
    signal: AbortSignal.timeout(5000), redirect: "error",
  });
  if (!response.ok) throw new Error("無法取得 Ollama 模型清單。");
  const payload = (await response.json()) as { models?: Array<{ name?: string; model?: string }> };
  return [...new Set((payload.models ?? [])
    .map(entry => entry.name || entry.model || "")
    .filter(name => typeof name === "string" && name.length > 0 && name.length < 240))]
    .slice(0, 100);
}

export async function chatWithOllama(model: string, messages: ChatTurn[], cancel: AbortSignal): Promise<string> {
  const response = await fetch(endpoint("/api/chat"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ model, messages, stream: false, options: { num_predict: 1024 } }),
    redirect: "error",
    signal: AbortSignal.any([cancel, AbortSignal.timeout(180_000)]),
  });
  if (!response.ok) {
    if (response.status === 404) throw new Error("Ollama 找不到此模型，請重新整理模型清單。");
    throw new Error(`Ollama 回傳錯誤（HTTP ${response.status}）。`);
  }
  const payload = (await response.json()) as { message?: { content?: unknown } };
  const text = payload.message?.content;
  if (typeof text !== "string" || !text.trim()) throw new Error("Ollama 未回傳可顯示的文字。");
  return text.trim();
}
