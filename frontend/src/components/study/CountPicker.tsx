import React from "react";
import { createPortal } from "react-dom";
import { CheckSvg, ChevronSvg } from "../common/Icons";

const PRESETS = [3, 5, 10];
export const MAX_COUNT = 20;
const MENU_WIDTH = 200;
const MENU_GAP = 6;
const VIEWPORT_MARGIN = 8;

export function CountPicker({
  value,
  onChange,
  disabled,
}: {
  value: number;
  onChange: (count: number) => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = React.useState(false);
  const [custom, setCustom] = React.useState("");
  const [position, setPosition] = React.useState({ top: 0, left: 0 });
  const trigger = React.useRef<HTMLButtonElement>(null);
  const menu = React.useRef<HTMLDivElement>(null);

  const place = React.useCallback(() => {
    const rect = trigger.current?.getBoundingClientRect();
    if (!rect) return;
    const height = menu.current?.offsetHeight ?? 0;
    const fitsBelow = rect.bottom + MENU_GAP + height <= window.innerHeight - VIEWPORT_MARGIN;
    const top = fitsBelow || rect.top - MENU_GAP - height < VIEWPORT_MARGIN ? rect.bottom + MENU_GAP : rect.top - MENU_GAP - height;
    const left = Math.max(VIEWPORT_MARGIN, Math.min(rect.left, window.innerWidth - MENU_WIDTH - VIEWPORT_MARGIN));
    setPosition({ top, left });
  }, []);

  React.useEffect(() => {
    if (!open) return;
    place();
    function closeOnOutside(event: MouseEvent) {
      const target = event.target as Node;
      if (!trigger.current?.contains(target) && !menu.current?.contains(target)) setOpen(false);
    }
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", closeOnOutside);
    document.addEventListener("keydown", closeOnEscape);
    document.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      document.removeEventListener("mousedown", closeOnOutside);
      document.removeEventListener("keydown", closeOnEscape);
      document.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [open, place]);

  function choose(count: number) {
    onChange(Math.min(MAX_COUNT, Math.max(1, Math.round(count))));
    setOpen(false);
    setCustom("");
  }

  function applyCustom() {
    const parsed = Number(custom);
    if (!custom.trim() || !Number.isFinite(parsed) || parsed < 1) return;
    choose(parsed);
  }

  return (
    <div className={`count-picker ${open ? "open" : ""}`}>
      <button
        ref={trigger}
        type="button"
        className="count-picker-btn"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`How many to generate: ${value}`}
        disabled={disabled}
        onClick={() => setOpen((current) => !current)}
      >
        {value}
        <ChevronSvg direction="down" />
      </button>
      {open &&
        createPortal(
          <div
            ref={menu}
            className="count-picker-menu"
            role="menu"
            aria-label="How many to generate"
            style={{ top: position.top, left: position.left, width: MENU_WIDTH }}
          >
            {PRESETS.map((preset) => (
              <button
                type="button"
                role="menuitemradio"
                key={preset}
                aria-checked={preset === value}
                className={preset === value ? "active" : ""}
                onClick={() => choose(preset)}
              >
                {preset}
                {preset === value && <CheckSvg />}
              </button>
            ))}
            <div className="count-picker-custom">
              <label htmlFor="count-picker-custom">Custom</label>
              <input
                id="count-picker-custom"
                type="number"
                inputMode="numeric"
                min={1}
                max={MAX_COUNT}
                placeholder={`1–${MAX_COUNT}`}
                value={custom}
                onChange={(event) => setCustom(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    applyCustom();
                  }
                }}
              />
              <button type="button" disabled={!custom.trim()} onClick={applyCustom}>
                Set
              </button>
              <small>Up to {MAX_COUNT} at a time</small>
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}
