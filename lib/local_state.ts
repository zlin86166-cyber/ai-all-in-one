import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";

export function loadLocalState<T>(filename: string, decode: (value: unknown) => T): T | null {
  let raw: string;
  try {
    raw = fs.readFileSync(filename, "utf8");
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return null;
    throw error;
  }
  try {
    return decode(JSON.parse(raw));
  } catch (error) {
    throw new Error(`本機資料無法讀取，未覆寫原檔：${filename}`, { cause: error });
  }
}

export function saveLocalState(filename: string, state: unknown): void {
  fs.mkdirSync(path.dirname(filename), { recursive: true, mode: 0o700 });
  const temporary = `${filename}.${crypto.randomUUID()}.tmp`;
  try {
    fs.writeFileSync(temporary, JSON.stringify(state), {
      encoding: "utf8", mode: 0o600, flag: "wx", flush: true,
    });
    fs.renameSync(temporary, filename);
  } finally {
    fs.rmSync(temporary, { force: true });
  }
}
