"""One ACP v1 subprocess, one new session and one bounded prompt turn per role."""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time

import forge_runtime as runtime
from forge_core import ForgeError, canonical

COMMANDS = {"codex": ["codex-acp"], "claude": ["claude-agent-acp"], "opencode": ["opencode", "acp"]}


def _exchange(process, root, settings, prompt, provider):
    from forge_sessions import _error, _json

    total = serial = 0
    session = None
    parts = []

    def send(data):
        process.stdin.write((canonical({"jsonrpc": "2.0", **data}) + "\n").encode())
        process.stdin.flush()

    def call(method, **params):
        nonlocal total, serial
        serial += 1
        send({"id": serial, "method": method, "params": params})
        while True:
            raw = process.stdout.readline(8 * 1024 * 1024 + 1)
            total += len(raw)
            if total > 8 * 1024 * 1024 or not raw.endswith(b"\n"):
                raise ForgeError("Truncated or oversized ACP response")
            message = _json(raw)
            if message.get("jsonrpc") != "2.0":
                raise ForgeError("Malformed ACP envelope")
            if "method" in message:
                if "id" in message:
                    if message["method"] == "session/request_permission":
                        send({"id": message["id"], "result": {"outcome": {"outcome": "cancelled"}}})
                        raise ForgeError("ACP permission required. Review the adapter's permissions manually.")
                    send({"id": message["id"], "error": {"code": -32601, "message": "Unsupported method"}})
                    continue
                if message["method"] == "session/update":
                    data = message["params"]
                    update = data["update"]
                    if update.get("sessionUpdate") == "agent_message_chunk":
                        if method != "session/prompt" or data.get("sessionId") != session:
                            raise ForgeError("Unexpected ACP session")
                        content = update["content"]
                        if content["type"] == "text":
                            parts.append(content["text"])
                continue
            if message.get("id") != serial:
                raise ForgeError("Unexpected ACP response ID")
            if "error" in message:
                _error(provider, message["error"])
            return message["result"]

    info = call("initialize", protocolVersion=1, clientCapabilities={})
    if info["protocolVersion"] != 1:
        raise ForgeError("ACP v1 required")
    new = call("session/new", cwd=str(root.resolve()), mcpServers=[])
    session = new["sessionId"]
    if not session:
        raise ForgeError("Missing new ACP session")
    options = new.get("configOptions", [])
    for category, target in (("model", settings["model"]), ("thought_level", settings.get("effort"))):
        if not target:
            continue
        option = next((o for o in options if o.get("category") == category), None)
        if option:
            if option["currentValue"] != target:
                options = call("session/set_config_option", sessionId=session,
                               configId=option["id"], value=target)["configOptions"]
                if not any(o["id"] == option["id"] and o["currentValue"] == target for o in options):
                    raise ForgeError(f"ACP did not select the configured {category}")
        elif category == "model":
            if new.get("models", {}).get("currentModelId") != target:
                call("session/set_model", sessionId=session, modelId=target)
        else:
            raise ForgeError("ACP adapter cannot enforce configured reasoning effort")
    done = call("session/prompt", sessionId=session, prompt=[{"type": "text", "text": prompt}])
    if done["stopReason"] != "end_turn":
        _error(provider, done)
    return session, _json("".join(parts))


def invoke(root, provider, settings, prompt, timeout, cancelled, env):
    command = COMMANDS[provider]
    argv = runtime.executable(command[0], env) + command[1:]
    result = []
    with subprocess.Popen(argv, cwd=root, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, shell=False, start_new_session=os.name != "nt",
                          creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0) as process:
        def communicate():
            try:
                result.append(_exchange(process, root, settings, prompt, provider))
            except ForgeError as error:
                result.append(error)
            except Exception:
                result.append(ForgeError("Invalid ACP response or closed transport"))

        worker = threading.Thread(target=communicate, daemon=True)
        deadline = time.monotonic() + timeout
        worker.start()
        try:
            while worker.is_alive():
                if cancelled and cancelled():
                    raise ForgeError("ACP session cancelled")
                if time.monotonic() >= deadline:
                    raise ForgeError("ACP session timeout")
                worker.join(.2)
        finally:
            # A normal stdio client owns the lifetime of its adapter. Let the
            # adapter see EOF and release checkout handles before forcing exit.
            if not worker.is_alive() and process.poll() is None:
                try:
                    process.stdin.close()
                    process.wait(timeout=2)
                except (BrokenPipeError, OSError, subprocess.TimeoutExpired):
                    pass
            if process.poll() is None:
                runtime.terminate(process)
            worker.join(2)
    if isinstance(result[0], Exception):
        raise result[0]
    return result[0]
