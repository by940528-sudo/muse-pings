export type WidgetSize = "small" | "medium" | "large" | "watch" | "watch_round";
const params = new URLSearchParams(window.location.hash.slice(1));
export function measureWidgetSize(): WidgetSize {
  const requested = params.get("hatch_size");
  if (requested === "watch" || requested === "watch_round") return requested;
  const width = window.innerWidth;
  const height = window.innerHeight;
  if (width <= 0 || height <= 0) {
    return requested === "medium" || requested === "large" ? requested : "small";
  }
  if (width < 250) return "small";
  return height / width < 0.7 ? "medium" : "large";
}
if (params.get("hatch_view") === "widget") {
  const scheme = params.get("hatch_theme");
  if (scheme === "light" || scheme === "dark") document.documentElement.dataset.hatchColorScheme = scheme;
}
