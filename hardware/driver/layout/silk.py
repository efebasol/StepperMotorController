"""Silkscreen: reference designators placed where they collide with nothing, board labels (#79).

Every reference gets 1.0 mm text (JLC rule in .kicad_dru) at the first free spot around its courtyard;
a reference that fits nowhere stays on F.Fab only (the footprint's ${REFERENCE} fab text) — dense
passives around U5 are identified on the assembly drawing, not on the silk.
"""
import pcbnew

EDGE = (100.0, 20.0, 200.0, 120.0)


def _bb(item):
    b = item.GetBoundingBox()
    return (b.GetLeft() / 1e6, b.GetTop() / 1e6, b.GetRight() / 1e6, b.GetBottom() / 1e6)


def _hit(a, b, m=0.0):
    return not (a[2] + m <= b[0] or b[2] + m <= a[0] or a[3] + m <= b[1] or b[3] + m <= a[1])


def _crt(fp):
    xs, ys = [], []
    for g in fp.GraphicalItems():
        if g.GetLayer() == pcbnew.F_CrtYd:
            x0, y0, x1, y1 = _bb(g); xs += [x0, x1]; ys += [y0, y1]
    if not xs:
        return _bb(fp)
    return (min(xs), min(ys), max(xs), max(ys))


class Silk:
    def __init__(self, board):
        self.b = board
        self.copper = []      # exposed copper (pads) + holes
        self.silk = []        # silkscreen already on the board
        for fp in board.GetFootprints():
            for p in fp.Pads():
                if p.IsOnLayer(pcbnew.F_Cu) or p.IsOnLayer(pcbnew.F_Mask):
                    self.copper.append(_bb(p))
            for g in fp.GraphicalItems():
                if g.GetLayer() == pcbnew.F_SilkS and g.IsVisible() if hasattr(g, 'IsVisible') else g.GetLayer() == pcbnew.F_SilkS:
                    self.silk.append(_bb(g))
        for d in board.GetDrawings():
            if d.GetLayer() == pcbnew.F_SilkS:
                self.silk.append(_bb(d))

    def free(self, bb, edge_m=0.7):
        x0, y0, x1, y1 = EDGE
        if bb[0] < x0 + edge_m or bb[1] < y0 + edge_m or bb[2] > x1 - edge_m or bb[3] > y1 - edge_m:
            return False
        if any(_hit(bb, c, 0.15) for c in self.copper):
            return False
        if any(_hit(bb, s, 0.1) for s in self.silk):
            return False
        return True

    def place_refs(self, big=1.2, small=1.0):
        hidden = []
        fps = sorted(self.b.GetFootprints(), key=lambda f: -(_crt(f)[2] - _crt(f)[0]) * (_crt(f)[3] - _crt(f)[1]))
        for fp in fps:
            ref = fp.GetReference()
            t = fp.Reference()
            if ref.startswith('H'):
                t.SetVisible(False); continue
            t.SetLayer(pcbnew.F_SilkS)
            sz = big if ref[0] in 'JUQ' or ref in ('C46', 'R32', 'R39', 'IC2', 'D1', 'D3') else small
            t.SetTextSize(pcbnew.VECTOR2I(pcbnew.FromMM(sz), pcbnew.FromMM(sz)))
            t.SetTextThickness(pcbnew.FromMM(0.15))
            x0, y0, x1, y1 = _crt(fp)
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            h = sz / 2 + 0.25
            cands = [(cx, y0 - h, 0), (cx, y1 + h, 0), (x0 - h, cy, 90), (x1 + h, cy, 90),
                     (x0 - 0.2 - len(ref) * sz * 0.45, cy, 0), (x1 + 0.2 + len(ref) * sz * 0.45, cy, 0),
                     (cx, y0 - h - 0.8, 0), (cx, y1 + h + 0.8, 0)]
            ok = False
            for x, y, ang in cands:
                t.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y)))
                t.SetTextAngle(pcbnew.EDA_ANGLE(ang, pcbnew.DEGREES_T)) if hasattr(t, 'SetTextAngle') else None
                t.SetVisible(True)
                bb = _bb(t)
                if self.free(bb):
                    self.silk.append(bb); ok = True; break
            if not ok:
                t.SetVisible(False); hidden.append(ref)
        return hidden

    def label(self, text, x, y, size=1.0, ang=0, layer=pcbnew.F_SilkS):
        t = pcbnew.PCB_TEXT(self.b)
        t.SetText(text); t.SetLayer(layer)
        t.SetTextSize(pcbnew.VECTOR2I(pcbnew.FromMM(size), pcbnew.FromMM(size))); t.SetTextThickness(pcbnew.FromMM(0.15))
        t.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y)))
        if ang: t.SetTextAngle(pcbnew.EDA_ANGLE(ang, pcbnew.DEGREES_T))
        if layer == pcbnew.B_SilkS: t.SetMirrored(True)
        self.b.Add(t)
        bb = _bb(t)
        if layer == pcbnew.F_SilkS:
            if not self.free(bb):
                print('label collides:', text, (x, y))
            self.silk.append(bb)
        return t


def labels(s, P):
    """Connector pinouts, polarity, rails (#79)."""
    # J5 motor: rotated 180 -> left to right pins 4..1 ; labels on the body, between the pads and the 1n caps
    for name, x in P.J5_PIN_X.items():
        s.label(name, x, 29.8, 1.0)
    s.label('MOTOR', 136.0, 26.0, 1.2)
    s.label('VM 48V', 128.6, 32.4, 1.0)
    s.label('BRAKE', 195.0, 85.6, 1.0)
    s.label('24V', 190.6, 96.0, 1.0, 90)
    s.label('BRK-', 190.6, 91.0, 1.0, 90)
    s.label('24V IN', 187.6, 102.2, 1.0)
    s.label('ENC', 158.8, 114.0, 1.0)
    s.label('LIMIT', 121.3, 110.6, 1.0)
    s.label('NUCLEO-F446ZE  docs/driver-pinout.md', 144.6, 110.0, 1.0)
    s.label('PWR LINK', 108.0, 105.6, 1.0)
    s.label('G 5V 3V3 VB FLT', 110.4, 97.0, 1.0, 90)
    s.label('SMC DRIVER  TMC5160A  Rev A', 120.0, 72.0, 1.2)


def run(board, P):
    s = Silk(board)
    labels(s, P)
    hidden = s.place_refs()
    print('refs on fab only:', ' '.join(sorted(hidden)) or '-')
