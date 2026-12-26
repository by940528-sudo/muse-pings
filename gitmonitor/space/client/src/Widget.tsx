// The widget: one glance at the shared GitHub REST pool — how much is
// left right now, its level, and (at medium/large) the recent trend of
// the remaining curve. Reads through the same getMonitorView action
// as the app (member pool, 8 cycles): the current remaining is
// 5000 − the last window's published total, the reset moment is that
// window's true reset epoch, and the trend is the last window's own
// segment points converted to remaining.

import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { widgetId } from "./spaceTarget";
import { Glance, WidgetFrame, useWidgetSize } from "./widget-kit";
import { api } from "./api";
import { POOL_LIMIT, formatClock, formatCountdownShort, levelOf } from "./quota";
import type { Tone } from "./widget-kit";

export function Widget() {
  const size = useWidgetSize();
  const compact = size === "small" || size === "watch" || size === "watch_round";
  // 与 App 同一查询键共享缓存；5 分钟自动 refetch、失败指数
  // 退避自动重试，有缓存时继续显缓存并在 caption 标陈旧。
  const data = useQuery({
    queryKey: ["monitor-view", 8, "b"],
    queryFn: () => api.getMonitorView({ cycles: 8, counter: "b" }),
    refetchInterval: 5 * 60_000,
    retry: 3,
    retryDelay: (attempt: number) => Math.min(30_000, 1000 * 2 ** attempt),
  });
  const view = data.data;
  const windows = view?.available ? view.windows : [];
  const lastWindow = windows.length ? windows[windows.length - 1] : undefined;

  let body: ReactNode;
  if (data.isPending) {
    body = <Glance label="REST 余量" value="–" caption="读取中" />;
  } else if (!view || !lastWindow) {
    body = <Glance label="REST 余量" value="–" caption="暂无余量记录" />;
  } else {
    const remaining = POOL_LIMIT - lastWindow.total;
    const info = levelOf(remaining);
    const tone: Tone = info.level === "ok" ? "ok" : info.level === "warn" ? "warn" : "alert";
    const resetTs = lastWindow.resetAt * 1000;
    const trend = lastWindow.segments
      .flatMap((run) => run.map(([, used]) => POOL_LIMIT - used))
      .slice(-24);
    const readingClock =
      view.lastReadingAt != null ? `${formatClock(view.lastReadingAt * 1000)} 采样` : null;
    // The small box fits one short line: at that size the caption is
    // just the reset clock time; larger sizes get the countdown too.
    const staleMark = data.error ? " · 陈旧重试中" : "";
    const caption =
      (compact
        ? `${formatClock(resetTs)} 重置`
        : readingClock
          ? `距重置 ${formatCountdownShort(resetTs - Date.now())} · ${readingClock}`
          : `距重置 ${formatCountdownShort(resetTs - Date.now())}`) + staleMark;
    body = (
      <Glance
        label="REST 余量"
        value={remaining}
        unit={`/ ${POOL_LIMIT}`}
        tone={tone}
        level={info.label}
        caption={caption}
        trend={trend}
      />
    );
  }

  return (
    <WidgetFrame>
      <div data-widget={widgetId ?? "default"} style={{ display: "contents" }}>
        {body}
      </div>
    </WidgetFrame>
  );
}
