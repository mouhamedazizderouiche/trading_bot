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
      name: /^sign in$/i,
    }));
  });
}

function mockDashboardResponses() {
  mockFetch
    .mockResolvedValueOnce(jsonResponse(null))
    .mockResolvedValueOnce(jsonResponse([]));
}
beforeEach(() => {
  mockFetch.mockReset();
  window.sessionStorage.removeItem("xau-trading-session-v1");


  vi.stubGlobal("fetch", mockFetch);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Authentication", () => {
  it("logs in successfully and stores the session only in sessionStorage", async () => {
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
          { id: 1, name: "Primary Portfolio", currency: "USD", created_at: "2026-11-13T12:00:00Z" },
          { id: 2, name: "Secondary Portfolio", currency: "USD", created_at: "2026-11-13T12:00:00Z" },
        ]),
      );

    mockDashboardResponses();



    render(<App />);
    await submitLogin();

    expect(await screen.findByText("Dashboard Overview")).toBeTruthy();
    expect(screen.getByText("SESSION ACTIVE")).toBeTruthy();
    expect(screen.getByText("2", { selector: "strong" })).toBeTruthy();

    expect(mockFetch).toHaveBeenCalledTimes(5);

    const accountsRequest = mockFetch.mock.calls[1];
    const accountHeaders = new Headers(accountsRequest?.[1]?.headers);

    expect(accountHeaders.get("Authorization")).toBe(
      "Bearer test-access-token",
    );

    expect(mockFetch.mock.calls[2]?.[0]).toContain("/market-data/sources");
    expect(mockFetch.mock.calls[3]?.[0]).toContain("/market-data/quotes/latest");

    expect(mockFetch.mock.calls[4]?.[0]).toBe("/api/v1/strategies");

    for (const request of mockFetch.mock.calls.slice(2, 5)) {
      const headers = new Headers(request[1]?.headers);
      expect(headers.get("Authorization")).toBe("Bearer test-access-token");
    }

    expect(localStorage.length).toBe(0);
    const storedSession = sessionStorage.getItem("xau-trading-session-v1");
    expect(storedSession).not.toBeNull();

    const parsedSession = JSON.parse(storedSession!);
    expect(parsedSession.accessToken).toBe("test-access-token");
    expect(Number.isFinite(parsedSession.expiresAt)).toBe(true);
    expect(parsedSession.expiresAt).toBeGreaterThan(Date.now());
  });

  it("rejects login when browser session storage is unavailable", async () => {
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
          { id: 1, name: "Primary Portfolio", currency: "USD", created_at: "2026-11-13T12:00:00Z" },
        ]),
      );

    const originalSetItem = Storage.prototype.setItem;

    vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (
      this: Storage,
      key: string,
      value: string,
    ): void {
      if (
        this === window.sessionStorage &&
        key === "xau-trading-session-v1"
      ) {
        throw new Error("Storage unavailable");
      }

      originalSetItem.call(this, key, value);
    });

    render(<App />);
    await submitLogin();

    expect(
      (await screen.findByRole("alert")).textContent,
    ).toContain("Unable to save your sign-in session");

    expect(screen.getByText("Sign in to your account")).toBeTruthy();
    expect(screen.queryByText("SESSION ACTIVE")).toBeNull();
    expect(sessionStorage.getItem("xau-trading-session-v1")).toBeNull();
    expect(mockFetch).toHaveBeenCalledTimes(2);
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

    expect(screen.getByText("Sign in to your account")).toBeTruthy();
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
          { id: 1, name: "Primary Portfolio", currency: "USD", created_at: "2026-11-13T12:00:00Z" },
        ]),
      );

    mockDashboardResponses();

    render(<App />);
    await submitLogin();

    expect(await screen.findByText("Dashboard Overview")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));

    expect(await screen.findByText("Sign in to your account")).toBeTruthy();
    expect(screen.queryByText("SESSION ACTIVE")).toBeNull();
    expect(screen.queryByText("Dashboard Overview")).toBeNull();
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
          { id: 1, name: "Primary Portfolio", currency: "USD", created_at: "2026-11-13T12:00:00Z" },
        ]),
      )
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(jsonResponse(null))
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(
        jsonResponse({ detail: "Unauthorized" }, 401),
      );

    render(<App />);
    await submitLogin();

    expect(await screen.findByText("Dashboard Overview")).toBeTruthy();

    fireEvent.click(screen.getByRole("link", { name: "Security" }));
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
      expect(screen.getByText("Sign in to your account")).toBeTruthy();
    });

    expect(screen.getByRole("alert").textContent).toContain(
      "Your session is no longer valid. Please sign in again.",
    );

    expect(mockFetch).toHaveBeenCalledTimes(6);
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

  it("rejects malformed account data without creating a session", async () => {
    mockFetch
      .mockResolvedValueOnce(
        jsonResponse({
          access_token: "test-access-token",
          token_type: "bearer",
          expires_in: 900,
        }),
      )
      .mockResolvedValueOnce(jsonResponse([null]));

    render(<App />);
    await submitLogin();

    expect((await screen.findByRole("alert")).textContent).toContain(
      "Unexpected account data received from the server.",
    );
    expect(screen.getByText("Sign in to your account")).toBeTruthy();
    expect(screen.queryByText("SESSION ACTIVE")).toBeNull();
    expect(mockFetch).toHaveBeenCalledTimes(2);
  });

  it("marks malformed market data unavailable without disabling strategies", async () => {
    mockFetch
      .mockResolvedValueOnce(
        jsonResponse({
          access_token: "test-access-token",
          token_type: "bearer",
          expires_in: 900,
        }),
      )
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(
        jsonResponse({
          id: 1,
          instrument: "XAUUSD",
          bid: "0",
          ask: "3901.00",
          timestamp: "2026-11-13T12:00:00Z",
          source: "mt5",
          sequence: null,
        }),
      )
      .mockResolvedValueOnce(jsonResponse([]));

    render(<App />);
    await submitLogin();

    expect(await screen.findByText("Dashboard Overview")).toBeTruthy();
    expect(
      await screen.findByText("The market data response was invalid."),
    ).toBeTruthy();
    expect(screen.getByText("No strategies have been registered.")).toBeTruthy();
    expect(screen.getByText("SESSION ACTIVE")).toBeTruthy();
  });

  it("marks malformed strategy data unavailable without disabling market data", async () => {
    mockFetch
      .mockResolvedValueOnce(
        jsonResponse({
          access_token: "test-access-token",
          token_type: "bearer",
          expires_in: 900,
        }),
      )
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(jsonResponse(null))
      .mockResolvedValueOnce(
        jsonResponse([
          {
            id: 1,
            name: "Malformed strategy",
            description: null,
            status: "active",
            created_at: "not-a-timestamp",
            updated_at: "2026-11-13T12:00:00Z",
          },
        ]),
      );

    render(<App />);
    await submitLogin();

    expect(await screen.findByText("Dashboard Overview")).toBeTruthy();
    expect(
      await screen.findByText("The strategy response was invalid."),
    ).toBeTruthy();
    expect(
      screen.getByText("No stored XAUUSD quote is available."),
    ).toBeTruthy();
    expect(screen.getByText("SESSION ACTIVE")).toBeTruthy();
  });

  it("ends the session after password change even when the success body is malformed", async () => {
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
          {
            id: 1,
            name: "Primary Portfolio",
            currency: "USD",
            created_at: "2026-11-13T12:00:00Z",
          },
        ]),
      )
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(jsonResponse(null))
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(
        new Response("not-json", {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );

    render(<App />);
    await submitLogin();

    expect(await screen.findByText("Dashboard Overview")).toBeTruthy();

    fireEvent.click(screen.getByRole("link", { name: "Security" }));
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

    expect(
      await screen.findByText(
        "Password changed. Please sign in with your new password.",
      ),
    ).toBeTruthy();

    expect(screen.getByText("Sign in to your account")).toBeTruthy();
    expect(screen.queryByText("SESSION ACTIVE")).toBeNull();
    expect(screen.queryByText("Dashboard Overview")).toBeNull();
    expect(mockFetch).toHaveBeenCalledTimes(6);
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

    mockDashboardResponses();

    render(<App />);
    await submitLogin();

    expect(screen.getByText("Dashboard Overview")).toBeTruthy();
    expect(screen.getByText("SESSION ACTIVE")).toBeTruthy();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });

    expect(screen.queryByText("SESSION ACTIVE")).toBeNull();
    expect(screen.getByText("Sign in to your account")).toBeTruthy();

    expect(screen.getByRole("alert").textContent).toContain(
      "Your session has expired. Please sign in again.",
    );
  });


});


