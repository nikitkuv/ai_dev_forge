"""Per-user append-only run history shared across Git worktrees."""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import uuid

from forge_autonomy import preview, repair_advice
from forge_core import ForgeError, canonical, digest, git_capture


def registry(root):
    git = git_capture(root, ["rev-parse", "--path-format=absolute", "--git-common-dir"])
    if git["exit_code"]:
        raise ForgeError("Cannot locate shared Git directory: " + git["stderr"].strip())
    common = Path(git["stdout"].rstrip("\r\n")).resolve()
    project = digest(os.path.normcase(str(common)).encode())
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    else:
        base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    if not Path(base).is_absolute():
        raise ForgeError("An absolute user state directory is required")
    state = (Path(base) / "ai-dev-forge" / "autonomy").resolve()
    # A worker or interactive agent opened in the selected clone must see the
    # same lease as the controller. Never take a registry path from project files.
    directory = common.parent.parent
    if directory.parent == state / "runs" and re.fullmatch(r"[a-f0-9]{16}", directory.name):
        project = (directory / "registry-id").read_text(encoding="ascii")
        if not re.fullmatch(r"[a-f0-9]{64}", project):
            raise ForgeError("Invalid run registry reference")
    path = (state / project / "runs.sqlite3").resolve()
    if path.is_relative_to(root) or path.is_relative_to(common) or path.is_relative_to(common.parent):
        raise ForgeError("The autonomy registry must be outside the project")
    return path


SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  run_id TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  operation TEXT NOT NULL,
  state TEXT NOT NULL,
  observation TEXT NOT NULL,
  repair TEXT,
  quota TEXT
)
"""


def _status(path, row):
    result = {"registry": str(path), "mode": "interactive", "shadow_only": True,
              "state": "idle", "manual_writes_allowed": True}
    if row:
        result.update(run_id=row["run_id"], state=row["state"], recorded_at=row["recorded_at"],
                      observation=json.loads(row["observation"]))
        if result["observation"].get("shadow_only") is False:
            result.update(mode="interactive" if row["state"] == "stopped" else "autonomous",
                          shadow_only=False, manual_writes_allowed=row["state"] == "stopped")
        if row["repair"]:
            result["repair"] = json.loads(row["repair"])
        if row["quota"]:
            result["quota"] = json.loads(row["quota"])
    return result


def _write(db, root, args, current):
    operation = args.operation
    repair = None
    quota = None
    if operation == "start":
        if current and current["state"] != "stopped":
            raise ForgeError("A run is already open for this project")
        observation = preview(root)
        if args.preview != observation["preview_token"]:
            raise ForgeError("Stale preview; inspect the current workspace again")
        run_id = "RUN-" + uuid.uuid4().hex
        state = "observing"
    else:
        run_id = args.run_id
        if not current or current["run_id"] != run_id or current["state"] == "stopped":
            raise ForgeError("No matching open shadow run or live run")
        observation = json.loads(current["observation"])
        if observation.get("shadow_only") is False:
            return _signal(db, current, observation, args, registry(root))
        if operation == "recover":
            raise ForgeError("A shadow run can be stopped directly")
        if getattr(args, "after", None):
            raise ForgeError("Deferred stop requires a live run")
        if operation in ("stop", "limit"):
            state = "stopped"
            if operation == "limit":
                if not re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", args.provider):
                    raise ForgeError("Expected a short provider ID")
                quota = {"provider": args.provider, "kind": args.kind}
        elif operation == "pause":
            if current["state"] != "observing":
                raise ForgeError("Only an observing run can be paused")
            state = "paused"
        else:
            required = {"resume": "paused", "observe": "observing"}[operation]
            if current["state"] != required:
                raise ForgeError(f"{operation} requires a {required} run")
            if Path(observation["workspace"]) != root:
                raise ForgeError("Use the original worktree to refresh this run")
            updated = preview(root, observation["epic"])
            if updated["git"]["branch"] != observation["git"]["branch"]:
                raise ForgeError("Branch changed; stop this run before switching scope")
            limit = observation["max_attempts_per_issue"]
            if updated["max_attempts_per_issue"] != limit:
                raise ForgeError("Repair budget changed; stop and preview again")
            observation = updated
            state = "stopped" if updated["gate"] == "completed" else "observing"
            if operation == "observe" and any((args.issue, args.attempt, args.failed)):
                if not (args.issue and args.attempt and args.failed) or state == "stopped":
                    raise ForgeError("Repair requires an open Epic, --issue, --attempt and --failed")
                prior = db.execute("SELECT repair FROM events WHERE run_id=? AND repair IS NOT NULL ORDER BY id",
                                   (run_id,))
                repair = repair_advice((json.loads(row[0]) for row in prior), args.issue,
                                       args.attempt, args.failed, limit)
    db.execute("INSERT INTO events(run_id, recorded_at, operation, state, observation, repair, quota) "
               "VALUES (?, ?, ?, ?, ?, ?, ?)", (run_id, datetime.now(timezone.utc).isoformat(),
                                                operation, state, canonical(observation),
                                                canonical(repair) if repair else None,
                                                canonical(quota) if quota else None))


def _report(events):
    last = events[-1]
    obs = last["observation"]
    report = {"run_id": last["run_id"], "state": last["state"], "reason": obs.get("reason"),
              "quota": last.get("quota"), "checkout": obs.get("checkout"),
              "skipped": obs.get("skipped", {}), "blocked": obs.get("blocked", []),
              "sessions": {}, "attempted_sessions": 0, "tokens_reported": {},
              "checks": 0, "failed_checks": 0, "accepted_tasks": [], "completed_epics": [],
              "questions": [], "repairs": []}
    for event in events:
        op, data = event["operation"], event["observation"]
        result = data.get("result") or {}
        where = {k: data.get(k) for k in ("epic", "task", "stage")}
        if op == "dispatch":
            report["attempted_sessions"] += 1
        elif op == "session":
            provider = result["provider"]
            report["sessions"][provider] = report["sessions"].get(provider, 0) + 1
            for name, value in result.get("usage", {}).items():
                tokens = report["tokens_reported"].setdefault(provider, {})
                tokens[name] = tokens.get(name, 0) + value
            for note in result.get("notes", []):
                report["questions"].append({**where, "note": note, "session": result["session_id"]})
            if result["outcome"] == "BLOCKED":
                report["questions"].append({**where, "blocker": result["summary"]})
        elif op == "check":
            report["checks"] += 1
            if result["exit_code"] or result["failure"]:
                report["failed_checks"] += 1
        elif op == "repair":
            report["repairs"].append({**where, **result})
        elif op == "task_done":
            report["accepted_tasks"].append({**where, "checkout": data.get("checkout")})
        elif op == "epic_done":
            report["completed_epics"].append(data["epic"])
    return report


def control(root, args):
    path = registry(root)
    reading = args.operation in ("status", "history", "report")
    if not path.exists() and args.operation != "start":
        if args.operation == "status":
            return _status(path, None)
        raise ForgeError("No run history for this project")
    if not reading:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    uri = path.as_uri() + ("?mode=ro" if reading else "?mode=rwc")
    try:
        with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            if reading:
                if args.operation in ("history", "report"):
                    events = db.execute("SELECT * FROM events WHERE run_id=? ORDER BY id", (args.run_id,))
                    result = [dict(_status(path, row), operation=row["operation"]) for row in events]
                    if not result:
                        raise ForgeError("Unknown run")
                    if args.operation == "report":
                        return _report(result)
                    return {"run_id": args.run_id, "events": result}
                return _status(path, db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 1").fetchone())
            # Serialize read/check/append even when two shells issue commands together.
            db.execute(SCHEMA)
            with db:
                db.execute("BEGIN IMMEDIATE")
                current = db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 1").fetchone()
                _write(db, root, args, current)
                return _status(path, db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 1").fetchone())
    except sqlite3.Error as exc:
        raise ForgeError(f"Cannot access registry at {path}: {exc}") from exc


def _event(db, run_id, operation, state, observation, quota=None):
    db.execute("INSERT INTO events(run_id, recorded_at, operation, state, observation, quota) "
               "VALUES (?, ?, ?, ?, ?, ?)", (run_id, datetime.now(timezone.utc).isoformat(),
                                            operation, state, canonical(observation),
                                            canonical(quota) if quota else None))


def _owner_lock(path):
    """Keep an OS lease until the owning process exits, including abnormal exit."""
    handle = path.with_suffix(".lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        handle.close()
        raise ForgeError("Live dispatcher still owns this project or lease is unavailable") from exc
    return handle


def _signal(db, row, observation, args, path):
    state = row["state"]
    if args.operation == "recover":
        with _owner_lock(path):
            observation["reason"] = "manual_recovery"
            _event(db, row["run_id"], "recover", "stopped", observation,
                   json.loads(row["quota"]) if row["quota"] else None)
        return
    if state == "stopping":
        raise ForgeError("Run is already stopping")
    quota = None
    if args.operation == "limit":
        if not re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", args.provider):
            raise ForgeError("Expected a short provider ID")
        quota = {"provider": args.provider, "kind": args.kind}
        state = "stopping"
    elif args.operation == "stop":
        if args.after and state == "running" and observation.get("stage") != "waiting":
            observation["stop_after"] = args.after
        else:
            state = "stopping"
    elif args.operation == "pause" and state == "running":
        state = "pausing"
    elif args.operation == "resume" and state == "paused":
        state = "running"
    else:
        raise ForgeError(f"Cannot {args.operation} a live {state} run")
    _event(db, row["run_id"], args.operation, state, observation, quota)


@contextmanager
def _locked(db):
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 1").fetchone()
    except sqlite3.Error as exc:
        raise ForgeError(f"Cannot update autonomy registry: {exc}") from exc


class Halt(ForgeError):
    """Stop without dispatching more work."""


class LiveRun:
    """The foreground owner acknowledges controls at process and stage boundaries."""

    def __init__(self, path, observation):
        self.path = path
        self.id = "RUN-" + uuid.uuid4().hex
        # Keep the checkout shallow enough for Git and legacy MAX_PATH tools on Windows.
        self.workspace = path.parents[1] / "runs" / self.id[4:20] / "checkout"
        self.data = {**observation, "checkout": str(self.workspace), "owner_pid": os.getpid()}
        self.quota = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lease = None
        try:
            self.lease = _owner_lock(self.path)
            self.db.execute(SCHEMA)
            with _locked(self.db) as row:
                if row and row["state"] != "stopped":
                    raise ForgeError("A run is already open for this project")
                _event(self.db, self.id, "run", "running", self.data)
        except BaseException:
            self.db.close()
            if self.lease:
                self.lease.close()
            raise
        return self

    def cancelled(self):
        row = self.db.execute("SELECT run_id,state FROM events ORDER BY id DESC LIMIT 1").fetchone()
        return row["run_id"] != self.id or row["state"] == "stopping"

    def checkpoint(self, operation, boundary=None, **fields):
        import time
        from forge_autonomy import _workspace

        self.data.pop("result", None)
        self.data.update(fields)
        paused = None
        while True:
            with _locked(self.db) as row:
                if row["run_id"] != self.id or row["state"] == "stopping":
                    raise Halt("Stop requested")
                after = json.loads(row["observation"]).get("stop_after")
                if after:
                    self.data["stop_after"] = after
                if row["state"] == "running":
                    if paused is not None and _workspace(checkout) != paused:
                        raise ForgeError("Checkout changed during pause. Stop and create a fresh preview.")
                    _event(self.db, self.id, operation, "running", self.data)
                    break
                if row["state"] == "pausing":
                    checkout = Path(self.data["checkout"])
                    if checkout.is_dir():
                        paused = _workspace(checkout)
                    _event(self.db, self.id, "paused", "paused", self.data)
            time.sleep(.5)
        if boundary and after in {"stage": ("stage",), "task": ("stage", "task"),
                                  "epic": ("stage", "task", "epic")}[boundary]:
            raise Halt(f"Stopped after {after}")

    def __exit__(self, kind, error, trace):
        try:
            with _locked(self.db) as row:
                if row["run_id"] != self.id:
                    raise ForgeError("Lost run ownership")
                self.quota = getattr(error, "quota", None) or (json.loads(row["quota"]) if row["quota"] else None)
                if self.quota:
                    reason = "provider_limit"
                elif row["state"] == "stopping":
                    reason = "stop_requested"
                elif error:
                    reason = str(error) if isinstance(error, ForgeError) else kind.__name__
                else:
                    reason = "completed"
                self.data.update(reason=reason)
                _event(self.db, self.id, "finish", "stopped", self.data, self.quota)
                self.status = _status(self.path, self.db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 1").fetchone())
                if (error and not isinstance(error, Halt)) or self.quota:
                    self.status["exit_code"] = 1
        finally:
            self.db.close()
            self.lease.close()
        return isinstance(error, ForgeError)
