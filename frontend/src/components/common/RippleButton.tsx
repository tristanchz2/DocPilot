import React from "react";
import type { Ripple } from "../../types";

export function RippleButton({ children, ...props }: React.ComponentProps<"button">) {
  const [ripples, setRipples] = React.useState<Ripple[]>([]);
  const nextRippleId = React.useRef(0);

  function spawnRipple(event: React.PointerEvent<HTMLButtonElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    setRipples((current) => [
      ...current,
      {
        id: nextRippleId.current++,
        x: event.clientX - bounds.left,
        y: event.clientY - bounds.top,
        size: Math.max(bounds.width, bounds.height) * 2,
      },
    ]);
    props.onPointerDown?.(event);
  }

  return (
    <button {...props} onPointerDown={spawnRipple}>
      {children}
      {ripples.map((ripple) => (
        <span
          key={ripple.id}
          className="ripple"
          aria-hidden="true"
          style={{
            left: ripple.x,
            top: ripple.y,
            width: ripple.size,
            height: ripple.size,
          }}
          onAnimationEnd={() =>
            setRipples((current) => current.filter((item) => item.id !== ripple.id))
          }
        />
      ))}
    </button>
  );
}
