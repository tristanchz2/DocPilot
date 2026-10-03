import React from "react";

/**
 * Reusable hook to listen for Escape key press and invoke a handler.
 * Automatically cleans up the event listener on unmount or when active becomes false.
 */
export function useEscapeKey(handler: () => void, active = true) {
  React.useEffect(() => {
    if (!active) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        handler();
      }
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [handler, active]);
}
