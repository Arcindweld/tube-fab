"""Turn a wireframe of line segments into tube centrelines.

Segments meeting end-to-end at a node with exactly two segments continue the
same tube (that corner becomes a bend).  Nodes with one segment (free ends)
or three or more segments (junctions) end a tube, so a junction splits the
members - the later member is then coped to the earlier one.
"""


def _key(p, tol):
    return tuple(round(c / tol) for c in p)


def chains_from_segments(segments, tol=0.01):
    """segments: [((x,y,z),(x,y,z)), ...] -> list of point lists (polylines).
    Closed loops are returned with the first point repeated at the end."""
    nodes, adj, pts = {}, {}, {}
    for i, (a, b) in enumerate(segments):
        ka, kb = _key(a, tol), _key(b, tol)
        if ka == kb:
            continue
        pts.setdefault(ka, tuple(a)); pts.setdefault(kb, tuple(b))
        adj.setdefault(ka, []).append((i, kb))
        adj.setdefault(kb, []).append((i, ka))
    used = set()
    chains = []

    def walk(start, first_edge):
        chain = [start]
        cur, (ei, nxt) = start, first_edge
        while True:
            used.add(ei)
            chain.append(nxt)
            if len(adj[nxt]) != 2 or nxt == start:
                break
            nexts = [(e, n) for e, n in adj[nxt] if e not in used]
            if not nexts:
                break
            cur, (ei, nxt) = nxt, nexts[0]
        return [pts[k] for k in chain]

    # start from free ends / junctions first
    for k in sorted(adj, key=lambda k: len(adj[k]) == 2):
        if len(adj[k]) == 2:
            continue
        for e in adj[k]:
            if e[0] not in used:
                chains.append(walk(k, e))
    # remaining are closed loops
    for k in adj:
        for e in adj[k]:
            if e[0] not in used:
                chains.append(walk(k, e))
    return chains
