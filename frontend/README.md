# Salon web chat

React app for the customer journey: book, reschedule, cancel, check an
appointment and ask about services. It talks only to the agent's `/web/session`
and `/web/chat` routes and holds no API key.

## Run with Docker

```powershell
docker compose up -d --build web
```

Open http://localhost:3000. `WEB_PORT` changes the port; `WEB_CHAT_ENABLED=false`
turns the public chat API off.

## Develop

With the agent running on port 8002:

```powershell
cd frontend
npm install
npm run dev
npm test
```

## How it works

The assistant drives the conversation. When a turn calls a tool, the agent
returns a matching `cards` entry (services, time slots, appointment, receipt)
built from the backend's result. Clicking a card sends an ordinary chat message.
Only the Confirm button sends `confirm_action: true`.

## Before making it public

- Anyone who can reach the page can use the assistant, which costs model calls.
- All visitors share one rate limit, because the agent sees the proxy's address.
  Configure trusted-proxy handling before going live.
- Serve it over HTTPS.
