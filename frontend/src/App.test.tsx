import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import App from "./App";

const mockFetch = vi.fn<typeof fetch>();

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

async function submitLogin() {
  fireEvent.change(screen.getByLabelText("Username"), {
    target: { value: "test-admin" },
  });

  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "Test-Password-123!" },
  });

  await act(async () => {
    fireEvent.click(screen.getByRole("button", {
      name: /sign in to workspace/i,
    }));
  });
}

beforeEach(() => {
  mockFetch.mockReset();
  vi.stubGlobal("fetch", mockFetch);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Authentication", () => {
  it("logs in successfully and keeps the token out of browser storage", async () => {
    mockFetch
      .mockResolvedValueOnce(
        jsonResponse({
          access_token: "test-access-token",
          token_type: "bearer",
          expires_in: 900,
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse([
          { id: 1, name: "Primary Portfolio", currency: "USD" },
          { id: 2, name: "Secondary Portfolio", currency: "USD" },
        ]),
      );

    const localStorageSpy = vi.spyOn(Storage.prototype, "setItem");

    render(<App />);
    await submitLogin();

    expect(await screen.findByText("Trading overview")).toBeTruthy();
    expect(screen.getByText("SESSION ACTIVE")).toBeTruthy();
    expect(screen.getByText("2", { selector: "strong" })).toBeTruthy();

    expect(mockFetch).toHaveBeenCalledTimes(2);

    const accountsRequest = mockFetch.mock.calls[1];
    const accountHeaders = new Headers(accountsRequest?.[1]?.headers);

    expect(accountHeaders.get("Authorization")).toBe(
      "Bearer test-access-token",
    );

    expect(localStorageSpy).not.toHaveBeenCalled();
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });

  it("rejects invalid credentials without creating a session", async () => {
    mockFetch.mockResolvedValueOnce(
      jsonResponse({ detail: "Invalid credentials" }, 401),
    );

    render(<App />);
    await submitLogin();

    expect(
       (await screen.findByRole("alert")).textContent,
    ).toContain("Invalid username or password.");

    expect(screen.getByText("Welcome back")).toBeTruthy();
    expect(screen.queryByText("SESSION ACTIVE")).toBeNull();
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  it("clears the authenticated session when signing out", async () => {
    mockFetch
      .mockResolvedValueOnce(
        jsonResponse({
          access_token: "test-access-token",
          token_type: "bearer",
          expires_in: 900,
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse([
          { id: 1, name: "Primary Portfolio", currency: "USD" },
        ]),
      );

    render(<App />);
    await submitLogin();

    expect(await screen.findByText("Trading overview")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));

    expect(await screen.findByText("Welcome back")).toBeTruthy();
    expect(screen.queryByText("SESSION ACTIVE")).toBeNull();
    expect(screen.queryByText("Trading overview")).toBeNull();
  });

  it("terminates the session when password change returns HTTP 401", async () => {
    mockFetch
      .mockResolvedValueOnce(
        jsonResponse({
          access_token: "test-access-token",
          token_type: "bearer",
          expires_in: 900,
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse([
          { id: 1, name: "Primary Portfolio", currency: "USD" },
        ]),
      )
      .mockResolvedValueOnce(
        jsonResponse({ detail: "Unauthorized" }, 401),
      );

    render(<App />);
    await submitLogin();

    expect(await screen.findByText("Trading overview")).toBeTruthy();

    fireEvent.click(
      screen.getByRole("button", { name: "Change password" }),
    );

    fireEvent.change(screen.getByLabelText("Current password"), {
      target: { value: "Current-Password-123!" },
    });

    fireEvent.change(screen.getByLabelText("New password"), {
      target: { value: "New-Strong-Password-456!" },
    });

    fireEvent.change(screen.getByLabelText("Confirm new password"), {
      target: { value: "New-Strong-Password-456!" },
    });

    fireEvent.click(
      screen.getByRole("button", { name: "Update password" }),
    );

    await waitFor(() => {
      expect(screen.queryByText("SESSION ACTIVE")).toBeNull();
      expect(screen.getByText("Welcome back")).toBeTruthy();
    });

    expect(screen.getByRole("alert").textContent).toContain(
      "Your session is no longer valid. Please sign in again.",
    );

    expect(mockFetch).toHaveBeenCalledTimes(3);
  });

  it("rejects malformed login responses without creating a session", async () => {
    mockFetch.mockResolvedValueOnce(
      jsonResponse({
        access_token: "",
        token_type: "bearer",
        expires_in: 900,
      }),
    );

    render(<App />);
    await submitLogin();

    const alert = await screen.findByRole("alert");

    expect(alert.textContent).toContain(
      "The authentication service returned an invalid response.",
    );

    expect(screen.queryByText("SESSION ACTIVE")).toBeNull();
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  it("expires automatically when the access token lifetime ends", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-11T03:00:00Z"));

    mockFetch
      .mockResolvedValueOnce(
        jsonResponse({
          access_token: "short-lived-test-token",
          token_type: "bearer",
          expires_in: 1,
        }),
      )
      .mockResolvedValueOnce(jsonResponse([]));

    render(<App />);
    await submitLogin();

    expect(screen.getByText("Trading overview")).toBeTruthy();
    expect(screen.getByText("SESSION ACTIVE")).toBeTruthy();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });

    expect(screen.queryByText("SESSION ACTIVE")).toBeNull();
    expect(screen.getByText("Welcome back")).toBeTruthy();

    expect(screen.getByRole("alert").textContent).toContain(
      "Your session has expired. Please sign in again.",
    );
  });});