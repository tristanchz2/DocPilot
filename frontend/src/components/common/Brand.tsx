import React from "react";

export function Brand() {
  return (
    <div className="brand">
      <span className="logo" aria-hidden="true">
        <svg viewBox="0 0 36 36">
          <circle cx="18" cy="8" r="6" />
          <circle cx="10" cy="23" r="6" />
          <circle cx="26" cy="23" r="6" />
          <path d="m15 13-3 5M21 13l3 5M16 23h4" />
        </svg>
      </span>
      <span>ExpertAgent</span>
    </div>
  );
}
