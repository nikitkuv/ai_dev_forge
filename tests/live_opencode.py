"""Opt-in OpenCode CLI/ACP transport probe against a loopback-only fake provider."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".ai/tools"))
import forge_sessions as sessions


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        ids = re.findall(r'"request"\s*:\s*"([0-9a-f]{32})"', str(data["messages"]))
        answer = json.dumps(dict(request=ids[-1], outcome="CLEAN", summary="Synthetic local response", notes=[])) if ids else "Probe"
        self.send_response(200)
        result = dict(id="probe", created=1, model="mock")
        if data.get("stream"):
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for chunk, reason in (({"role": "assistant", "content": answer}, None), ({}, "stop")):
                obj = dict(result, object="chat.completion.chunk", choices=[dict(index=0, delta=chunk, finish_reason=reason)])
                self.wfile.write(("data: " + json.dumps(obj) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            result.update(object="chat.completion", choices=[dict(index=0, finish_reason="stop",
                message=dict(role="assistant", content=answer))])
            self.wfile.write(json.dumps(result).encode())


def probe(base, port):
    root = base / "work"
    root.mkdir()
    config = {"enabled_providers": ["fixture"], "share": "disabled", "autoupdate": False,
              "model": "fixture/mock", "small_model": "fixture/mock", "provider": {
               "fixture": {"npm": "@ai-sdk/openai-compatible", "name": "Fixture", "options": {
               "baseURL": f"http://127.0.0.1:{port}/v1", "apiKey": "local-test"}, "models": {"mock": {"name": "Mock"}}}}}
    env = {k: v for k, v in os.environ.items() if k.upper() in {
           "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "SYSTEMDRIVE", "NUMBER_OF_PROCESSORS"}}
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME", "XDG_STATE_HOME",
                "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        env[key] = str(base / key)
    env.update(OPENCODE_CONFIG_CONTENT=json.dumps(config), OPENCODE_DISABLE_AUTOUPDATE="1",
               OPENCODE_DISABLE_MODELS_FETCH="1", OPENCODE_DISABLE_DEFAULT_PLUGINS="1",
               OPENCODE_DISABLE_CLAUDE_CODE="1", OPENCODE_DISABLE_LSP_DOWNLOAD="1", NO_PROXY="127.0.0.1")
    ids = set()
    with patch.dict(os.environ, env, clear=True):
        for transport in (sys.argv[1:] or ["cli", "acp"]):
            for _ in range(2):
                result = sessions.invoke(root, "opencode", {"model": "fixture/mock", "transport": transport},
                        "reviewer", "Return the synthetic response", {}, ["CLEAN"], 60, lambda: False)
                assert result["outcome"] == "CLEAN" and result["session_id"] not in ids
                ids.add(result["session_id"])
                print("opencode", transport, "fresh", len(ids), flush=True)


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server, tempfile.TemporaryDirectory() as name:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            probe(Path(name), server.server_port)
        finally:
            server.shutdown()
