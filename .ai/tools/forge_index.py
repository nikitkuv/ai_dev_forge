"""Derived, rebuildable full-text index over durable records.

A cache under `.ai/local/index.db`, always rebuildable from canonical files.
It never participates in gates, lifecycle transitions, or evidence: queries
return ranked pointers (identifier, kind, path, score, snippet), never record
bodies. Standard library only; no model calls, no network, no embeddings."""
from __future__ import annotations

from contextlib import contextmanager
from forge_graph import ROOT_DOCS, document_records, expanded_expression, extra_docs, links, typed_links
from forge_knowledge import REFERENCE, finding_items
from collections import Counter
import re
import forge_search
import os
from pathlib import Path
import sqlite3

from forge_core import (ARCHIVE_PATH, ForgeError, archive_records, backlog_rows, canonical, defect_rows,
                        digest, frontmatter, within)

INDEX_PATH = ".ai/local/index.db"
SCHEMA_VERSION = 6
INVENTORY_ROOTS = ["execution/planned", "execution/active", "execution/paused", "execution/completed",
                   "investigations", "intents"]
KIND_BY_TYPE = {"task": "TASK", "investigation": "INV", "intent": "INT", "epic_plan": "PLAN"}


class _RebuildNeeded(Exception):
    pass


def _connect(root):
    path = within(root, INDEX_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(str(path))


def _open(root):
    """Connect and ensure the schema; raise _RebuildNeeded when the file is unusable."""
    conn = _connect(root)
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
        stored = dict(conn.execute("SELECT key, value FROM meta").fetchall()).get("schema_version")
        if stored is not None and stored != str(SCHEMA_VERSION):
            raise _RebuildNeeded(f"index schema {stored} != {SCHEMA_VERSION}")
        conn.execute("""CREATE TABLE IF NOT EXISTS records(
            path TEXT PRIMARY KEY, id TEXT NOT NULL, kind TEXT NOT NULL, subject TEXT,
            area TEXT, status TEXT, outcome TEXT, created_at TEXT, updated_at TEXT,
            epic_id TEXT, refs TEXT, source_sha256 TEXT NOT NULL, sha256 TEXT NOT NULL, fts_rowid INTEGER NOT NULL)""")
        conn.execute("CREATE INDEX IF NOT EXISTS records_kind ON records(kind)")
        conn.execute("""CREATE TABLE IF NOT EXISTS links(
                     path TEXT, source TEXT, target TEXT, relation TEXT,
                     PRIMARY KEY(path, source, target, relation))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS findings(
                     path TEXT, ref TEXT, status TEXT, line INTEGER, copies INTEGER,
                     PRIMARY KEY(path,ref))""")
        conn.execute("CREATE INDEX IF NOT EXISTS finding_ref ON findings(ref)")
        try:
            conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS records_fts USING fts5(text, id UNINDEXED)")
        except sqlite3.OperationalError as exc:
            raise ForgeError(f"Search index unavailable: this SQLite build lacks FTS5 ({exc}); "
                             "canonical files and workflows are unaffected") from exc
        forge_search.setup(conn)
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)", (str(SCHEMA_VERSION),))
        conn.execute("SELECT count(*) FROM records").fetchone()
        conn.commit()
        return conn
    except sqlite3.DatabaseError as exc:
        conn.close()
        if getattr(exc, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise ForgeError(f"Search index is busy: {exc}") from exc
        raise _RebuildNeeded(f"index unreadable: {exc}") from exc
    except BaseException:
        conn.close()
        raise


def _first_heading(content):
    for line in content.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return None


def _record(path, ident, kind, body, subject=None, area=None, status=None, outcome=None,
            created_at=None, updated_at=None, epic_id=None, refs=None):
    fields = {"id": ident, "kind": kind, "subject": subject, "area": area, "status": status, "outcome": outcome,
              "created_at": str(created_at) if created_at is not None else None,
              "updated_at": str(updated_at) if updated_at is not None else None,
              "epic_id": epic_id, "refs": refs, "body": body}
    sha = digest(canonical(fields).encode())
    return {"path": path, "sha256": sha,
            "fts_rowid": int(digest(path.encode())[:15], 16), **{key: value for key, value in fields.items() if key != "body"},
            "body": body, "text": f"{subject or ''}\n{body}".strip()}


def _frontmatter_record(path, content):
    if path.startswith("decisions/") and not content.startswith(("---\n", "---\r\n")):
        from forge_records import target_identity
        meta = {"id": target_identity(path)}
    else:
        meta = frontmatter(content)
    document = meta.get("document_type")
    kind = KIND_BY_TYPE.get(document)
    if kind is None:
        kind = next((candidate for prefix, candidate in (("TASK-", "TASK"), ("INV-", "INV"), ("INT-", "INT"), ("ADR-", "ADR"))
                     if str(meta.get("id", "")).startswith(prefix)), "TASK")
    ident = meta.get("id") or meta.get("epic_id")
    if not ident:
        raise ForgeError(f"Record lacks id/epic_id frontmatter: {path}")
    refs = {key: meta[key] for key in ("research_refs", "promoted_to", "sources") if meta.get(key)}
    record = _record(path, str(ident), kind, content,
                   subject=(meta.get("subject") if isinstance(meta.get("subject"), str) else None) or _first_heading(content),
                   area=meta.get("area") if isinstance(meta.get("area"), str) else None,
                   status=meta.get("status") or meta.get("document_status"),
                   outcome=meta.get("outcome"), created_at=meta.get("created_at"), updated_at=meta.get("updated_at"),
                   epic_id=meta.get("epic_id"), refs=canonical(refs) if refs else None)
    record["meta"] = meta
    return record


def _backlog_records(root, name, content):
    if name == ARCHIVE_PATH:
        entries = archive_records(content)
    else:
        entries = ({"section": section, "cells": row}
                   for section, read_rows in (("Epic Roadmap", backlog_rows), ("Defect Queue", defect_rows))
                   for row in read_rows(root, content=content))
    records = {}
    for entry in entries:
        cells = entry["cells"]
        ident = str(cells.get("ID", "")).strip("`")
        if not ident:
            continue
        epic = entry["section"] == "Epic Roadmap"
        path = f"{name}#"
        body = " ".join(f"{key}: {value}" for key, value in cells.items())
        if "year" in entry:
            path += f"{entry['year']}#"
            body = f"{entry['year']} {body}"
        path += ident
        records[path] = _record(path, ident, "EPIC" if epic else "BUG", body,
                                subject=cells.get("Epic and intended outcome" if epic else "Problem") or ident,
                                status=cells.get("Status"), epic_id=ident if epic else None)
    return records


def _discover(root):
    """Enumerate indexable files and report directories that could not be inspected."""
    found, errors = [], []
    resolved = Path(root).resolve()
    for directory in [*INVENTORY_ROOTS, "decisions"]:
        try:
            base = within(root, directory)
            base.stat()
            for walk_root, dirs, files in os.walk(base, onerror=lambda exc: errors.append(str(exc))):
                dirs.sort()
                if directory == "decisions":
                    dirs.clear()
                    files = [name for name in files if name.startswith("ADR-")]
                for name in sorted(files):
                    if name.endswith(".md"):
                        found.append((Path(walk_root) / name).relative_to(resolved).as_posix())
        except FileNotFoundError:
            continue
        except (OSError, ForgeError) as exc:
            errors.append(f"{directory}: {exc}")
    try:
        extra = set(extra_docs(root))
    except (ForgeError, OSError, UnicodeError) as exc:
        errors.append(str(exc))
        extra = set()
    for name in ("BACKLOG.md", ARCHIVE_PATH, *ROOT_DOCS, *sorted(extra)):
        try:
            within(root, name).stat()
            found.append(name)
        except FileNotFoundError:
            if name in extra:
                errors.append(f"Missing configured document: {name}")
            continue
        except (OSError, ForgeError) as exc:
            errors.append(f"{name}: {exc}")
    return found, errors


def _plan(root, conn):
    cached = dict(conn.execute("SELECT path, source_sha256 FROM records"))
    sources, errors = _discover(root)
    fresh, unchanged = {}, set()
    for source in sources:
        try:
            data = within(root, source).read_bytes()
            source_sha = digest(data)
            backlog = source in ("BACKLOG.md", ARCHIVE_PATH)
            doc = source in ROOT_DOCS or source.startswith("docs/")
            paths = [p for p in cached if p.startswith(source + "#")] if backlog or doc else [source]
            if paths and all(cached.get(p) == source_sha for p in paths):
                unchanged.update(paths)
                continue
            content = data.decode("utf-8-sig")
            records = (document_records(source, content, _record) if doc else
                       _backlog_records(root, source, content) if backlog else
                       {source: _frontmatter_record(source, content)})
            for record in records.values():
                record["source_sha256"] = source_sha
            fresh.update(records)
        except (ForgeError, OSError, UnicodeError) as exc:
            errors.append(f"{source}: {exc}")
    removed = set(cached) - set(fresh) - unchanged
    return fresh, unchanged, removed, errors


def _write(conn, fresh, removed):
    for path in set(removed) | set(fresh):
        conn.execute("DELETE FROM links WHERE path = ?", (path,))
        conn.execute("DELETE FROM findings WHERE path = ?", (path,))
        forge_search.discard(conn, path)
    for path in removed:
        row = conn.execute("SELECT fts_rowid FROM records WHERE path = ?", (path,)).fetchone()
        if row:
            conn.execute("DELETE FROM records_fts WHERE rowid = ?", (row[0],))
        conn.execute("DELETE FROM records WHERE path = ?", (path,))
    for record in fresh.values():
        path, ident, meta = record["path"], record["id"], record.get("meta", {})
        edges = {(ident, target, kind) for target, kind in links(record)}
        if record["kind"] in ("TASK", "INV", "INT", "PLAN", "ADR"):
            edges.update(typed_links(ident, meta))
            counts = Counter(key for key, _ in finding_items(meta))
            for ref, item in dict(finding_items(meta)).items():
                line = forge_search.finding_line(record["body"], item["id"])
                conn.execute("INSERT INTO findings VALUES(?,?,?,?,?)",
                             (path, ref, str(item.get("status", "")), line, counts[ref]))
        conn.executemany("INSERT INTO links VALUES(?,?,?,?)", [(path, *edge) for edge in sorted(edges)])
        forge_search.insert(conn, record)
        conn.execute("""INSERT OR REPLACE INTO records(path, id, kind, subject, area, status, outcome,
                        created_at, updated_at, epic_id, refs, source_sha256, sha256, fts_rowid)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (record["path"], record["id"], record["kind"], record["subject"], record["area"],
                      record["status"], record["outcome"], record["created_at"], record["updated_at"],
                      record["epic_id"], record["refs"], record["source_sha256"], record["sha256"], record["fts_rowid"]))
        conn.execute("DELETE FROM records_fts WHERE rowid = ?", (record["fts_rowid"],))
        conn.execute("INSERT INTO records_fts(rowid, text, id) VALUES(?,?,?)",
                     (record["fts_rowid"], record["text"], record["id"]))


@contextmanager
def _reconciled(root):
    """Bring the index in line with canonical files; rebuild deterministically when unusable."""
    try:
        conn = _open(root)
    except _RebuildNeeded:
        within(root, INDEX_PATH).unlink(missing_ok=True)
        conn = _open(root)
    try:
        conn.execute("BEGIN IMMEDIATE")
        fresh, unchanged, removed, errors = _plan(root, conn)
        if fresh or removed:
            _write(conn, fresh, removed)
        total = conn.execute("SELECT count(*) FROM records").fetchone()[0]
        yield conn, {"status": "incomplete" if errors else "current", "total": total,
                     "updated": len(fresh), "removed": len(removed),
                     "reused_unchanged": len(unchanged), "errors": errors}
        conn.commit()
    finally:
        conn.close()


def reconcile(root):
    with _reconciled(root) as (_, freshness):
        return freshness


def rebuild(root):
    """Discard the cache and rebuild it fully from canonical files."""
    within(root, INDEX_PATH).unlink(missing_ok=True)
    return reconcile(root)


def status(root):
    """Index shape and freshness without writing."""
    try:
        conn = _open(root)
    except _RebuildNeeded as exc:
        return {"index_exists": within(root, INDEX_PATH).exists(), "fresh": False, "reason": str(exc),
                "records": 0, "errors": []}
    try:
        fresh, unchanged, removed, errors = _plan(root, conn)
        return {"index_exists": True, "records": conn.execute("SELECT count(*) FROM records").fetchone()[0],
                "fresh": not errors and not fresh and not removed, "pending_updates": len(fresh),
                "pending_removals": len(removed), "errors": errors}
    finally:
        conn.close()


def _match_expression(query_text, match="all"):
    """Quote every term so user text can never inject FTS operators."""
    if match not in ("all", "any"):
        raise ForgeError("Matching mode must be all or any")
    tokens = []
    for token in query_text.split():
        tokens.extend(part for part in token.replace('"', " ").split() if part)
    if not tokens:
        raise ForgeError("Query needs at least one non-empty term")
    return (" AND " if match == "all" else " OR ").join(f'"{token}"' for token in tokens)


def query(root, query_text, kinds=None, area=None, since=None, limit=20, match="all", expand=False, hybrid=False):
    """Ranked pointers into canonical files; never bodies, never a judgment."""
    if kinds is not None and not kinds:
        raise ForgeError("Empty --kind filter")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ForgeError("Query limit must be positive")
    expression = _match_expression(query_text, match)
    if expand:
        expression = expanded_expression(root, query_text, match)
    with _reconciled(root) as (conn, freshness):
        return _rank(conn, freshness, query_text, expression, kinds, area, since, limit, match, expand, hybrid)


def query_pair(root, first, second, kinds=None, area=None, since=None, limit=20, match="all", expand=False, hybrid=False,
               contracts=False):
    """Two distinct questions, one corpus reconciliation, one CLI observation."""
    if kinds == [] or type(limit) is not int or limit < 1:
        raise ForgeError("Expected valid kinds and positive result limit")
    expressions = [_match_expression(term, match) for term in (first, second)]
    if expand:
        expressions = [expanded_expression(root, term, match) for term in (first, second)]
    with _reconciled(root) as (conn, freshness):
        answers = [_rank(conn, freshness, first, expressions[0], kinds, area, since, limit, match, expand, hybrid),
                   _rank(conn, freshness, second, expressions[1], ["SPEC", "ADR"] if contracts else kinds,
                         None if contracts else area, None if contracts else since, limit, match, expand, hybrid)]
    return dict(freshness=freshness, returned=sum(a["returned"] for a in answers),
                answers=[{k: a[k] for k in ("query", "results", "engine", "resolution", "trigram", "filters") if k in a}
                         for a in answers],
                note=answers[0]["note"])


def _rank(conn, freshness, query_text, expression, kinds, area, since, limit, match, expand, hybrid=False):
    filters, parameters = ["1"], []
    if kinds is not None:
        filters.append("r.kind IN (" + ",".join("?" for _ in kinds) + ")")
        parameters.extend(kinds)
    if area is not None:
        filters.append("coalesce(r.area, '') = ?")
        parameters.append(area)
    if since is not None:
        filters.append("coalesce(nullif(r.created_at, ''), r.updated_at) >= ?")
        parameters.append(since)
    exact = query_text.strip().upper()
    common = dict(query=query_text, filters=dict(kind=kinds, area=area, since=since), match=match,
                  expanded=expand, freshness=freshness,
                  note="Ranked pointers only; read the canonical file before relying on any record")
    if re.fullmatch(REFERENCE, exact):
        return dict(common, **forge_search.exact(conn, exact, filters, parameters, limit, freshness))
    if hybrid:
        return dict(common, **forge_search.hybrid(conn, query_text, expression, filters, parameters, limit))
    filters.insert(0, "records_fts MATCH ?")
    parameters.insert(0, expression)
    rows = conn.execute("""SELECT r.id, r.kind, r.path, bm25(records_fts), r.subject, r.status,
        r.outcome, snippet(records_fts, 0, '', '', '…', 16)
        FROM records_fts JOIN records r ON r.fts_rowid = records_fts.rowid WHERE """
        + " AND ".join(filters) + """ ORDER BY
            CASE WHEN r.id = ? AND r.kind = 'SPEC' THEN 0 ELSE 1 END,
            bm25(records_fts), r.id, r.path LIMIT ?""",
        [*parameters, query_text.strip().upper(), limit]).fetchall()
    results = [dict(zip(("id", "kind", "path", "score", "subject", "status", "outcome", "snippet"), row)) for row in rows]
    return dict(common, results=results, returned=len(results))


def query_observed(root, query_text, kinds=None, area=None, since=None, limit=20, match="all", workflow=None,
                   expand=False, also=None, hybrid=False, contracts=None):
    """CLI-only measurement. Query text and exception messages never enter telemetry."""
    import sys
    import time
    from forge_core import load_yaml
    from forge_runtime import search_metrics_record
    start, count, outcome, label = time.monotonic(), None, "error", "unknown"
    try:
        if workflow is not None:
            if workflow not in load_yaml(root, ".ai/framework/manifest.yaml").get("skills", []):
                raise ForgeError("Unknown search workflow")
            label = workflow
        second = contracts if contracts is not None else also
        result = (query(root, query_text, kinds, area, since, limit, match, expand, hybrid) if second is None else
                  query_pair(root, query_text, second, kinds, area, since, limit, match, expand, hybrid,
                             contracts=contracts is not None))
        if result["freshness"]["status"] == "current":
            count, outcome = result["returned"], "success"
        return result
    finally:
        try:
            search_metrics_record(root, workflow=label, match=match if match in ("all", "any") else "unknown",
                                  duration_seconds=time.monotonic() - start, result_count=count, outcome=outcome)
        except (OSError, ForgeError, ValueError):
            print("Warning: search telemetry unavailable; search outcome is unchanged", file=sys.stderr)
