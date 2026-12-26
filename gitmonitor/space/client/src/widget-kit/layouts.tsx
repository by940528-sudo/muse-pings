import { createContext, useContext, useLayoutEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Bar, Bars, formatNumber, Glyph, Media, Note, Pill, Ring, Rows, Sparkline, Tag, Value } from "./primitives";
import type { BarPoint, ListItem, Tone, ValueFormat, WidgetIcon } from "./primitives";
import { useWidgetBox, useWidgetHeight, useWidgetSize, WidgetArea } from "./WidgetFrame";
import type { WidgetBox } from "./WidgetFrame";
import type { WidgetSize } from "./host";
function isCompact(size: WidgetSize): boolean {
  return size === "small" || size === "watch" || size === "watch_round";
}
const PhotoTitleContext = createContext<string | null>(null);
function sameName(a: string, b: string): boolean {
  return a.trim().toLowerCase() === b.trim().toLowerCase();
}
function useShownTitle(title: string | undefined): string | undefined {
  const photoTitle = useContext(PhotoTitleContext);
  return title && photoTitle && sameName(title, photoTitle) ? undefined : title;
}
function Heading({ icon, label, tag }: { icon?: WidgetIcon; label?: string; tag?: ReactNode }) {
  if (!label && !tag) return null;
  return (
    <div className="widget-row" style={{ justifyContent: "space-between", gap: "var(--widget-gap)" }}>
      <div className="widget-row" style={{ minWidth: 0 }}>
        {icon ? <Glyph icon={icon} /> : null}
        {label ? <span className="widget-title widget-truncate">{label}</span> : null}
      </div>
      {tag ? (typeof tag === "string" ? <Tag>{tag}</Tag> : tag) : null}
    </div>
  );
}
interface SecondThing {
  rows?: readonly ListItem[];
  bars?: readonly BarPoint[];
  threshold?: number;
  trend?: readonly number[];
  children?: ReactNode;
}
function secondThing({ rows, bars, threshold, trend, children }: SecondThing, compact: boolean): ReactNode | null {
  if (children !== undefined && children !== null && children !== false) return children;
  if (rows && rows.length > 0) return <Rows items={rows} compact={compact} />;
  if (bars && bars.length > 0) return <Bars points={bars} threshold={threshold} />;
  if (trend && trend.length > 1) return <Sparkline points={trend} />;
  return null;
}
function summaryClass(size: WidgetSize, detail: ReactNode | null): string {
  return size === "large" && detail !== null ? "widget-column widget-text" : "widget-column widget-fill widget-text";
}
export function Glance({
  label: given,
  value,
  unit,
  format,
  tone,
  level,
  tag,
  caption,
  note,
  noteLead,
  noteIcon,
  icon,
  action,
  ...second
}: SecondThing & {
  label?: string;
  value: string | number;
  unit?: string;
  format?: ValueFormat;
  tone?: Tone;
  level?: string;
  tag?: ReactNode;
  caption?: ReactNode;
  note?: ReactNode;
  noteLead?: ReactNode;
  noteIcon?: WidgetIcon;
  icon?: WidgetIcon;
  action?: ReactNode;
}) {
  const label = useShownTitle(given);
  const size = useWidgetSize();
  const box = useWidgetBox();
  const compact = isCompact(size);
  const detail = compact ? null : secondThing(second, size === "medium");
  const large = size === "large";
  const pill = level ? <Pill tone={tone}>{level}</Pill> : null;
  const number = (
    <Value unit={unit} format={format} tone={tone} large={large && box.height >= 300} compact={compact}>
      {value}
    </Value>
  );
  const alone = detail === null;
  const justify = alone ? (large ? "flex-start" : "center") : label || tag || large ? "space-between" : "center";
  const summary = (
    <div
      className={summaryClass(size, detail)}
      style={{ justifyContent: justify, gap: large || alone ? "var(--widget-gap)" : undefined }}
    >
      <Heading icon={icon} label={compact && tag ? undefined : label} tag={size === "watch_round" ? undefined : tag} />
      <div className="widget-column" style={{ gap: 2 }}>
        {large && pill ? (
          <div className="widget-row" style={{ justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
            <div style={{ minWidth: 0 }}>{number}</div>
            {pill}
          </div>
        ) : (
          number
        )}
        {!large && pill ? <div style={{ marginTop: 2 }}>{pill}</div> : null}
        {caption ? <div className="widget-subtitle widget-truncate">{caption}</div> : null}
      </div>
    </div>
  );
  const why =
    large && (note || noteLead) ? (
      <Note icon={noteIcon} lead={noteLead}>
        {note}
      </Note>
    ) : null;
  const buttons = action && size !== "watch_round" ? <div style={{ flex: "none" }}>{action}</div> : null;
  if (detail === null) {
    return (
      <>
        {summary}
        {why}
        {buttons}
      </>
    );
  }
  if (size === "medium") {
    return (
      <>
        <div className="widget-split">
          {summary}
          <div className="widget-column" style={{ justifyContent: "flex-end" }}>
            {detail}
          </div>
        </div>
        {buttons}
      </>
    );
  }
  return (
    <>
      <div className="widget-column" style={{ flex: "none" }}>
        {summary}
      </div>
      <div className="widget-column widget-fill" style={{ justifyContent: "flex-end" }}>
        {detail}
      </div>
      {why}
      {buttons}
    </>
  );
}
function ringRole(text: string, compact: boolean): string {
  if (compact) return text.length <= 5 ? "widget-stat" : "widget-prompt";
  return text.length <= 5 ? "widget-value" : text.length <= 8 ? "widget-stat" : "widget-prompt";
}
export function Progress({
  label: title,
  value,
  goal,
  unit,
  format,
  caption,
  icon,
  action,
  ...second
}: SecondThing & {
  label: string;
  value: number;
  goal: number;
  unit?: string;
  format?: ValueFormat;
  caption?: ReactNode;
  icon?: WidgetIcon;
  action?: ReactNode;
}) {
  const label = useShownTitle(title);
  const size = useWidgetSize();
  const compact = isCompact(size);
  const fraction = goal > 0 ? value / goal : 0;
  const exact = formatNumber(value, format);
  const shown =
    compact && exact.length > 6 && !Number.isInteger(value)
      ? formatNumber(Math.round(value), { ...format, minimumFractionDigits: 0, maximumFractionDigits: 0 })
      : exact;
  const ring = (
    <Ring value={fraction} thickness={compact ? 11 : 10}>
      <span className={ringRole(shown, compact)}>{shown}</span>
      <span className="widget-caption">
        / {formatNumber(goal, format)}
        {unit ? ` ${unit}` : ""}
      </span>
    </Ring>
  );
  if (compact) {
    return (
      <div className="widget-column widget-fill" style={{ alignItems: "center", gap: 6 }}>
        <div className="widget-fill" style={{ display: "flex", justifyContent: "center", width: "100%" }}>
          {ring}
        </div>
        {label ? (
          <span className="widget-subtitle widget-truncate widget-text" style={{ maxWidth: "100%" }}>
            {label}
          </span>
        ) : null}
      </div>
    );
  }
  const row = (
    <div
      className="widget-split"
      style={{ alignItems: "center", flex: size === "large" ? "none" : undefined, height: size === "large" ? 144 : undefined }}
    >
      <div style={{ display: "flex", flex: "none", height: "100%", aspectRatio: "1" }}>{ring}</div>
      <div className="widget-column widget-text" style={{ justifyContent: "center", gap: 6 }}>
        <Heading icon={icon} label={label} />
        {caption ? <div className="widget-body widget-clamp-2">{caption}</div> : null}
        <Bar value={fraction} />
        {action ? <div style={{ marginTop: 4 }}>{action}</div> : null}
      </div>
    </div>
  );
  if (size === "medium") return row;
  const detail = secondThing(second, false);
  if (detail === null) {
    return (
      <div className="widget-fill" style={{ display: "flex", alignItems: "center" }}>
        {row}
      </div>
    );
  }
  return (
    <>
      {row}
      <div className="widget-column widget-fill" style={{ justifyContent: "flex-end" }}>
        {detail}
      </div>
    </>
  );
}
function listRoom(size: WidgetSize, height: number): number {
  if (size === "watch_round") return 2;
  const row = isCompact(size) ? 29 : 31;
  return Math.max(1, Math.floor((height - 28 - 44) / row));
}
export function List({
  title: given,
  icon,
  tag,
  items,
  empty,
  action,
}: {
  title: string;
  icon?: WidgetIcon;
  tag?: ReactNode;
  items: readonly ListItem[];
  empty: string;
  action?: ReactNode;
}) {
  const title = useShownTitle(given);
  const size = useWidgetSize();
  const room = listRoom(size, useWidgetHeight());
  const shown = items.length > room ? items.slice(0, room - 1) : items;
  const more = items.length - shown.length;
  return (
    <>
      <div
        className={`widget-row ${action ? "widget-text-start" : "widget-text"}`}
        style={{ justifyContent: "space-between", gap: "var(--widget-gap)", minHeight: action ? "calc(var(--widget-space) * 10)" : undefined }}
      >
        <div style={{ minWidth: 0, flex: "1 1 0" }}>
          <Heading icon={icon} label={title} tag={tag} />
        </div>
        {action}
      </div>
      {items.length === 0 ? (
        <div className="widget-note widget-dim widget-fill widget-text" style={{ display: "flex", alignItems: "center" }}>
          {empty}
        </div>
      ) : (
        <ul className="widget-list widget-text">
          {shown.map((item) => (
            <li key={item.id} className="widget-list-row" data-done={item.done === true}>
              <span className="widget-list-mark" aria-hidden="true" />
              <span className={`${isCompact(size) ? "widget-note" : "widget-body"} widget-list-title widget-truncate widget-fill`}>
                {item.title}
              </span>
              {item.detail && !isCompact(size) ? (
                <span className="widget-note widget-dim" style={{ flex: "none" }}>
                  {item.detail}
                </span>
              ) : null}
            </li>
          ))}
          {more > 0 ? <li className="widget-list-row widget-list-more widget-caption">+{more}</li> : null}
        </ul>
      )}
    </>
  );
}
export function Status({
  label: title,
  state,
  since,
  icon,
  tag,
  tone,
  detail,
  action,
  ...second
}: SecondThing & {
  label: string;
  state: string;
  since?: ReactNode;
  icon?: WidgetIcon;
  tag?: ReactNode;
  tone?: Tone;
  detail?: ReactNode;
  action?: ReactNode;
}) {
  const label = useShownTitle(title);
  const size = useWidgetSize();
  const more = isCompact(size)
    ? null
    : (secondThing(second, size === "medium") ??
      (detail ? (
        <div className={`widget-body widget-text ${size === "medium" ? "widget-clamp-4" : ""}`}>{detail}</div>
      ) : null));
  const summary = (
    <div className={summaryClass(size, more)} style={{ justifyContent: "space-between", gap: size === "large" ? 8 : undefined }}>
      <Heading icon={icon} label={label} tag={tag} />
      <div className="widget-column" style={{ gap: 2 }}>
        <span
          className={`${state.length > (size === "watch_round" ? 5 : 10) ? "widget-stat" : "widget-value"} widget-truncate widget-toned`}
          data-tone={tone}
        >
          {state}
        </span>
        {since ? <span className="widget-subtitle widget-truncate">{since}</span> : null}
      </div>
    </div>
  );
  const buttons = action ? <div style={{ flex: "none" }}>{action}</div> : null;
  if (more === null) {
    return (
      <>
        {summary}
        {buttons}
      </>
    );
  }
  if (size === "medium") {
    return (
      <>
        <div className="widget-split">
          {summary}
          <div className="widget-column" style={{ justifyContent: "flex-end" }}>
            {more}
          </div>
        </div>
        {buttons}
      </>
    );
  }
  return (
    <>
      <div className="widget-column" style={{ flex: "none" }}>
        {summary}
      </div>
      <div className="widget-column widget-fill">{more}</div>
      {buttons}
    </>
  );
}
export interface WidgetPhoto {
  src?: string | null;
  alt: string;
  title?: string;
  subtitle?: ReactNode;
}
export function Prompt({
  photo,
  tag,
  message,
  note,
  actions,
}: {
  photo?: WidgetPhoto;
  tag?: ReactNode;
  message: ReactNode;
  note?: ReactNode;
  actions?: ReactNode;
}) {
  const size = useWidgetSize();
  const box = useWidgetBox();
  const compact = isCompact(size);
  const tall = size === "medium" && box.height >= 220;
  const roomy = !photo && (size === "large" || tall);
  const text = (grow: boolean) => (
    <div
      className={`widget-column widget-text ${grow ? "widget-fill" : ""}`}
      style={{ gap: 4, justifyContent: roomy ? "center" : "flex-start", flex: grow ? undefined : "none" }}
    >
      {tag && !(size === "medium" && !tall && photo) ? (
        <div>{typeof tag === "string" ? <Tag>{tag}</Tag> : tag}</div>
      ) : null}
      <span
        className={`${roomy ? "widget-stat" : compact || (size === "medium" && !tall) ? "widget-message" : "widget-prompt"} widget-clamp-3`}
      >
        {message}
      </span>
      {note && !compact && (size === "large" || tall) ? <span className="widget-note widget-dim widget-clamp-2">{note}</span> : null}
    </div>
  );
  const buttons = actions ? <div style={{ flex: "none" }}>{actions}</div> : null;
  if (compact || !photo) {
    return (
      <>
        {text(true)}
        {buttons}
      </>
    );
  }
  if (size === "medium") {
    if (tall) {
      return (
        <div className="widget-split">
          <Media {...photo} style={{ flex: "1 1 0", height: "100%" }} />
          <div className="widget-column" style={{ gap: "var(--widget-margin)" }}>
            {text(true)}
            {buttons}
          </div>
        </div>
      );
    }
    return (
      <>
        <div className="widget-split">
          <Media {...photo} title={undefined} subtitle={undefined} style={{ flex: "none", height: "100%", aspectRatio: "1" }} />
          {text(true)}
        </div>
        {buttons}
      </>
    );
  }
  return (
    <>
      <Media {...photo} large style={{ flex: "1 1 0", minHeight: 72 }} />
      {text(false)}
      {buttons}
    </>
  );
}
export interface GalleryItem {
  src?: string | null;
  alt: string;
  caption?: string;
}
export function Gallery({
  title: given,
  tag,
  items,
}: {
  title: string;
  tag?: ReactNode;
  items: readonly GalleryItem[];
}) {
  const title = useShownTitle(given);
  const size = useWidgetSize();
  const shown = items.slice(0, isCompact(size) ? 2 : 4);
  const captions = !isCompact(size) && shown.some((item) => item.caption);
  const grid = size === "large" && shown.length > 2;
  return (
    <>
      <div className="widget-text">
        <Heading label={title} tag={isCompact(size) ? undefined : tag} />
      </div>
      <div
        className="widget-fill"
        style={{
          display: "grid",
          gap: 8,
          gridTemplateColumns: `repeat(${grid ? 2 : shown.length}, minmax(0, 1fr))`,
          gridAutoRows: "minmax(0, 1fr)",
        }}
      >
        {shown.map((item, index) => (
          <div key={index} className="widget-column" style={{ gap: 4 }}>
            <Media src={item.src} alt={item.alt} corner="small" style={{ flex: "1 1 0", minHeight: 0 }} />
            {captions ? <span className="widget-caption widget-truncate">{item.caption ?? ""}</span> : null}
          </div>
        ))}
      </div>
    </>
  );
}
function fullShare(size: WidgetSize): number {
  if (size === "small") return 0.56;
  return size === "large" ? 0.4 : 0.6;
}
function detailSize(box: WidgetBox): WidgetSize {
  if (box.width < 250) return "small";
  return box.height < 160 ? "medium" : "large";
}
export function PhotoWithDetail({
  photo,
  bleed,
  children,
}: {
  photo: WidgetPhoto;
  bleed?: "side" | "full";
  children: ReactNode;
}) {
  const size = useWidgetSize();
  const outer = useWidgetBox();
  const region = useRef<HTMLDivElement>(null);
  const margin = 12;
  const marginsY = 28;
  const beside = size === "medium";
  const full = bleed === "full" && Boolean(photo.src) && !(size === "watch" || size === "watch_round");
  const side = bleed === "side";
  const [inner, setInner] = useState<WidgetBox>(() => {
    const height = outer.height - marginsY;
    if (full) return { width: outer.width - margin * 2, height: Math.round(height * fullShare(size)) };
    const photoWidth = side ? Math.round(outer.height * 0.8) - margin : Math.round(height * 0.8);
    return beside
      ? { width: outer.width - margin * 2 - photoWidth - 12, height }
      : { width: outer.width - margin * 2, height: Math.round(height * 0.58) - 8 };
  });
  useLayoutEffect(() => {
    const element = region.current;
    if (!element) return;
    const measure = (): void => {
      const next = { width: element.clientWidth, height: element.clientHeight };
      setInner((current) => (current.width === next.width && current.height === next.height ? current : next));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [size, full]);
  if (isCompact(size) && !full) return <>{children}</>;
  const box = { width: inner.width + margin * 2, height: inner.height + marginsY };
  const shownTitle = photo.title && photo.src ? photo.title : null;
  const detail = (
    <div ref={region} className="widget-column widget-fill" style={{ gap: "var(--widget-gap)" }}>
      <WidgetArea size={detailSize(box)} box={box}>
        <PhotoTitleContext.Provider value={shownTitle}>{children}</PhotoTitleContext.Provider>
      </WidgetArea>
    </div>
  );
  if (full) {
    return (
      <>
        <Media {...photo} title={undefined} subtitle={undefined} bleed="full" />
        <div className="widget-over-photo">
          {photo.title ? (
            <div className="widget-column widget-text" style={{ gap: 1, minWidth: 0 }}>
              <span className="widget-title widget-truncate">{photo.title}</span>
              {photo.subtitle && size !== "small" ? (
                <span className="widget-note widget-dim widget-truncate">{photo.subtitle}</span>
              ) : null}
            </div>
          ) : null}
          <div
            ref={region}
            className="widget-column"
            style={{ gap: "var(--widget-gap)", marginTop: "auto", height: `${fullShare(size) * 100}%`, flex: "none" }}
          >
            <WidgetArea size={detailSize(box)} box={box}>
              <PhotoTitleContext.Provider value={photo.title ?? null}>{children}</PhotoTitleContext.Provider>
            </WidgetArea>
          </div>
        </div>
      </>
    );
  }
  if (beside) {
    return (
      <div className="widget-split" data-bleed={side ? "side" : undefined}>
        <Media
          {...photo}
          bleed={side ? "start" : undefined}
          style={{ flex: "none", height: side ? undefined : "100%", aspectRatio: "4 / 5" }}
        />
        {detail}
      </div>
    );
  }
  return (
    <>
      <Media {...photo} large bleed={side ? "top" : undefined} style={{ height: side ? "calc(42% + 12px)" : "42%" }} />
      {detail}
    </>
  );
}
