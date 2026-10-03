import React from "react";
import type { User } from "../../types";
import { apiRequest } from "../../api/client";
import { Brand } from "../common/Brand";
import { FieldIcon } from "../common/Icons";

export function Onboarding({ onDone }: { onDone: (user: User) => void }) {
  const [nickname, setNickname] = React.useState("");
  const [error, setError] = React.useState("");
  const [saving, setSaving] = React.useState(false);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!nickname.trim()) return;
    setError("");
    setSaving(true);
    try {
      onDone(
        await apiRequest<User>("/api/auth/me", {
          method: "PATCH",
          body: JSON.stringify({ username: nickname.trim() }),
        })
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to save your nickname.");
      setSaving(false);
    }
  }

  return (
    <main className="action-page">
      <section className="action-card">
        <Brand />
        <p className="welcome">ONE LAST STEP</p>
        <h2>What should we call you?</h2>
        <p className="action-message">
          This nickname appears across your workspace. You can change it any time from your profile.
        </p>
        <form onSubmit={handleSubmit}>
          <label htmlFor="onboarding-nickname">Nickname</label>
          <div className="input-wrap">
            <FieldIcon type="user" />
            <input
              id="onboarding-nickname"
              value={nickname}
              onChange={(event) => setNickname(event.target.value)}
              maxLength={60}
              placeholder="Your name or a nickname"
              autoFocus
              required
            />
          </div>
          <button
            className="submit-button action-button"
            type="submit"
            disabled={saving || !nickname.trim()}
          >
            {saving ? "Saving..." : "Continue"}
            <span aria-hidden="true">{saving ? "" : "\u2192"}</span>
          </button>
          {error && (
            <p className="form-message error-message" role="alert">
              {error}
            </p>
          )}
        </form>
      </section>
    </main>
  );
}
