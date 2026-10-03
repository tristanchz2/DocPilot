import React from "react";
import type { User } from "../../types";
import { apiRequest } from "../../api/client";
import { FieldIcon } from "../common/Icons";

export function ProfileDialog({
  user,
  onClose,
  onSaved,
}: {
  user: User;
  onClose: () => void;
  onSaved: (user: User) => void;
}) {
  const [nickname, setNickname] = React.useState(user.username);
  const [phone, setPhone] = React.useState(user.phone ?? "");
  const [birthday, setBirthday] = React.useState(user.birthday ?? "");
  const [error, setError] = React.useState("");
  const [saving, setSaving] = React.useState(false);

  React.useEffect(() => {
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSaving(true);
    try {
      onSaved(
        await apiRequest<User>("/api/auth/me", {
          method: "PATCH",
          body: JSON.stringify({
            username: nickname.trim(),
            phone: phone.trim() || null,
            birthday: birthday || null,
          }),
        })
      );
      onClose();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to save your profile.");
      setSaving(false);
    }
  }

  return (
    <div className="dialog-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="profile-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="profile-dialog-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <button className="dialog-close" onClick={onClose} aria-label="Close">
          {"\u00d7"}
        </button>
        <p className="dialog-kicker">YOUR PROFILE</p>
        <h2 id="profile-dialog-title">Profile</h2>
        <form onSubmit={handleSubmit}>
          <p className="profile-readonly">
            <span>Email</span>
            <strong>{user.email}</strong>
          </p>
          <label htmlFor="profile-nickname">Nickname</label>
          <div className="input-wrap">
            <FieldIcon type="user" />
            <input
              id="profile-nickname"
              value={nickname}
              onChange={(event) => setNickname(event.target.value)}
              maxLength={60}
              required
            />
          </div>
          <label className="field-label" htmlFor="profile-phone">
            Phone <i>optional</i>
          </label>
          <div className="input-wrap">
            <input
              id="profile-phone"
              className="bare-input"
              value={phone}
              onChange={(event) => setPhone(event.target.value)}
              maxLength={30}
              placeholder="+61 400 000 000"
            />
          </div>
          <label className="field-label" htmlFor="profile-birthday">
            Birthday <i>optional</i>
          </label>
          <div className="input-wrap">
            <input
              id="profile-birthday"
              className="bare-input"
              type="date"
              value={birthday}
              onChange={(event) => setBirthday(event.target.value)}
              max={new Date().toISOString().slice(0, 10)}
            />
          </div>
          <div className="ask-actions">
            <button type="button" className="ask-cancel" onClick={onClose}>
              Cancel
            </button>
            <button
              type="submit"
              className="ask-accept"
              disabled={saving || !nickname.trim()}
            >
              {saving ? "Saving..." : "Save changes"}
            </button>
          </div>
          {error && (
            <p className="form-message error-message" role="alert">
              {error}
            </p>
          )}
        </form>
      </section>
    </div>
  );
}
