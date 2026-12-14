import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import Account from "./Account.jsx";
import Admin from "./admin/Admin.jsx";
import { period } from "./admin/Dashboard.jsx";
import { salonInstant, setLocale } from "./format.js";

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
  render(<Account salon={{ id: "s1" }} />);
  type("Phone used to book", "9876500002");
  type("Email used to book", "asha@example.com");
  await click("Email me a code");
  type("6-digit code", "123456");
  await click("Verify");
  expect(await screen.findByText(/ABC123/)).toBeTruthy();
  const me = calls.find(([url]) => url === "/account/me");
  expect(me[1].headers.Authorization).toBe("Bearer t1");
  expect(calls.every(([, options]) => options.headers["X-Salon-ID"] === "s1")).toBe(true);
});

const SALON = { id: "s1", name: "Glow Salon", timezone: "Europe/London", currency: "GBP", calendar_id: null };
const REPORT = {
  clients_total: 12, active_services: 5, active_stylists: 3, bookings: 4, revenue_completed: 500, revenue_expected: 900,
  by_status: { CONFIRMED: 2, COMPLETED: 1, NO_SHOW: 0, CANCELLED: 1, PENDING: 0 },
  by_hour: [{ hour: 11, count: 3 }], by_day: [{ day: "2026-12-14", revenue: 500 }, { day: "2026-12-15", revenue: 900 }],
  utilisation: [],
};

async function signIn(salon, username) {
  await act(async () => { render(<Admin />); });
  type("Salon", salon);
  type("Username", username);
  type("Password", "correct horse battery");
  await click("Sign in");
}

test("staff sign in to their salon and see its overview in its currency", async () => {
  const bodies = [];
  vi.stubGlobal("fetch", async (url, options) => {
    if (url === "/salons") return answer([SALON]);
    if (url === "/admin/login") {
      bodies.push(JSON.parse(options.body));
      return answer({ token: "a1", username: "owner", must_change_password: false });
    }
    if (url === "/admin/salon") return answer(SALON);
    return answer(url.startsWith("/admin/reports") ? REPORT : []);
  });
  await signIn("s1", "owner");
  expect(bodies[0].salon_id).toBe("s1");
  expect(await screen.findByText("12")).toBeTruthy();
  expect(screen.getByText("No bookings on this day.")).toBeTruthy();
  expect(screen.getByText("£900")).toBeTruthy();
  await click("Appointments");
  expect(await screen.findByText("No bookings.")).toBeTruthy();
});

test("a temporary password must be replaced before anything else", async () => {
  vi.stubGlobal("fetch", async (url) => {
    if (url === "/salons") return answer([SALON]);
    if (url === "/admin/login") return answer({ token: "a1", username: "owner", must_change_password: true });
    if (url === "/admin/password") return answer({ token: "a2", username: "owner", must_change_password: false });
    if (url === "/admin/salon") return answer(SALON);
    return answer(url.startsWith("/admin/reports") ? REPORT : []);
  });
  await signIn("s1", "owner");
  expect(screen.queryByRole("button", { name: "Appointments" })).toBeNull();
  type("Temporary password", "temporary-password");
  type("New password (12+ characters)", "my very own password");
  type("New password again", "my very own password");
  await click("Save password");
  expect(await screen.findByRole("button", { name: "Appointments" })).toBeTruthy();
});

test("the super admin gets the salons screen and can issue a staff login", async () => {
  vi.stubGlobal("fetch", async (url, options) => {
    if (url === "/salons") return answer([SALON]);
    if (url === "/platform/login") return answer({ token: "p1", username: "root", must_change_password: false });
    if (url === "/platform/salons") return answer([{ ...SALON, has_openai_key: false, is_active: true }]);
    if (url === "/platform/salons/s1/users") {
      return answer(options.method === "POST" ? { id: "u1", username: "owner", temporary_password: "tmp-123456" } : []);
    }
    return answer([], 404);
  });
  await signIn("platform", "root");
  await click("Glow Salon");
  expect(screen.getByText(/chat is off for this salon/)).toBeTruthy();
  type("New username", "owner");
  await click("Create login");
  expect(screen.getByText("tmp-123456")).toBeTruthy();
});

test("the week runs Monday to Sunday and the month to its last day", () => {
  expect(period("week", "2026-12-20")).toEqual(["2026-12-14", "2026-12-20"]);
  expect(period("month", "2027-02-09")).toEqual(["2027-02-01", "2027-02-28"]);
});

test("leave times are read in the salon's zone, summer time included", () => {
  setLocale({ timezone: "Europe/London" });
  expect(salonInstant("2026-06-01T09:00")).toBe("2026-06-01T08:00:00.000Z");
  expect(salonInstant("2026-12-01T09:00")).toBe("2026-12-01T09:00:00.000Z");
  setLocale({ timezone: "Asia/Kolkata" });
  expect(salonInstant("2026-12-01T09:00")).toBe("2026-12-01T03:30:00.000Z");
});
