import React from "react";

export type Transform = { x: number; y: number; k: number };
type Drag = { x: number; y: number; startX: number; startY: number; moved: boolean };

export function usePanZoom(canvas: React.RefObject<HTMLDivElement | null>, min = 0.3, max = 2.5) {
  const [transform, setTransform] = React.useState<Transform>({ x: 0, y: 0, k: 1 });
  const drag = React.useRef<Drag | null>(null);

  const zoomAt = React.useCallback(
    (clientX: number, clientY: number, factor: number) => {
      const box = canvas.current?.getBoundingClientRect();
      if (!box) return;
      setTransform((current) => {
        const k = Math.min(max, Math.max(min, current.k * factor));
        const px = clientX - box.left;
        const py = clientY - box.top;
        return { x: px - (px - current.x) * (k / current.k), y: py - (py - current.y) * (k / current.k), k };
      });
    },
    [canvas, min, max]
  );

  React.useEffect(() => {
    const box = canvas.current;
    if (!box) return;
    function onWheel(event: WheelEvent) {
      event.preventDefault();
      zoomAt(event.clientX, event.clientY, Math.exp(-event.deltaY * 0.0015));
    }
    box.addEventListener("wheel", onWheel, { passive: false });
    return () => box.removeEventListener("wheel", onWheel);
  }, [canvas, zoomAt]);

  const zoomBy = React.useCallback(
    (factor: number) => {
      const box = canvas.current?.getBoundingClientRect();
      if (!box) return;
      zoomAt(box.left + box.width / 2, box.top + box.height / 2, factor);
    },
    [canvas, zoomAt]
  );

  const fitTo = React.useCallback(
    (width: number, height: number) => {
      const box = canvas.current;
      if (!box) return;
      const k = Math.min(1, (box.clientWidth - 32) / width, (box.clientHeight - 32) / height);
      const scale = Math.max(min, k || 1);
      setTransform({
        x: Math.max(16, (box.clientWidth - width * scale) / 2),
        y: Math.max(16, (box.clientHeight - height * scale) / 2),
        k: scale,
      });
    },
    [canvas, min]
  );

  function endDrag(event: React.PointerEvent<HTMLDivElement>) {
    drag.current = null;
    if (event.currentTarget.hasPointerCapture?.(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  }

  const handlers = {
    onPointerDown(event: React.PointerEvent<HTMLDivElement>) {
      if (event.button !== 0 || (event.target as HTMLElement).closest("button")) return;
      drag.current = { x: transform.x, y: transform.y, startX: event.clientX, startY: event.clientY, moved: false };
      event.currentTarget.setPointerCapture(event.pointerId);
    },
    onPointerMove(event: React.PointerEvent<HTMLDivElement>) {
      const state = drag.current;
      if (!state) return;
      const dx = event.clientX - state.startX;
      const dy = event.clientY - state.startY;
      if (Math.abs(dx) + Math.abs(dy) > 3) state.moved = true;
      setTransform((current) => ({ ...current, x: state.x + dx, y: state.y + dy }));
    },
    onPointerUp: endDrag,
    onPointerCancel: endDrag,
  };

  return { transform, setTransform, zoomAt, zoomBy, fitTo, dragging: drag.current !== null, handlers };
}
