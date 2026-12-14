import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import Account from "./Account.jsx";
import Admin from "./admin/Admin.jsx";

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.unstubAllGlobals();
});

const answer = (body, status = 200) => ({ ok: status < 300, status, json: async () => body });
const click = (name) => act(async () => fireEvent.click(screen.getByRole("button", { name })));
const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

test("a code signs the customer in and shows their bookings", async () => {
  const calls = [];
  vi.stubGlobal("fetch", async (url, options) => {
    calls.push([url, options]);
    if (url === "/account/code") return answer({ ok: true }, 202);
    if (url === "/account/verify") return answer({ token: "t1" });
    if (url === "/account/stylists") return answer([{ id: "s1", name: "Priya" }]);
    return answer({
      name: "Asha", phone: "+919876500002", email: "asha@example.com",
      preferences: { preferred_stylist_id: null, notes: null, marketing_consent: false },
      upcoming: [{ booking_reference: "ABC123", start_at: "2026-12-18T11:00:00+05:30", services: ["Classic Haircut"],
                   stylist_name: "Priya", status: "CONFIRMED", total_amount: "500.00" }],
      past: [],
    });
  });
  render(<Account />);
  type("Phone used to book", "9876500002");
  type("Email used to book", "asha@example.com");
  await click("Email me a code");
  type("6-digit code", "123456");
  await click("Verify");
  expect(await screen.findByText(/ABC123/)).toBeTruthy();
  const me = calls.find(([url]) => url === "/account/me");
  expect(me[1].headers.Authorization).toBe("Bearer t1");
});

test("the admin dashboard asks for a sign-in and then shows the schedule", async () => {
  vi.stubGlobal("fetch", async (url) => (url === "/admin/login" ? answer({ token: "a1" }) : answer([])));
  render(<Admin />);
  type("Username", "owner");
  type("Password", "correct horse battery");
  await click("Sign in");
  expect(await screen.findByText("No bookings.")).toBeTruthy();
});
