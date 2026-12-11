"use client";

import { useEffect, useRef, useState } from "react";

import { api, jobEventsUrl } from "./api";
import type { JobEventPublic } from "./types";

// 终态事件名（不是任务状态名——旧版把状态名装进来导致关流判断永远不触发）
const TERMINAL_EVENTS = new Set(["job_done", "job_failed", "job_cancelled"]);

const EVENT_NAMES = [
  "job_started",
  "chapter_started",
  "chunk_started",
  "chunk_attempt",
  "chapter_done",
  "stage_started",
  "job_done",
  "job_failed",
  "job_cancelled",
];

export interface JobEventsState {
  events: JobEventPublic[];
  /** SSE 通道是否在线（不证明数据在流——判断实时性看 lastDataAt） */
  sseConnected: boolean;
  /** 历史轮询是否在跑（兜底通道常开，终态追平后停） */
  polling: boolean;
  /** 已收到终态事件并关流（显示「已结束」而非「未连接」） */
  closed: boolean;
  /** 最近一次成功拿到新数据的时间戳（null = 还没有任何数据） */
  lastDataAt: number | null;
}

/**
 * 订阅单本书任务的事件流：SSE 与历史轮询双通道常开。
 *
 * - 挂载先拉一次历史（after=0）立即渲染，再进入增量；
 * - SSE 断线以 ?after={lastSeq} 手动重连补发（服务端按 seq 回放）；
 * - 轮询每 3 秒带 after=lastSeq 拉增量（普通 JSON，经 rewrites 无缓冲问题），
 *   是传输层出问题时的兜底——任何一层挂了界面最多晚 3 秒；
 * - 两路都走 accept() 按 seq 单调递增去重合并；
 * - 终态事件到达且历史追平（after 返回空）后停轮询、关 SSE。
 */
export function useJobEvents(jobId: string | null, enabled = true): JobEventsState {
  const [events, setEvents] = useState<JobEventPublic[]>([]);
  const [sseConnected, setSseConnected] = useState(false);
  const [polling, setPolling] = useState(false);
  const [closed, setClosed] = useState(false);
  const [lastDataAt, setLastDataAt] = useState<number | null>(null);
  const lastSeqRef = useRef(0);

  useEffect(() => {
    setEvents([]);
    setSseConnected(false);
    setPolling(false);
    setClosed(false);
    setLastDataAt(null);
    lastSeqRef.current = 0;
    if (!jobId || !enabled) {
      return;
    }

    let disposed = false;
    let source: EventSource | null = null;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let pollTimer: ReturnType<typeof setInterval> | null = null;
    let terminalSeen = false;
    let stopped = false;

    const accept = (data: JobEventPublic): boolean => {
      if (data.seq <= lastSeqRef.current) return false;
      lastSeqRef.current = data.seq;
      setEvents((prev) => [...prev.slice(-499), data]);
      setLastDataAt(Date.now());
      if (TERMINAL_EVENTS.has(data.type)) terminalSeen = true;
      return true;
    };

    const stopAll = () => {
      stopped = true;
      source?.close();
      source = null;
      setSseConnected(false);
      if (pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
      setPolling(false);
      setClosed(true);
    };

    const pollOnce = async (): Promise<number> => {
      // 返回本轮拿到的事件条数；请求失败按 0 计并等待下轮
      try {
        const history = await api.jobEventHistory(jobId, lastSeqRef.current, 500);
        if (disposed || stopped) return 0;
        let n = 0;
        for (const evt of history.events) {
          if (accept(evt)) n += 1;
        }
        return n;
      } catch {
        return 0;
      }
    };

    const poll = async () => {
      if (disposed || stopped) return;
      const n = await pollOnce();
      // 终态已见且本轮没有新事件 = 已追平，收尾关流；否则继续轮询兜底
      if (!disposed && !stopped && terminalSeen && n === 0) {
        stopAll();
      }
    };

    const connect = () => {
      if (disposed || stopped) return;
      source = new EventSource(jobEventsUrl(jobId, lastSeqRef.current));
      source.onopen = () => {
        if (!disposed) setSseConnected(true);
      };
      source.onerror = () => {
        if (disposed) return;
        setSseConnected(false);
        source?.close();
        source = null;
        if (!stopped) retryTimer = setTimeout(connect, 3000);
      };
      const onEvent = (evt: MessageEvent) => {
        try {
          const data = JSON.parse(evt.data) as JobEventPublic;
          const accepted = accept(data);
          if (!accepted) return;
          if (terminalSeen && !stopped) {
            // 终态先手关 SSE 并再拉一轮历史确认追平（accept 后 seq 已最新，
            // 空返回即停轮询——poll() 的收尾分支负责）
            source?.close();
            source = null;
            setSseConnected(false);
            void poll();
          }
        } catch {
          // 心跳/坏帧忽略
        }
      };
      for (const name of EVENT_NAMES) {
        source.addEventListener(name, onEvent as EventListener);
      }
      source.onmessage = onEvent as (ev: MessageEvent) => void;
    };

    // 挂载先拉历史立即渲染，同时开 SSE 与 3 秒增量轮询
    void pollOnce();
    connect();
    pollTimer = setInterval(() => void poll(), 3000);
    setPolling(true);

    return () => {
      disposed = true;
      stopped = true;
      if (retryTimer) clearTimeout(retryTimer);
      if (pollTimer) clearInterval(pollTimer);
      source?.close();
      source = null;
    };
  }, [jobId, enabled]);

  return { events, sseConnected, polling, closed, lastDataAt };
}
