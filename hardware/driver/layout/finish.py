"""Finish the connections Freerouting left open around the U5 fan-out (#78).

For every U5 fan point whose net has no router track ending there: via next to the fan point -> In2.Cu
(L3, nearly empty) with a grid A* (0.1 mm, 8 directions = 45 deg routing) -> via next to the target pad -> F.Cu.
Every obstacle is inflated by its net-class clearance (copper.clr) + half the track/via size, so the result
meets the DRC rules by construction. Non-GND zone outlines count as solid copper.
"""
import heapq, math
import pcbnew
import copper

G = 0.1                          # grid (mm)
X0, Y0, X1, Y1 = 100.5, 20.5, 199.5, 119.5
NX, NY = int((X1 - X0) / G) + 1, int((Y1 - Y0) / G) + 1
TW, VD, VDR = 0.3, 0.6, 0.3      # track width, via dia / drill on the finishing routes
LAYERS = {'F': pcbnew.F_Cu, 'I2': pcbnew.In2_Cu, 'B': pcbnew.B_Cu}


def mm(v): return v / 1e6


class Grid:
    """Per layer: list of obstacles (kind, geometry, net) for exact distance checks + a coarse block map."""
    def __init__(self, board):
        self.b = board
        self.obs = {k: [] for k in LAYERS}
        for t in board.GetTracks():
            n = t.GetNetname()
            if t.GetClass() == 'PCB_VIA':
                try: d = mm(t.GetWidth())
                except TypeError: d = mm(t.GetWidth(pcbnew.F_Cu))
                p = t.GetPosition()
                for k in LAYERS: self.obs[k].append(('c', (mm(p.x), mm(p.y), d / 2), n))
            else:
                s, e = t.GetStart(), t.GetEnd()
                for k, L in LAYERS.items():
                    if t.GetLayer() == L:
                        self.obs[k].append(('s', (mm(s.x), mm(s.y), mm(e.x), mm(e.y), mm(t.GetWidth()) / 2), n))
        for fp in board.GetFootprints():
            for p in fp.Pads():
                bb = p.GetBoundingBox(); n = p.GetNetname()
                r = (mm(bb.GetLeft()), mm(bb.GetTop()), mm(bb.GetRight()), mm(bb.GetBottom()))
                for k, L in LAYERS.items():
                    if p.IsOnLayer(L) or p.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH):
                        self.obs[k].append(('r', r, n))
        for z in board.Zones():
            n = z.GetNetname()
            if z.GetIsRuleArea():
                for k, L in LAYERS.items():
                    if z.IsOnLayer(L): self.obs[k].append(('z', z, '__keepout__'))
                continue
            if n == 'GND': continue
            for k, L in LAYERS.items():
                if z.IsOnLayer(L): self.obs[k].append(('z', z, n))
            if z.IsOnLayer(pcbnew.B_Cu) and '/MOT_' in n:
                self.obs['I2'].append(('z', z, '__keepout__'))      # no L3 routing over the phase bands
        # bucket index for speed
        self.bucket = {}
        for k, lst in self.obs.items():
            idx = {}
            for i, (kind, g, n) in enumerate(lst):
                x0, y0, x1, y1 = self._bb(kind, g)
                for bx in range(int(x0 // 2), int(x1 // 2) + 1):
                    for by in range(int(y0 // 2), int(y1 // 2) + 1):
                        idx.setdefault((bx, by), []).append(i)
            self.bucket[k] = idx

    @staticmethod
    def _bb(kind, g):
        if kind == 'c': return (g[0] - g[2], g[1] - g[2], g[0] + g[2], g[1] + g[2])
        if kind == 's': return (min(g[0], g[2]) - g[4], min(g[1], g[3]) - g[4], max(g[0], g[2]) + g[4], max(g[1], g[3]) + g[4])
        if kind == 'r': return g
        bb = g.GetBoundingBox(); return (mm(bb.GetLeft()), mm(bb.GetTop()), mm(bb.GetRight()), mm(bb.GetBottom()))

    def add(self, k, kind, g, n):
        self.obs[k].append((kind, g, n)); i = len(self.obs[k]) - 1
        x0, y0, x1, y1 = self._bb(kind, g)
        for bx in range(int(x0 // 2), int(x1 // 2) + 1):
            for by in range(int(y0 // 2), int(y1 // 2) + 1):
                self.bucket[k].setdefault((bx, by), []).append(i)

    def clear(self, k, x, y, r, net):
        """Circle (x, y, r) on layer k keeps the class clearance from every other-net obstacle."""
        if not (X0 + r < x < X1 - r and Y0 + r < y < Y1 - r): return False
        own = copper.clr(net) + 0.1          # +0.1 mm: grid discretisation margin
        for i in self.bucket[k].get((int(x // 2), int(y // 2)), ()):
            kind, g, n = self.obs[k][i]
            if n == net: continue
            c = max(own, copper.clr(n)) if n != '__keepout__' else 0.0
            if kind == 'c':
                if math.hypot(x - g[0], y - g[1]) < r + g[2] + c: return False
            elif kind == 's':
                if copper.seg_dist(x, y, *g[:4]) < r + g[4] + c: return False
            elif kind == 'r':
                dx = max(g[0] - x, 0, x - g[2]); dy = max(g[1] - y, 0, y - g[3])
                if math.hypot(dx, dy) < r + c: return False
            else:
                o = g.Outline(); m = r + c
                if o.Contains(pcbnew.VECTOR2I(int(x * 1e6), int(y * 1e6))): return False
                if any(o.Contains(pcbnew.VECTOR2I(int((x + dx * m) * 1e6), int((y + dy * m) * 1e6)))
                       for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (.7, .7), (-.7, .7), (.7, -.7), (-.7, -.7))):
                    return False
        # obstacles near a bucket border
        for bx in (int((x - 1.5) // 2), int((x + 1.5) // 2)):
            for by in (int((y - 1.5) // 2), int((y + 1.5) // 2)):
                if (bx, by) == (int(x // 2), int(y // 2)): continue
                for i in self.bucket[k].get((bx, by), ()):
                    kind, g, n = self.obs[k][i]
                    if n == net or kind == 'z': continue
                    c = max(own, copper.clr(n)) if n != '__keepout__' else 0.0
                    if kind == 'c' and math.hypot(x - g[0], y - g[1]) < r + g[2] + c: return False
                    if kind == 's' and copper.seg_dist(x, y, *g[:4]) < r + g[4] + c: return False
                    if kind == 'r':
                        dx = max(g[0] - x, 0, x - g[2]); dy = max(g[1] - y, 0, y - g[3])
                        if math.hypot(dx, dy) < r + c: return False
        return True

    def seg_clear(self, k, a, b, r, net, step=0.1):
        L = math.hypot(b[0] - a[0], b[1] - a[1]); n = max(1, int(L / step))
        return all(self.clear(k, a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n, r, net) for i in range(n + 1))

    def via_ok(self, p, net):
        return all(self.clear(k, p[0], p[1], VD / 2, net) for k in LAYERS)


def find_via(g, near, net, direction=None, rmin=0.6, rmax=3.5, link_from=None):
    """First clear via spot around `near` (outward along `direction` first) with a clear F.Cu link."""
    cands = []
    for rr in [rmin + 0.2 * i for i in range(int((rmax - rmin) / 0.2) + 1)]:
        for a in range(0, 360, 15):
            x = near[0] + rr * math.cos(math.radians(a)); y = near[1] + rr * math.sin(math.radians(a))
            pref = 0
            if direction:
                pref = -(math.cos(math.radians(a)) * direction[0] + math.sin(math.radians(a)) * direction[1])
            cands.append((rr + pref, (x, y)))
    for _, p in sorted(cands):
        if g.via_ok(p, net) and g.seg_clear('F', link_from or near, p, TW / 2, net):
            return p
    return None


def astar(g, k, a, b, net):
    def cell(p): return (int(round((p[0] - X0) / G)), int(round((p[1] - Y0) / G)))
    def pos(c): return (X0 + c[0] * G, Y0 + c[1] * G)
    sa, sb = cell(a), cell(b)
    r = TW / 2
    memo = {}
    def free(c):
        if c in memo: return memo[c]
        x, y = pos(c); v = g.clear(k, x, y, r, net) or c in (sa, sb)
        memo[c] = v; return v
    D = [(1, 0, 1), (-1, 0, 1), (0, 1, 1), (0, -1, 1), (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414)]
    h = lambda c: math.hypot(c[0] - sb[0], c[1] - sb[1])
    openq = [(h(sa), 0, sa, None, None)]
    came, cost = {}, {sa: 0}
    n_exp = 0
    while openq:
        f, gc, c, par, d = heapq.heappop(openq)
        if c in came: continue
        came[c] = (par, d)
        if c == sb: break
        n_exp += 1
        if n_exp > 400000: return None
        for dx, dy, w in D:
            nc = (c[0] + dx, c[1] + dy)
            if nc in came or not (0 <= nc[0] < NX and 0 <= nc[1] < NY) or not free(nc): continue
            ng = gc + w + (0.4 if d is not None and d != (dx, dy) else 0)   # bend penalty -> straight runs
            if ng < cost.get(nc, 1e18):
                cost[nc] = ng; heapq.heappush(openq, (ng + h(nc), ng, nc, c, (dx, dy)))
    if sb not in came: return None
    path = [sb]; c = sb
    while came[c][0] is not None:
        c = came[c][0]; path.append(c)
    path.reverse()
    pts = [pos(path[0])]
    for i in range(1, len(path) - 1):
        d1 = (path[i][0] - path[i - 1][0], path[i][1] - path[i - 1][1]); d2 = (path[i + 1][0] - path[i][0], path[i + 1][1] - path[i][1])
        if d1 != d2: pts.append(pos(path[i]))
    pts.append(pos(path[-1]))
    return pts


def astar_ml(g, a, b, net, layers=('F', 'I2'), via_cost=8.0, limit=3000000):
    """A* over (cell, layer): 8-direction moves inside a layer, via moves where a via fits."""
    def cell(p): return (int(round((p[0] - X0) / G)), int(round((p[1] - Y0) / G)))
    def pos(c): return (X0 + c[0] * G, Y0 + c[1] * G)
    sa, sb = cell(a), cell(b)
    r = TW / 2
    memo, vmemo = {}, {}
    def free(c, k):
        key = (c, k)
        if key not in memo:
            x, y = pos(c)
            memo[key] = (c in (sa, sb) and k == 'F') or g.clear(k, x, y, r, net)
        return memo[key]
    def via(c):
        if c not in vmemo:
            vmemo[c] = g.via_ok(pos(c), net)
        return vmemo[c]
    D = [(1, 0, 1), (-1, 0, 1), (0, 1, 1), (0, -1, 1), (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414)]
    h = lambda c: math.hypot(c[0] - sb[0], c[1] - sb[1])
    start, goal = (sa, 'F'), (sb, 'F')
    openq = [(h(sa), 0.0, start, None, None)]
    came, cost = {}, {start: 0.0}
    n = 0
    while openq:
        f, gc, st, par, d = heapq.heappop(openq)
        if st in came: continue
        came[st] = (par, d)
        if st == goal: break
        n += 1
        if n > limit: return None
        c, k = st
        for dx, dy, w in D:
            nc = (c[0] + dx, c[1] + dy)
            ns = (nc, k)
            if ns in came or not (0 <= nc[0] < NX and 0 <= nc[1] < NY) or not free(nc, k): continue
            ng = gc + w + (0.5 if d not in (None, (dx, dy)) else 0) + (0.3 if k == 'F' else 0)
            if ng < cost.get(ns, 1e18):
                cost[ns] = ng; heapq.heappush(openq, (ng + h(nc), ng, ns, st, (dx, dy)))
        for k2 in layers:
            if k2 == k: continue
            ns = (c, k2)
            if ns in came or not via(c) or not free(c, k2): continue
            ng = gc + via_cost
            if ng < cost.get(ns, 1e18):
                cost[ns] = ng; heapq.heappush(openq, (ng + h(c), ng, ns, st, None))
    if goal not in came: return None
    seq = [goal]; st = goal
    while came[st][0] is not None:
        st = came[st][0]; seq.append(st)
    seq.reverse()
    # split into layer runs, simplify collinear points
    runs, vias = [], []
    cur = [seq[0]]
    for st in seq[1:]:
        if st[1] != cur[-1][1]:
            runs.append(cur); vias.append(pos(st[0])); cur = [st]
        else:
            cur.append(st)
    runs.append(cur)
    out = []
    for run in runs:
        cells = [x[0] for x in run]
        pts = [pos(cells[0])]
        for i in range(1, len(cells) - 1):
            d1 = (cells[i][0] - cells[i - 1][0], cells[i][1] - cells[i - 1][1])
            d2 = (cells[i + 1][0] - cells[i][0], cells[i + 1][1] - cells[i][1])
            if d1 != d2: pts.append(pos(cells[i]))
        pts.append(pos(cells[-1]))
        out.append((run[0][1], pts))
    return out, vias


def clusters(board, net):
    """Connected groups of one net's pads / tracks / vias (no zones on signal nets)."""
    items = []
    for fp in board.GetFootprints():
        for p in fp.Pads():
            if p.GetNetname() == net:
                bb = p.GetBoundingBox()
                lay = 'F' if not p.IsOnLayer(pcbnew.B_Cu) or p.IsOnLayer(pcbnew.F_Cu) else 'B'
                items.append(('pad', (mm(bb.GetLeft()), mm(bb.GetTop()), mm(bb.GetRight()), mm(bb.GetBottom())),
                              (mm(p.GetPosition().x), mm(p.GetPosition().y)), 'ALL' if p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH else lay))
    for t in board.GetTracks():
        if t.GetNetname() != net: continue
        if t.GetClass() == 'PCB_VIA':
            q = (mm(t.GetPosition().x), mm(t.GetPosition().y)); items.append(('via', q, q, 'ALL'))
        else:
            lay = {pcbnew.F_Cu: 'F', pcbnew.In2_Cu: 'I2', pcbnew.B_Cu: 'B', pcbnew.In1_Cu: 'I1'}[t.GetLayer()]
            items.append(('trk', ((mm(t.GetStart().x), mm(t.GetStart().y)), (mm(t.GetEnd().x), mm(t.GetEnd().y))), mm(t.GetWidth()) / 2, lay))
    parent = list(range(len(items)))
    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a
    def pts(it):
        if it[0] == 'trk': return list(it[1])
        return [it[2]]
    def touches(a, b):
        if a[3] != 'ALL' and b[3] != 'ALL' and a[3] != b[3]: return False
        for it, other in ((a, b), (b, a)):
            if it[0] == 'pad':
                x0, y0, x1, y1 = it[1]
                if any(x0 - 0.01 <= x <= x1 + 0.01 and y0 - 0.01 <= y <= y1 + 0.01 for x, y in pts(other)): return True
        for p in pts(a):
            for q in pts(b):
                if math.hypot(p[0] - q[0], p[1] - q[1]) < 0.02: return True
        for it, other in ((a, b), (b, a)):           # T-junction: an end on the other track
            if it[0] == 'trk' and other[0] in ('trk', 'via'):
                (x1, y1), (x2, y2) = it[1]
                if any(copper.seg_dist(x, y, x1, y1, x2, y2) < it[2] for x, y in pts(other)): return True
        return False
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if touches(items[i], items[j]):
                parent[find(i)] = find(j)
    groups = {}
    for i, it in enumerate(items):
        groups.setdefault(find(i), []).append(it)
    return list(groups.values())


def endpoints(group):
    out = []
    for it in group:
        if it[0] == 'trk':
            out += [(p, it[3]) for p in it[1]]
        else:
            out.append((it[2], 'F' if it[3] in ('ALL', 'F') else it[3]))
    return out


def run(board, fan, V, MM, get_net, only=None):
    c = copper.Ctx(board, V, MM, get_net)
    g = Grid(board)
    u5 = board.FindFootprintByReference('U5')
    pads_by_net = {}
    for fp in board.GetFootprints():
        if fp.GetReference() == 'U5': continue
        for p in fp.Pads():
            pads_by_net.setdefault(p.GetNetname(), []).append(p)
    done, failed = [], []
    nets = sorted({p.GetNetname() for fp in board.GetFootprints() for p in fp.Pads()} - {'GND', '+VM', ''})
    nets = [n for n in nets if copper.netclass(n) not in ('PWR_48V', 'MOTOR_PHASE', 'GND') and not n.startswith('unconnected')]
    for net in nets:
        if only and not any(net.endswith(o) for o in only): continue
        for _ in range(3):
            gs = clusters(board, net)
            if len(gs) < 2: break
            # join the two closest groups, F.Cu end points only (pads, vias and F tracks)
            best = None
            for a in range(len(gs)):
                for b_ in range(a + 1, len(gs)):
                    for pa, la in endpoints(gs[a]):
                        for pb, lb in endpoints(gs[b_]):
                            if la != 'F' or lb != 'F': continue
                            d = math.hypot(pa[0] - pb[0], pa[1] - pb[1])
                            if best is None or d < best[0]: best = (d, pa, pb)
            if best is None:
                failed.append(net.split('/')[-1]); break
            res = astar_ml(g, best[1], best[2], net, layers=('F', 'I2', 'B'))
            if not res:                                   # try from the other end
                res = astar_ml(g, best[2], best[1], net, layers=('F', 'I2', 'B'))
                if res:
                    runs, vias = res
                    res = ([(l, p[::-1]) for l, p in runs[::-1]], vias[::-1])
                    best = (best[0], best[1], best[2])
            if not res:
                failed.append(net.split('/')[-1]); break
            runs, vias = res
            runs[0][1].insert(0, best[1]); runs[-1][1].append(best[2])
            for lay, pts in runs:
                if len(pts) >= 2:
                    c.track(pts, TW, LAYERS[lay], net, lock=False)
                    for a_, b2 in zip(pts, pts[1:]): g.add(lay, 's', (a_[0], a_[1], b2[0], b2[1], TW / 2), net)
            for v in vias:
                c.via(v, VD, VDR, net, lock=False)
                for kk in LAYERS: g.add(kk, 'c', (v[0], v[1], VD / 2), net)
            done.append(net.split('/')[-1])
    print('finish: routed', len(done), done, 'failed', failed, flush=True)
    return done, failed
