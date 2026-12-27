"""Disposable offline graph. Never include bodies, external resources or executable citations."""
from collections import defaultdict, deque
import json
from pathlib import Path
import tempfile

from forge_core import ForgeError, within
from forge_index import _reconciled


def export(root, target=None, depth=3, limit=300):
    if not 1 <= depth <= 12 or not 1 <= limit <= 5000:
        raise ForgeError("Expected depth 1..12 and limit 1..5000")
    nodes = {}
    neighbors = defaultdict(set)
    with _reconciled(root) as (conn, freshness):
        for ident, path, kind, status in conn.execute(
                """SELECT id,path,kind,status FROM records
                   UNION ALL SELECT ref,path,'RF',status FROM findings ORDER BY 1,2"""):
            if ident in nodes:
                nodes[ident]["status"] = "ambiguous"
            else:
                nodes[ident] = dict(id=ident, path=path, kind=kind, status=status)
        edges = conn.execute("""SELECT DISTINCT source,target,relation FROM links
            WHERE relation NOT IN ('heading_ref','symbol_ref') ORDER BY 1,2,3""").fetchall()
    for a, b, relation in edges:
        neighbors[a].add(b)
        neighbors[b].add(a)
        for key in (a, b):
            nodes.setdefault(key, dict(id=key, kind="PATH" if "/" in key or "." in key else "REF"))
    if target:
        target = target.replace("\\", "/")
        if target not in nodes and target.upper() in nodes:
            target = target.upper()
        if target not in nodes:
            raise ForgeError("Target not found in indexed links or records")
        queue, selected = deque([(target, 0)]), {target}
        while queue:
            key, distance = queue.popleft()
            if distance < depth:
                for other in sorted(neighbors[key] - selected):
                    selected.add(other)
                    queue.append((other, distance + 1))
    else:
        selected = set(nodes)
    order = sorted(selected, key=lambda n: (n != target, -len(neighbors[n]), n))[:limit]
    visible = set(order)
    links = [(a, b, rel) for a, b, rel in edges if a in visible and b in visible]
    data = dict(nodes=[nodes[n] for n in order], links=links, truncated=len(selected) > limit,
                incomplete=bool(freshness["errors"]), depth=depth if target else None)
    template = Path(__file__).with_name("knowledge-map.html").read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=True).replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    output = ".ai/local/knowledge-map.html"
    dest = within(root, output)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False, mode="w", encoding="utf-8") as temp:
        temp.write(template.replace("__FORGE_GRAPH__", payload))
    Path(temp.name).replace(dest)
    return dict(path=output, nodes=len(order), links=len(links), truncated=data["truncated"], freshness=freshness)
