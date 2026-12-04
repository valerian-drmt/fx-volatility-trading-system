import type { JSX } from "react";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { useAuthStore } from "../../store/authStore";

/**
 * Minimal single-trader login. Posts credentials → backend sets the httpOnly
 * cookie → write endpoints unlock. Closes itself on success.
 */
export function LoginModal({ onClose }: { onClose: () => void }): JSX.Element {
  const login = useAuthStore((s) => s.login);
  const error = useAuthStore((s) => s.error);
  const [username, setUsername] = useState("trader");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const passwordRef = useRef<HTMLInputElement>(null);
  const dialogRef = useRef<HTMLFormElement>(null);

  // Dialog behaviour (#349): focus lands on the password (the user is
  // prefilled), Escape closes, focus returns to whatever opened the dialog.
  // Tab and Shift+Tab wrap inside the dialog: the page behind is still in
  // the document, and without this Tab walked out into it (audit 09, FE-15).
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    passwordRef.current?.focus();
    const onKey = (e: KeyboardEvent): void => {
      if (e.key === "Escape") onClose();
      if (e.key !== "Tab") return;
      const items = Array.from(
        dialogRef.current?.querySelectorAll<HTMLElement>("input, button, select, textarea, a[href]") ?? [],
      ).filter((el) => !el.hasAttribute("disabled"));
      const first = items[0];
      const last = items[items.length - 1];
      if (!first || !last) return;
      const active = document.activeElement;
      const inside = dialogRef.current?.contains(active) ?? false;
      if (e.shiftKey && (active === first || !inside)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (active === last || !inside)) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      opener?.focus?.();
    };
  }, [onClose]);

  const submit = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    setBusy(true);
    const ok = await login(username, password);
    setBusy(false);
    if (ok) onClose();
  };

  return (
    <div className="auth-overlay" data-testid="login-overlay" onClick={onClose}>
      <form
        ref={dialogRef}
        className="auth-modal"
        data-testid="login-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="login-title"
        onClick={(e) => e.stopPropagation()}
        onSubmit={submit}
      >
        <h2 id="login-title">Sign in</h2>
        <p className="auth-sub">Write access (orders, config). Reads stay open.</p>
        <label>
          <span>User</span>
          <input
            name="username"
            autoComplete="username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </label>
        <label>
          <span>Password</span>
          <input
            name="password"
            type="password"
            ref={passwordRef}
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {error && (
          <div className="auth-error" role="alert">
            {error}
          </div>
        )}
        <div className="auth-actions">
          <button type="button" className="btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn-primary" disabled={busy}>
            {busy ? "…" : "Sign in"}
          </button>
        </div>
      </form>
    </div>
  );
}
