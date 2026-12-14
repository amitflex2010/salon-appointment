"""A stand-in for the chat model, for end-to-end tests. Speaks the OpenAI chat API.

A customer message of the form `CALL <tool> <json>` makes it call that tool, with
$THREAD replaced by the conversation ID from the system prompt. Anything else,
and every tool result, gets a short fixed reply. It tests the plumbing and the
safety rules around the model, not how well a real model converses.
"""
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4


def _text(message: dict) -> str:
    content = message.get("content") or ""
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content)
    return content


def respond(messages: list) -> dict:
    last = messages[-1]
    if last["role"] != "user" or not _text(last).startswith("CALL "):
        return {"role": "assistant", "content": "Done." if last["role"] == "tool" else "OK."}
    _, name, arguments = (_text(last).split(" ", 2) + ["{}"])[:3]
    system = next((_text(m) for m in messages if m["role"] == "system"), "")
    thread = re.search(r"THREAD ID: (\S+)", system)
    arguments = arguments.replace("$THREAD", thread.group(1) if thread else "")
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": f"call_{uuid4().hex}", "type": "function", "function": {"name": name, "arguments": arguments}}]}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        message = respond(request["messages"])
        body = json.dumps({
            "id": "stub", "object": "chat.completion", "created": 0, "model": "stub",
            "choices": [{"index": 0, "message": message,
                         "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8009), Handler).serve_forever()
