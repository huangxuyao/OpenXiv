import type { TranslationItem } from "../types";

export const paperPath = (id: string, suffix = "") =>
  `/api/papers/${encodeURIComponent(id)}${suffix && !suffix.startsWith("/") ? "/" : ""}${suffix}`;
export const cropImage = (paperId: string, cropId: string) =>
  paperPath(paperId, `/crops/${encodeURIComponent(cropId)}/image`);

export function json(method: string, body: unknown): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

async function checked(path: string, options?: RequestInit) {
  const response = await fetch(path, options);
  if (response.ok) return response;
  const payload = await response.json().catch(() => null);
  const detail = payload?.detail;
  const message = Array.isArray(detail)
    ? detail.map(issue => [issue.loc?.slice(1).join("."), issue.msg].filter(Boolean).join(" · ")).join("\n")
    : detail;
  throw new Error(typeof message === "string" && message ? message : `请求失败（HTTP ${response.status}）`);
}

export function request<T>(path: string, options?: RequestInit): Promise<T>;
export async function request(path: string, options?: RequestInit): Promise<unknown> {
  const response = await checked(path, options);
  return response.status === 204 ? undefined : response.json();
}

export async function download(path: string, fallbackName: string, options: RequestInit) {
  const response = await checked(path, options);
  const file = await response.blob();
  options.signal?.throwIfAborted();
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition)?.[1];
  let filename = fallbackName;
  if (encoded) {
    try { filename = decodeURIComponent(encoded); } catch { /* Keep the fallback filename. */ }
  }
  const url = URL.createObjectURL(file);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

interface StreamResult {
  model: string;
  translation?: TranslationItem;
  message_id?: string;
  overview?: string;
}

export async function stream(path: string, body: unknown, onDelta: (text: string) => void, signal?: AbortSignal): Promise<StreamResult> {
  const response = await checked(path, { ...json("POST", body), signal });
  if (!response.body) throw new Error("未收到模型响应。");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += value ?? "";
      let boundary;
      while ((boundary = /\r?\n\r?\n/.exec(buffer))) {
        const lines = buffer.slice(0, boundary.index).split(/\r?\n/);
        buffer = buffer.slice(boundary.index + boundary[0].length);
        const event = lines.find(line => line.startsWith("event:"))?.slice(6).trim();
        const data = lines.filter(line => line.startsWith("data:")).map(line => line.slice(5).trimStart()).join("\n");
        if (!data) continue;
        const payload = JSON.parse(data);
        if (event === "error") throw new Error(payload.message || "生成失败。");
        if (event === "delta") onDelta(payload.text);
        if (event === "done") return payload;
      }
      if (done) throw new Error("生成中断，请重试。");
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
