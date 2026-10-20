import React from "react";
import type { AskOptions, AskRequest } from "../types";
import { useEscapeKey } from "./useEscapeKey";

export function useAskDialog() {
  const [request, setRequest] = React.useState<AskRequest | null>(null);
  const [inputValue, setInputValue] = React.useState("");
  const [checked, setChecked] = React.useState<string[]>([]);
  const acceptButton = React.useRef<HTMLButtonElement>(null);
  const inputField = React.useRef<HTMLInputElement>(null);

  function ask(options: AskOptions) {
    setInputValue(options.input?.defaultValue ?? "");
    setChecked((options.checks ?? []).filter((check) => check.defaultChecked).map((check) => check.id));
    return new Promise<{ value: string; checked: string[] } | null>((resolve) =>
      setRequest({
        kicker: options.kicker ?? "CONFIRM",
        title: options.title,
        message: options.message ?? "",
        confirmLabel: options.confirmLabel ?? "Confirm",
        cancelLabel: options.cancelLabel ?? "Cancel",
        danger: options.danger ?? false,
        input: options.input ?? null,
        checks: options.checks ?? null,
        resolve,
      })
    );
  }

  function settle(answer: { value: string; checked: string[] } | null) {
    request?.resolve(answer);
    setRequest(null);
  }

  React.useEffect(() => {
    if (!request) return;
    (request.input ? inputField.current : acceptButton.current)?.focus();
  }, [request]);

  useEscapeKey(() => settle(null), Boolean(request));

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
            settle({ value: request.input ? inputValue : "", checked });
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
          {!!request.checks?.length && (
            <ul className="ask-checks">
              {request.checks.map((check) => (
                <li key={check.id}>
                  <label className="ask-check">
                    <input
                      type="checkbox"
                      checked={checked.includes(check.id)}
                      onChange={(event) =>
                        setChecked((current) =>
                          event.target.checked ? [...current, check.id] : current.filter((id) => id !== check.id)
                        )
                      }
                    />
                    <span>
                      <b>{check.label}</b>
                      {check.hint && <small>{check.hint}</small>}
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          )}
          <div className="ask-actions">
            <button type="button" className="ask-cancel" onClick={() => settle(null)}>
              {request.cancelLabel}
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
    confirm: (options: AskOptions) => ask(options).then((answer) => answer !== null),
    promptFor: (options: AskOptions & { input: { label: string; defaultValue: string } }) =>
      ask(options).then((answer) => (answer ? answer.value : null)),
    askChoices: (options: AskOptions & { checks: AskOptions["checks"] }) =>
      ask(options).then((answer) => (answer ? answer.checked : null)),
    dialog,
  };
}
