import React from "react";

const EVENT = "requirements:changed";

export function notifyRequirementsChanged() {
  window.dispatchEvent(new Event(EVENT));
}

export function useRequirementsChanged(handler: () => void) {
  React.useEffect(() => {
    window.addEventListener(EVENT, handler);
    return () => window.removeEventListener(EVENT, handler);
  }, [handler]);
}
