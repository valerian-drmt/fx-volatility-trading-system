import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "../../../store/authStore";
import { LoginModal } from "../LoginModal";

afterEach(() => useAuthStore.setState({ authenticated: false, ready: false, error: null }));

describe("LoginModal", () => {
  it("submits credentials and closes on success", async () => {
    const onClose = vi.fn();
    render(<LoginModal onClose={onClose} />);
    fireEvent.change(screen.getByLabelText(/password/i), { target: { value: "pw" } });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(useAuthStore.getState().authenticated).toBe(true);
  });

  it("closes on backdrop click without authenticating", () => {
    const onClose = vi.fn();
    render(<LoginModal onClose={onClose} />);
    fireEvent.click(screen.getByTestId("login-overlay"));
    expect(onClose).toHaveBeenCalled();
    expect(useAuthStore.getState().authenticated).toBe(false);
  });

  it("is a labelled modal dialog that focuses the password and closes on Escape", () => {
    const onClose = vi.fn();
    render(<LoginModal onClose={onClose} />);
    const dialog = screen.getByRole("dialog", { name: /sign in/i });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(document.activeElement).toBe(screen.getByLabelText(/password/i));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalled();
  });
  it("keeps Tab inside the dialog (audit 09, FE-15)", () => {
    render(
      <>
        <button>behind</button>
        <LoginModal onClose={vi.fn()} />
      </>,
    );
    const dialog = screen.getByRole("dialog", { name: /sign in/i });
    const items = Array.from(dialog.querySelectorAll<HTMLElement>("input, button"));
    const first = items[0]!;
    const last = items[items.length - 1]!;
    last.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(first);
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(last);
    // Focus that escaped to the page behind is pulled back in.
    screen.getByRole("button", { name: "behind" }).focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(dialog.contains(document.activeElement)).toBe(true);
  });
});
