import { useEffect, useState } from "react";
import type { Scope } from "./types";
import { businessError } from "./presentation";
import {replayApiPath} from './replayContext';
export function operationKey(): string {
  const bytes = new Uint8Array(16);
  if (typeof globalThis.crypto?.getRandomValues !== "function")
    throw new Error("当前浏览器无法生成操作标记，请使用支持安全随机数的浏览器。");
  globalThis.crypto.getRandomValues(bytes);
  return "operation_" + Array.from(bytes, value => value.toString(16).padStart(2, "0")).join("");
}
export function query(scope: Scope) {
  const p = new URLSearchParams();
  Object.entries(scope).forEach(([k, v]) => {
    if (v && k !== "selected_interval") p.set(k, v);
  });
  return p.toString();
}
export async function request<T>(
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  path=replayApiPath(path);
  let r: Response;
  try { r = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers:
      body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  }); } catch (error) { if (signal?.aborted) throw error; throw new Error(businessError(error)); }
  let data;
  try { data = await r.json(); } catch (error) { throw new Error(businessError(r.ok ? error : r.statusText)); }
  if(r.status===401&&!path.startsWith('/api/v1/auth/'))window.dispatchEvent(new Event('cecep-session-expired'));
  if (!r.ok)
    throw new Error(
      businessError(data.error || (typeof data.detail==="string"?data.detail:data.detail?"输入内容不符合要求，请检查填写项。":null) || data.answer_markdown || "请求未完成，请稍后重试。"),
    );
  return data as T;
}
export function useResource<T>(
  path: string | null,
  revision: number | string = 0,
  refreshMs = 0,
) {
  path=path?replayApiPath(path):null;
  const [state, setState] = useState<{
    path: string | null;
    data: T | null;
    error: string;
    checking: boolean;
    checkedAt: string | null;
  }>({ path: null, data: null, error: "", checking: false, checkedAt: null });
  useEffect(() => {
    if (!path) {
      return;
    }
    let controller: AbortController | null = null;
    let stopped = false;
    async function check() {
      controller?.abort();
      const current = new AbortController();
      controller = current;
      setState((s) => ({
        path,
        data: s.path === path ? s.data : null,
        error: "",
        checking: true,
        checkedAt: s.path === path ? s.checkedAt : null,
      }));
      try {
        const data = await request<T>(path!, undefined, current.signal);
        if (!stopped && !current.signal.aborted)
          setState({
            path,
            data,
            error: "",
            checking: false,
            checkedAt: new Date().toISOString(),
          });
      } catch (e) {
        if (!stopped && !current.signal.aborted)
          setState((s) => ({
            ...s,
            error: businessError(e),
            checking: false,
          }));
      }
    }
    void check();
    const timer =
      refreshMs > 0
        ? window.setInterval(() => {
            if (document.visibilityState === "visible") void check();
          }, refreshMs)
        : null;
    const visible = () => {
      if (refreshMs > 0 && document.visibilityState === "visible") void check();
    };
    document.addEventListener("visibilitychange", visible);
    return () => {
      stopped = true;
      controller?.abort();
      if (timer !== null) window.clearInterval(timer);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [path, revision, refreshMs]);
  const same = !!path && state.path === path;
  const data = same ? state.data : null;
  return {
    data,
    error: same ? state.error : "",
    loading: !!path && (!same || (!data && state.checking)),
    refreshing: same && state.checking,
    checkedAt: same ? state.checkedAt : null,
  };
}
export function fmt(n: number | null | undefined, decimals = 2) {
  return n === null || n === undefined
    ? "—"
    : n.toLocaleString("zh-CN", {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
      });
}
export function time(value: string) {
  return new Date(value).toLocaleTimeString("zh-CN", {
    timeZone: "Asia/Shanghai",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}
export function stamp(value: string) {
  return new Date(value).toLocaleString("zh-CN", {
    timeZone: "Asia/Shanghai",
    hour12: false,
  });
}
