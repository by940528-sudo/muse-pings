import { createContext, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { measureWidgetSize } from "./host";
import type { WidgetSize } from "./host";
export interface WidgetBox {
  width: number;
  height: number;
}
const SizeContext = createContext<WidgetSize>("small");
const BoxContext = createContext<WidgetBox>({ width: 168, height: 168 });
export function useWidgetSize(): WidgetSize {
  return useContext(SizeContext);
}
export function useWidgetBox(): WidgetBox {
  return useContext(BoxContext);
}
export function useWidgetHeight(): number {
  return useContext(BoxContext).height;
}
export function WidgetArea({ size, box, children }: { size: WidgetSize; box: WidgetBox; children: ReactNode }) {
  return (
    <SizeContext.Provider value={size}>
      <BoxContext.Provider value={box}>{children}</BoxContext.Provider>
    </SizeContext.Provider>
  );
}
export function WidgetFrame({
  surface = false,
  children,
}: {
  surface?: boolean;
  children: ReactNode;
}) {
  const [size, setSize] = useState<WidgetSize>(measureWidgetSize);
  const [box, setBox] = useState<WidgetBox>(() => ({ width: window.innerWidth, height: window.innerHeight }));
  useEffect(() => {
    const update = (): void => {
      setSize(measureWidgetSize());
      setBox({ width: window.innerWidth, height: window.innerHeight });
    };
    window.addEventListener("resize", update);
    return () => window.removeEventListener("resize", update);
  }, []);
  return (
    <WidgetArea size={size} box={box}>
      <div
        className="widget-frame"
        data-widget-frame=""
        data-widget-size={size}
        data-widget-surface={surface || undefined}
      >
        {children}
      </div>
    </WidgetArea>
  );
}
