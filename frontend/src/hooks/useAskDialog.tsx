import React from "react";
import type { AskOptions, AskRequest } from "../types";

export function useAskDialog() {
  const [request, setRequest] = React.useState<AskRequest | null>(null);
  const [inputValue, setInputValue] = React.useState("");
  const acceptButton = React.useRef<HTMLButtonElement>(null);
  const inputField = React.useRef<HTMLInputElement>(null);

  function ask(options: AskOptions) {
    setInputValue(options.input?.defaultValue ?? "");
    return new Promise<string | null>((resolve) =>
      setRequest({
        kicker: options.kicker ?? "CONFIRM",
        title: options.title,
        message: options.message ?? "",
        confirmLabel: options.confirmLabel ?? "Confirm",
        danger: options.danger ?? false,
        input: options.input ?? null,
        resolve,
      })
    );
  }

  function settle(value: string | null) {
    request?.resolve(value);
    setRequest(null);
  }

  React.useEffect(() => {
    if (!request) return;
    (request.input ? inputField.current : acceptButton.current)?.focus();
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        request?.resolve(null);
        setRequest(null);
      }
    }
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [request]);

  const dialog = request ? (
    <div className="dialog-backdrop" role="presentation" onMouseDown={() => settle(null)}>
      <section
        className="ask-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="ask-dialog-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <p className="dialog-kicker">{request.kicker}</p>
        <h2 id="ask-dialog-title">{request.title}</h2>
        {request.message && <p className="ask-message">{request.message}</p>}
        <form
          onSubmit={(event) => {
            event.preventDefault();
            settle(request.input ? inputValue : "");
          }}
        >
          {request.input && (
            <>
              <label className="ask-label" htmlFor="ask-dialog-input">
                {request.input.label}
              </label>
              <input
                id="ask-dialog-input"
                ref={inputField}
                value={inputValue}
                onChange={(event) => setInputValue(event.target.value)}
                maxLength={200}
              />
            </>
          )}
          <div className="ask-actions">
            <button type="button" className="ask-cancel" onClick={() => settle(null)}>
              Cancel
            </button>
            <button
              type="submit"
              ref={acceptButton}
              className={request.danger ? "ask-accept danger" : "ask-accept"}
            >
              {request.confirmLabel}
            </button>
          </div>
        </form>
      </section>
    </div>
  ) : null;

  return {
    confirm: (options: AskOptions) => ask(options).then((value) => value !== null),
    promptFor: (options: AskOptions & { input: { label: string; defaultValue: string } }) => ask(options),
    dialog,
  };
}
