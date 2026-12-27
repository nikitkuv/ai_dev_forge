"""Section search and exact finding pointers, derived from the same reconciled records."""
from collections import defaultdict
import re
import sqlite3

from forge_core import sections
from forge_knowledge import finding_items
from forge_graph import IDENT


def setup(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS fragments(path TEXT, line INTEGER, PRIMARY KEY(path,line))")
    conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5(title, body)")
    conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS descriptions USING fts5(title, details)")
    # Build the larger trigram index only on the first explicit hybrid query.


def has_tri(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name='substrings'").fetchone() is not None


def enable_tri(conn):
    if has_tri(conn):
        return True
    try:
        conn.execute("CREATE VIRTUAL TABLE substrings USING fts5(body, tokenize='trigram')")
    except sqlite3.OperationalError as exc:
        if "tokenizer" not in str(exc).lower():
            raise
        return False
    conn.execute("INSERT INTO substrings(rowid,body) SELECT rowid,body FROM passages")
    return True


def discard(conn, path):
    conn.execute("DELETE FROM descriptions WHERE rowid IN (SELECT fts_rowid FROM records WHERE path=?)", (path,))
    for table in (("passages", "substrings") if has_tri(conn) else ("passages",)):
        conn.execute(f"DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM fragments WHERE path=?)", (path,))
    conn.execute("DELETE FROM fragments WHERE path=?", (path,))


def finding_line(body, ident):
    # Handles both compact JSON and ordinary YAML. Fall back to the frontmatter.
    pattern = re.compile(r"""(?:^|[\s,{])["']?id["']?\s*:\s*["']?""" + re.escape(ident) + r"(?![\w-])")
    for number, line in enumerate(body.splitlines(), 1):
        if line == "---" and number > 1:
            break
        if pattern.search(line):
            return number
    return 1


def insert(conn, record):
    meta = record.get("meta", {})
    title = str(meta.get("title") or record.get("subject") or "")
    labels = [record["id"], record["path"], record.get("area"), record.get("subject")]
    labels.extend(meta.get(key) for key in ("description", "summary", "tags", "aliases", "related_components"))
    for ref, finding in finding_items(meta):
        labels.extend([ref, finding.get("claim"), finding.get("applicability")])
    conn.execute("INSERT INTO descriptions(rowid,title,details) VALUES(?,?,?)",
                 (record["fts_rowid"], title, " ".join(str(item) for item in labels if item)))
    body = record["body"]
    lines = body.splitlines()
    headings = {section["line"]: section["heading"] for section in sections(body)}
    starts = sorted({1, *headings})
    tri = has_tri(conn)
    for start, stop in zip(starts, starts[1:] + [len(lines) + 1]):
        part = "\n".join(lines[start-1:stop-1])
        if not part.strip():
            continue
        rowid = conn.execute("INSERT INTO fragments(path,line) VALUES(?,?)",
                             (record["path"], record.get("line", 1) + start - 1)).lastrowid
        conn.execute("INSERT INTO passages(rowid,title,body) VALUES(?,?,?)",
                     (rowid, headings.get(start, title), part))
        if tri:
            conn.execute("INSERT INTO substrings(rowid,body) VALUES(?,?)", (rowid, part))


def exact(conn, ref, filters, params, limit, freshness):
    owners = conn.execute("SELECT count(*) FROM records WHERE id=?", (ref.split("#")[0],)).fetchone()[0]
    copies = conn.execute("SELECT coalesce(sum(copies),0) FROM findings WHERE ref=?", (ref,)).fetchone()[0]
    state = ("ambiguous" if owners > 1 or copies > 1 else "incomplete" if freshness["errors"]
             else "resolved" if copies else "missing")
    sql = """SELECT r.id,r.kind,r.path,r.subject,r.status,r.outcome,f.status,f.line,
               group_concat(DISTINCT l.relation)
             FROM records r LEFT JOIN findings f ON f.path=r.path AND f.ref=?
             LEFT JOIN links l ON l.path=r.path AND l.target=? AND l.relation IN ('uses','corrects')
             WHERE (f.ref IS NOT NULL OR l.relation IS NOT NULL) AND """ + " AND ".join(filters)
    rows = conn.execute(sql + " GROUP BY r.path ORDER BY f.ref IS NULL,r.id,r.path LIMIT ?",
                        [ref, ref, *params, limit])
    results = [dict(id=i, kind=k, path=p, subject=s, status=st, outcome=o, finding_status=fs, line=line,
                    ref=ref, via=(["declares"] if line else []) + sorted(via.split(",") if via else []),
                    score=None, snippet=ref) for i, k, p, s, st, o, fs, line, via in rows]
    return dict(engine="reference", resolution=state, results=results, returned=len(results))


def hybrid(conn, query, expression, filters, params, limit):
    """Fuse ranks per logical record. Always apply user filters before candidate limits."""
    term = query.strip()
    literal = IDENT.fullmatch(term.upper()) or "::" in term or re.search(r"#RF-\d+", term, re.I)
    tri = not literal and len(term) >= 3 and enable_tri(conn)
    pool = max(60, limit * 6)
    results, scores = {}, defaultdict(float)
    fields = ("id", "kind", "path", "subject", "status", "outcome")

    def channel(name, table, match, weight, windows=()):
        doc = table == "descriptions"
        join = (" JOIN records r ON r.fts_rowid=descriptions.rowid" if doc else
                f" JOIN fragments f ON f.rowid={table}.rowid JOIN records r ON r.path=f.path")
        line = "NULL" if doc else "f.line"
        body = ",substrings.body" if windows else ""
        sql = f"""SELECT r.id,r.kind,r.path,r.subject,r.status,r.outcome,{line},
                  snippet({table},-1,'','','…',18) {body} FROM {table} {join}
                  WHERE {table} MATCH ? AND """ + " AND ".join(filters)
        sql += f" ORDER BY bm25({table},2.0,1.0),r.id,r.path,{line} LIMIT ?"
        seen = set()
        for row in conn.execute(sql, [match, *params, pool * 3]):
            path = row[2]
            if path in seen:
                continue
            if windows:
                text = row[8].lower()
                if sum(piece in text for piece in windows) * 5 < len(windows):
                    continue
            seen.add(path)
            hit = results.setdefault(path, dict(zip(fields, row[:6]), via=[], line=row[6],
                                                 snippet=" ".join(row[7].split())[:320]))
            if hit["line"] is None and not doc:
                hit.update(line=row[6], snippet=" ".join(row[7].split())[:320])
            hit["via"].append(name)
            scores[path] += weight / (5 + len(seen))
            if len(seen) == pool:
                break

    channel("section", "passages", expression, 1.0)
    channel("metadata", "descriptions", expression, 0.65)
    if tri:
        channel("substring", "substrings", '"' + term.replace('"', '""') + '"', 0.6)
        windows = sorted({word[i:i+4] for word in re.findall(r"\w+", term.lower()[:512])
                          for i in range(len(word) - 3)})[:96]
        if windows:
            channel("fuzzy", "substrings", " OR ".join(f'"{w}"' for w in windows), 0.4, windows)
    for path, hit in results.items():
        hit["score"] = round(scores[path], 8)
    ordered = sorted(results.values(), key=lambda h: (h["id"] != term.upper(), -h["score"], h["id"], h["path"]))
    return dict(engine="rrf", trigram=bool(tri), results=ordered[:limit], returned=min(limit, len(ordered)))
