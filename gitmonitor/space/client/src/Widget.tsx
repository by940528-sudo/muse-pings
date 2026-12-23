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
  const data = useQuery({
    queryKey: ["monitor-view", "members", 8, "actor"],
    queryFn: () => api.getMonitorView({ pool: "members", cycles: 8, dimension: "actor" }),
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
    const caption = compact
      ? `${formatClock(resetTs)} 重置`
      : readingClock
        ? `距重置 ${formatCountdownShort(resetTs - Date.now())} · ${readingClock}`
        : `距重置 ${formatCountdownShort(resetTs - Date.now())}`;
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
