"""A local stand-in for a model, OpenAI-compatible, that records what OpenCode sends it.

It is no model: a request that offers tools is answered with the calls the test scripted for that
turn, every other one with one line of text. So the test reads which tools an agent is
offered, and what happens to a call, with no credential and nothing leaving the machine.
Not named `test*.py`, therefore never collected as a test.
"""

import http.server
import json
import threading


class Stub(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.calls = []
        self.follow = None
        self.requests = []
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}/v1"

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self.shutdown()
        self.server_close()

    def script(self, calls, follow=None):
        """`calls` is a list of (tool name, arguments) for the next agent run; forget the last one.
        `follow(results)` gives the calls made once those were answered, a second turn."""
        self.calls, self.follow, self.requests = list(calls), follow, []

    def next_calls(self, body):
        """The (index, call) pairs this request is answered with; none ends the run."""
        answered = any(m.get("role") == "tool" for m in body.get("messages", []))
        if not body.get("tools") or (answered and self.follow is None):
            return []
        start = len(self.calls) if answered else 0
        if answered:
            follow, self.follow = self.follow, None
            self.calls += follow(self.results())
        return list(enumerate(self.calls))[start:]

    def offered(self):
        """The tool names of the first request that offered any, or None when none did."""
        for body in self.requests:
            if body.get("tools"):
                return sorted(tool["function"]["name"] for tool in body["tools"])
        return None

    def results(self):
        """The tool results OpenCode sent back, in the order of the scripted calls."""
        found = {}
        for body in self.requests:
            for message in body.get("messages", []):
                if message.get("role") == "tool":
                    content = message.get("content")
                    found[message.get("tool_call_id")] = (
                        content if isinstance(content, str) else json.dumps(content))
        return [found.get(f"call_{index}") for index in range(len(self.calls))]


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        server = self.server
        server.requests.append(body)
        calls = server.next_calls(body)
        if calls:
            delta = {"role": "assistant", "tool_calls": [
                {"index": i, "id": f"call_{i}", "type": "function",
                 "function": {"name": name, "arguments": json.dumps(arguments)}}
                for i, (name, arguments) in calls]}
            finish = "tool_calls"
        else:
            delta, finish = {"role": "assistant", "content": "done"}, "stop"
        head = {"id": "stub", "created": 0, "model": "m", "object": "chat.completion.chunk"}
        usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
        chunks = [dict(head, choices=[{"index": 0, "delta": delta, "finish_reason": None}]),
                  dict(head, choices=[{"index": 0, "delta": {}, "finish_reason": finish}],
                       usage=usage)]
        payload = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload.encode())))
        self.end_headers()
        self.wfile.write(payload.encode())
