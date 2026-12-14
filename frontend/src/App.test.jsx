import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App.jsx";

let sent;
let replies;
let salons;

const salon = (id, name, more) => ({ id, name, timezone: "Asia/Kolkata", currency: "INR", chat_enabled: true, ...more });
// Waits for the salon list to arrive.
const start = () => act(async () => { render(<App />); });

beforeEach(() => {
  sent = [];
  replies = [];
  salons = [salon("s1", "The Style Studio")];
  sessionStorage.clear();
  vi.stubGlobal("fetch", async (url, options) => {
    if (url === "/salons") return { ok: true, json: async () => salons };
    if (url === "/web/session") return { ok: true, json: async () => ({ session: "token" }) };
    sent.push(JSON.parse(options.body));
    const next = replies.shift() || { status: 200, body: { response: "ok", cards: [] } };
    return { ok: next.status === 200, status: next.status, json: async () => next.body };
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const reply = (body, status = 200) => replies.push({ status, body: { response: "ok", cards: [], ...body } });
const click = (name) => act(async () => fireEvent.click(screen.getByRole("button", { name })));
const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const pending = { action_type: "BOOK", summary: { customer_name: "Asha", services: [{ name: "Classic Haircut" }] } };

test("choosing a service and date asks for availability", async () => {
  reply({ cards: [{ type: "services", services: [{ name: "Classic Haircut", price: "500.00", duration_minutes: 45 }] }] });
  await start();
  await click("New booking");
  fireEvent.click(screen.getByRole("checkbox"));
  type("Date", "2026-12-18");
  await click("Check availability");
  expect(sent[1].message).toContain("Classic Haircut");
  expect(sent[1].message).toContain("2026-12-18");
});

test("picking a time collects details and never confirms by itself", async () => {
  reply({ cards: [{ type: "slots", slots: [{ stylist_name: "Priya", start_at: "2026-12-18T11:00:00+05:30" }] }] });
  await start();
  await click("New booking");
  await click(/11:00/);
  type("Name", "Asha");
  type("Phone", "9876543210");
  await click("Review booking");
  expect(sent[1].message).toContain("with Priya");
  expect(sent[1].message).toContain("9876543210");
  expect(sent.every((body) => body.confirm_action === false)).toBe(true);
});

test("only the Confirm button sends confirm_action", async () => {
  reply({ pending_action: pending });
  reply({ pending_action: pending });
  reply({ cards: [{ type: "receipt", action: "BOOK", booking_reference: "ABC1234567" }] });
  await start();
  await click("Service questions");
  type("Your message", "yes");
  await click("Send");
  await click("Confirm");
  expect(sent.map((body) => body.confirm_action)).toEqual([false, false, true]);
  expect(screen.getByText("ABC1234567")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
});

test("declining is a button decision, not a sentence for the model to interpret", async () => {
  reply({ pending_action: pending });
  await start();
  await click("Service questions");
  await click("Don't do this");
  expect(sent[1].decline_action).toBe(true);
  expect(sent[1].confirm_action).toBe(false);
});

test("lookup form sends reference and phone for a cancellation", async () => {
  await start();
  await click("Cancel");
  type("Booking reference", "abc1234567");
  type("Phone used to book", "9876543210");
  await click("Continue");
  expect(sent[0].message).toBe("I want to cancel appointment ABC1234567. My phone number is 9876543210.");
});

test("an unclear confirmation warns the customer and removes the button", async () => {
  reply({ pending_action: pending });
  reply({ outcome_unknown: true }, 504);
  await start();
  await click("Service questions");
  await click("Confirm");
  expect(screen.getByText(/couldn't confirm whether/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
});

test("with several salons the customer picks one first, and the chat is for that salon", async () => {
  salons = [salon("s1", "The Style Studio"), salon("s2", "Glow Salon")];
  const bodies = [];
  const answer = globalThis.fetch;
  vi.stubGlobal("fetch", async (url, options) => {
    if (url === "/web/session") bodies.push(JSON.parse(options.body));
    return answer(url, options);
  });
  await start();
  expect(screen.queryByLabelText("Your message")).toBeNull();
  await click("Glow Salon");
  await click("Service questions");
  expect(bodies).toEqual([{ salon_id: "s2" }]);
  await click("Change salon");
  expect(screen.getByRole("button", { name: "The Style Studio" })).toBeTruthy();
});

test("a salon without chat says so", async () => {
  salons = [salon("s1", "Quiet Salon", { chat_enabled: false })];
  await start();
  expect(screen.getByText(/isn't available for Quiet Salon/)).toBeTruthy();
  expect(screen.queryByLabelText("Your message")).toBeNull();
});
