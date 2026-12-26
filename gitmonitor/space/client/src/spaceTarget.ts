export type SpaceTarget = "tv" | "charm";
export type SpaceView = "app" | "widget";
export type WidgetSize = "small" | "medium" | "large" | "watch" | "watch_round";
const WIDGET_SIZES: readonly WidgetSize[] = ["small", "medium", "large", "watch", "watch_round"];
const params = new URLSearchParams(window.location.hash.slice(1));
const SPACE_TARGETS: readonly SpaceTarget[] = ["tv", "charm"];
const hostTarget = params.get("hatch_target");
export const spaceTarget: SpaceTarget | null = SPACE_TARGETS.find((target) => target === hostTarget) ?? null;
export const spaceView: SpaceView = params.get("hatch_view") === "widget" ? "widget" : "app";
export const widgetId: string | null =
  spaceView === "widget" ? (params.get("hatch_widget") ?? "default") : null;
export const widgetInstance: string | null =
  spaceView === "widget" ? params.get("hatch_instance") : null;
export const widgetSize: WidgetSize | null =
  spaceView === "widget"
    ? (WIDGET_SIZES.find((size) => size === params.get("hatch_size")) ?? "small")
    : null;
const root = document.documentElement;
if (spaceTarget) root.dataset.hatchTarget = spaceTarget;
root.dataset.hatchView = spaceView;
if (widgetId) root.dataset.hatchWidget = widgetId;
if (widgetSize) root.dataset.hatchSize = widgetSize;
if (spaceView === "widget") {
  const style = document.createElement("style");
  style.id = "hatch-widget-background";
  style.textContent =
    'html[data-hatch-view="widget"] { --bg: transparent; background: transparent; }\n' +
    'html[data-hatch-view="widget"] body { background: transparent; }';
  document.head.prepend(style);
}
