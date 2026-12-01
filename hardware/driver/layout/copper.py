"""Hand-defined copper for the driver board: everything the autorouter must NOT decide.

- power zones: VM rail (F+B), phase nodes (F) + phase bands to J5 (B), BR rails to the shunts (F)
- thermal via arrays under every DPAK tab (#72/#77) and the shunt GND ends
- TMC5160 fan-out stubs (one straight segment per pin that starts inside the U5 courtyard, so the
  0.15 mm U5 exception in .kicad_dru covers the whole stub; beyond the fan line every 0.6 mm class is spaced)
- Kelvin lines from the 22 mR shunts to the 47 R sense filters
- VM taps for VSA (U5 pin 4) and the VS filter R42
- GND vias next to every SMD GND pad (L2 is the solid GND plane)
- copper keep-outs around the M3 holes
All of it is locked, so Freerouting keeps it (DSN "protect").
"""
import math, fnmatch, json, os
import pcbnew
import place as PL

HERE = os.path.dirname(os.path.abspath(__file__))
F, B, IN1, IN2 = pcbnew.F_Cu, pcbnew.B_Cu, pcbnew.In1_Cu, pcbnew.In2_Cu

# net-class clearance (same patterns as smc_driver.kicad_pro) — used by the GND-via placer
CLASS_CLR = {'PWR_48V': .6, 'MOTOR_PHASE': .6, 'GATE': .6, 'BOOT': .6, 'HV_SIGNAL': .6, 'PWR_24V': .6}
def _patterns():
    try:
        d = json.load(open(os.path.join(HERE, '..', 'smc_driver.kicad_pro')))
        return [(p['pattern'], p['netclass']) for p in d['net_settings']['netclass_patterns']]
    except Exception:
        return []
PATTERNS = _patterns()
def netclass(name):
    for pat, cls in PATTERNS:
        if fnmatch.fnmatchcase(name, pat):
            return cls
    return 'Default'
def clr(name):
    return CLASS_CLR.get(netclass(name), 0.2)


class Ctx:
    def __init__(self, board, V, MM, get_net):
        self.b, self.V, self.MM, self.get_net = board, V, MM, get_net
        self.fps = {f.GetReference(): f for f in board.GetFootprints()}
        self.items = []   # (kind, geometry, net) for the via placer: ('seg', (x1,y1,x2,y2,w), net) / ('circ', (x,y,r), net)

    def net(self, name):
        if name in ('GND',) or name.startswith('+'):
            return self.get_net(self.b, name)
        n = self.b.FindNet(name)
        if n is None:
            for cand in ('/' + name, '/Mosfet Sheet/' + name):
                n = self.b.FindNet(cand)
                if n is not None: break
        if n is None: raise KeyError(name)
        return n

    def pad(self, ref, num):
        for p in self.fps[ref].Pads():
            if p.GetNumber() == str(num):
                return p
        raise KeyError(f'{ref}.{num}')

    def pxy(self, ref, num):
        p = self.pad(ref, num).GetPosition()
        return (p.x / 1e6, p.y / 1e6)

    def track(self, pts, w, layer, net, lock=True):
        n = self.net(net) if isinstance(net, str) else net
        for a, c in zip(pts, pts[1:]):
            t = pcbnew.PCB_TRACK(self.b)
            t.SetStart(self.V(*a)); t.SetEnd(self.V(*c)); t.SetWidth(self.MM(w)); t.SetLayer(layer); t.SetNet(n)
            t.SetLocked(lock); self.b.Add(t)
            self.items.append(('seg', (a[0], a[1], c[0], c[1], w), n.GetNetname()))

    def via(self, p, d, drill, net, lock=True):
        n = self.net(net) if isinstance(net, str) else net
        v = pcbnew.PCB_VIA(self.b)
        v.SetPosition(self.V(*p)); v.SetDrill(self.MM(drill)); v.SetNet(n)
        try: v.SetWidth(self.MM(d))
        except TypeError: v.SetWidth(pcbnew.F_Cu, self.MM(d))
        if hasattr(v, 'SetViaType'): v.SetViaType(pcbnew.VIATYPE_THROUGH)
        v.SetLocked(lock); self.b.Add(v)
        self.items.append(('circ', (p[0], p[1], d / 2), n.GetNetname()))

    def zone(self, pts, layer, net, prio, name='', full=True, min_w=0.3):
        z = pcbnew.ZONE(self.b)
        if isinstance(layer, (list, tuple)):
            ls = pcbnew.LSET()
            for l in layer: ls.AddLayer(l)
            z.SetLayerSet(ls)
        else:
            z.SetLayer(layer)
        if net is not None: z.SetNet(self.net(net) if isinstance(net, str) else net)
        ol = z.Outline(); ol.NewOutline()
        for x, y in pts: ol.Append(self.MM(x), self.MM(y))
        (z.SetAssignedPriority if hasattr(z, 'SetAssignedPriority') else z.SetPriority)(prio)
        z.SetMinThickness(self.MM(min_w))
        if full == 'none': z.SetPadConnection(pcbnew.ZONE_CONNECTION_NONE)
        elif full: z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
        else:
            z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
            z.SetThermalReliefGap(self.MM(0.4)); z.SetThermalReliefSpokeWidth(self.MM(0.5))
        if name: z.SetZoneName(name)
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        z.SetLocked(True)
        self.b.Add(z)
        return z

    def keepout(self, cx, cy, r, n=24):
        z = pcbnew.ZONE(self.b)
        try: z.SetLayerSet(pcbnew.LSET.AllCuMask())
        except TypeError: z.SetLayerSet(pcbnew.LSET.AllCuMask(4))
        z.SetIsRuleArea(True)
        z.SetDoNotAllowTracks(True); z.SetDoNotAllowVias(True)
        (z.SetDoNotAllowZoneFills if hasattr(z, 'SetDoNotAllowZoneFills') else z.SetDoNotAllowCopperPour)(True)
        z.SetDoNotAllowPads(False); z.SetDoNotAllowFootprints(False)
        ol = z.Outline(); ol.NewOutline()
        for i in range(n):
            a = 2 * math.pi * i / n
            ol.Append(self.MM(cx + r * math.cos(a)), self.MM(cy + r * math.sin(a)))
        self.b.Add(z)


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


# --------------------------------------------------------------------------------------------
def _band(X, x0, x1, top, run=None):
    """LS-tab island (X+-4.2, y 53.4..61.7) + vertical band x0..x1 up to `top`; optional horizontal run
    (xa, xb, ya, yb) at the top and the J5 pad patch is part of the run / band."""
    pts = [(X - 4.2, 61.7), (X - 4.2, 53.4), (x0, 53.4)]
    if run is None:
        pts += [(x0, top), (x1, top)]
    else:
        xa, xb, ya, yb, side = run
        if side == 'left':   # run goes left from the band (bottom edge yb), riser at xa..xa+3.8 up into the pad
            pts = [(X - 4.2, 61.7), (X - 4.2, 53.4), (x0, 53.4), (x0, yb), (xa, yb), (xa, top),
                   (xa + 3.8, top), (xa + 3.8, ya), (x1, ya)]
        else:                # run goes right from the band, then up into the pad
            pts = [(X - 4.2, 61.7), (X - 4.2, 53.4), (x0, 53.4), (x0, ya), (xb - 3.8, ya), (xb - 3.8, top),
                   (xb, top), (xb, yb), (x1, yb)]
    pts += [(x1, 58.2), (X + 4.2, 58.2), (X + 4.2, 61.7)]
    return pts

# B.Cu phase bands (#77): order left->right B2, B1, A2, A1 = J5 pins 4, 3, 2, 1 -> no crossings
BAND = {
    # B2: up the gap at 135..139, run right at y 28.8..33.0, up into pin 4 (146.5)
    'B2': lambda X: _band(X, 135.0, 139.0, 23.6, (135.0, 148.4, 28.8, 33.0, 'right')),
    # B1: straight up at 150.4..153.8 into pin 3 (151.5)
    'B1': lambda X: [(X - 4.2, 61.7), (X - 4.2, 53.4), (150.4, 53.4), (150.4, 28.6), (149.6, 27.8), (149.6, 23.6),
                     (153.4, 23.6), (153.8, 24.0), (153.8, 58.2), (X + 4.2, 58.2), (X + 4.2, 61.7)],
    # A2: up the gap at 169..173, run left at y 29.0..33.0 to 154.6, up into pin 2 (156.5)
    'A2': lambda X: _band(X, 169.0, 173.0, 23.6, (154.6, 173.0, 29.0, 33.0, 'left')),
    # A1: up the gap at 186..190 to y 24, run left at y 24.0..28.2 into pin 1 (161.5)
    'A1': lambda X: [(X - 4.2, 61.7), (X - 4.2, 53.4), (186.0, 53.4), (186.0, 28.2), (159.6, 28.2), (159.6, 23.6),
                     (190.0, 23.6), (190.0, 58.2), (X + 4.2, 58.2), (X + 4.2, 61.7)],
}


def power_zones(c):
    X0 = 104.0
    # --- VM: F.Cu rail + J1 entry + D1/C46 + every HS tab (prio 2) ---------------------------
    vm = [(115.6, 32.1), (121.0, 32.1), (121.0, 35.9), (193.2, 35.9), (193.2, 44.0), (186.6, 44.0), (186.6, 47.7),
          (113.6, 47.7), (113.6, 51.0), (104.2, 51.0), (104.2, 37.6), (115.6, 37.6)]
    c.zone(vm, F, '+VM', 2, 'VM_F')
    # --- VM on B.Cu under the rail and the HS tabs (thermal copper on L4); bands cut through it
    c.zone([(104.2, 36.4), (186.6, 36.4), (186.6, 47.7), (113.6, 47.7), (113.6, 51.0), (104.2, 51.0)], B, '+VM', 1, 'VM_B')
    # --- per half-bridge
    for k, X in PL.COLS.items():
        h = PL.HB[k]; ph = h['ph']
        # F.Cu phase node: HS source lead -> LS tab, plus a tongue into the gate gap for the BM 0R / bootstrap C
        c.zone([(X + 0.85, 48.3), (X + 3.9, 48.3), (X + 3.9, 53.6), (X + 4.2, 53.6), (X + 4.2, 61.7),
                (X - 4.2, 61.7), (X - 4.2, 59.3), (X - 6.0, 59.3), (X - 6.0, 54.3), (X - 4.2, 54.3),
                (X - 4.2, 53.6), (X + 0.85, 53.6)], F, ph, 3, ph + '_F')
        # B.Cu phase: island under the LS tab + band up its gap to J5 (vertical first, then horizontal)
        c.zone(BAND[k](X), B, ph, 3, ph + '_B')
    # --- BR rails (F.Cu): both LS sources of a coil -> shunt pad 1
    for coil, (ka, kb), sh in (('BR_B', ('B2', 'B1'), 'R32'), ('BR_A', ('A2', 'A1'), 'R39')):
        Xa, Xb = PL.COLS[ka], PL.COLS[kb]
        sx, sy = c.pxy(sh, 1)
        c.zone([(Xa + 0.85, 62.3), (Xa + 3.9, 62.3), (Xa + 3.9, 66.3), (Xb + 0.85, 66.3), (Xb + 0.85, 62.3),
                (Xb + 3.9, 62.3), (Xb + 3.9, 68.9), (sx + 0.9, 68.9), (sx + 0.9, 73.2), (sx - 1.4, 73.2),
                (sx - 1.4, 68.9), (Xa + 0.85, 68.9)], F, coil, 3, coil)


def phase_caps(c):
    """1n phase->GND caps sit under J5: short F.Cu link from the cap to its connector pin."""
    for k in PL.COLS:
        h = PL.HB[k]
        cx, cy = c.pxy(h['cf'], 1)
        c.track([(cx, cy), (cx, PL.J5_Y)], 0.8, F, h['ph'])


def thermal_vias(c):
    for k, X in PL.COLS.items():
        h = PL.HB[k]
        for ref, net, y0 in ((h['hs'], '+VM', PL.YH), (h['ls'], h['ph'], PL.YL)):
            for dx in (-1.9, 0.0, 1.9):
                for dy in (-4.3, -1.9):
                    c.via((X + dx, y0 + dy), 0.8, 0.4, net)
    # rail stitching F<->B (VM)
    for x in (110.0, 106.2, 117.0, 124.0):
        c.via((x, 46.4 if x > 112 else 49.8), 0.8, 0.4, '+VM')
    # TMC5160 exposed pad: 3x3 GND vias 0.6/0.3 (the library ThermalVias variant uses 0.2 mm drills,
    # below the board's 0.3 mm minimum)
    ux, uy = PL.U5_POS
    for dx in (-1.5, 0.0, 1.5):
        for dy in (-1.5, 0.0, 1.5):
            c.via((ux + dx, uy + dy), 0.6, 0.3, 'GND')
    # shunt GND ends: via row on the outer side of pad 2
    for sh in ('R32', 'R39'):
        x, y = c.pxy(sh, 2)
        for dy in (-1.1, 0.0, 1.1):
            c.via((x + 1.3, y + dy), 0.6, 0.3, 'GND')
        c.track([(x, y), (x + 1.3, y)], 1.2, F, 'GND')


# --------------------------------------------------------------------------------------------
FAN_OVERRIDE = {1: (145.6, 79.2), 2: (144.5, 80.4), 36: (162.9, 78.9), 35: (163.6, 80.3), 33: (162.4, 83.4)}   # per-pin fan points for the 0.6 mm-class corner pins (tuned with fan_margin())
FAN = {}   # U5 pin number -> fan point (x, y); filled by u5_fanout, used by pipeline.py for the DSN


def u5_fanout(c):
    """One straight stub per U5 pin, from the pad centre to a fan point 3 mm out (pitch 1.1 mm)."""
    fp = c.fps['U5']
    cx, cy = PL.U5_POS
    L, PITCHF = 3.0, 1.1
    gnd_inward = {'6', '11', '12', '19', '21', '30'}
    ends = {}
    for p in fp.Pads():
        num = p.GetNumber()
        if not num or num == '49':
            continue
        n = int(num)
        x, y = p.GetPosition().x / 1e6, p.GetPosition().y / 1e6
        net = p.GetNetname()
        if num in gnd_inward:
            # short stub into the exposed pad (GND)
            tx = min(max(x, cx - 2.2), cx + 2.2); ty = min(max(y, cy - 2.2), cy + 2.2)
            c.track([(x, y), (tx, ty)], 0.25, F, net)
            continue
        side = (n - 1) // 12          # 0 left, 1 bottom, 2 right, 3 top
        i = (n - 1) % 12
        Li = L + 1.5 * abs(i - 5.5) / 5.5   # corner stubs run longer -> shallower angle -> neighbours keep > 0.15
        if side == 3:                     # gate side: all 12 pins are 0.6 mm classes -> flat fan line 5.5 mm out,
            Li, PITCHF_ = 5.5, 1.25       # 1.25 mm pitch: every fan point stays >= 0.93 mm from its neighbours' stubs
        else:
            PITCHF_ = PITCHF
        if side == 0:   fx, fy = x - Li, cy + (i - 5.5) * PITCHF
        elif side == 1: fx, fy = cx + (i - 5.5) * PITCHF, y + Li
        elif side == 2: fx, fy = x + Li, cy - (i - 5.5) * PITCHF
        else:           fx, fy = cx - (i - 5.5) * PITCHF_, y - Li
        if n == 4:                       # VSA (+VM): the stub itself runs to the VM via, so all of it is in the U5 exception
            fx, fy = 144.0, 83.7
        if n in FAN_OVERRIDE:
            fx, fy = FAN_OVERRIDE[n]
        if n == 34:                      # VCP: fan point moved out to where its run to C27 starts
            fx, fy = 163.2, 81.9
        if n == 3:                       # 12VOUT: stub bends up-left first, clear of the VSA via, then to C21
            fx, fy = 146.0, 82.65
        if n == 5:                       # 5VOUT: stub straight onto the cap pad (below the VSA via)
            fx, fy = c.pxy('C25', 1)
        if n in (31, 32):                # CPO / CPI: stub straight onto the charge-pump cap C28
            fx, fy = c.pxy('C28', 2 if n == 31 else 1)
        # straight along the pad to just past its tip (still inside the courtyard), then diagonal to the fan point
        ux, uy = [(-1, 0), (0, 1), (1, 0), (0, -1)][side]
        tx, ty = cx + ux * 5.05 if ux else x, cy + uy * 5.05 if uy else y
        c.track([(x, y), (tx, ty), (fx, fy)], 0.2, F, net)
        ends[n] = (fx, fy)
    FAN.clear(); FAN.update(ends)
    return ends


def fan_margin(board, fan, need=0.9):
    """Distance from every 0.6-class fan point to other-net copper (centre to edge). A router track
    (<= 0.4 mm) can leave the point only if this is >= 0.6 + 0.2."""
    u5 = board.FindFootprintByReference('U5')
    bad = []
    for p in u5.Pads():
        if not p.GetNumber() or int(p.GetNumber()) not in fan: continue
        net = p.GetNetname()
        if clr(net) < 0.6 or net == '+VM': continue
        fx, fy = fan[int(p.GetNumber())]
        best = 9
        for t in board.GetTracks():
            if t.GetNetname() == net or t.GetLayer() != F or t.GetClass() != 'PCB_TRACK': continue
            d = seg_dist(fx, fy, t.GetStart().x / 1e6, t.GetStart().y / 1e6, t.GetEnd().x / 1e6, t.GetEnd().y / 1e6) - t.GetWidth() / 2e6
            best = min(best, d)
        for fp in board.GetFootprints():
            for q in fp.Pads():
                if q.GetNetname() == net or not q.IsOnLayer(F): continue
                bb = q.GetBoundingBox()
                dx = max(bb.GetLeft() / 1e6 - fx, 0, fx - bb.GetRight() / 1e6); dy = max(bb.GetTop() / 1e6 - fy, 0, fy - bb.GetBottom() / 1e6)
                best = min(best, math.hypot(dx, dy))
        if best < need: bad.append((int(p.GetNumber()), net.split('/')[-1], round(best, 3)))
    return bad


def kelvin(c):
    """Shunt -> sense filter, both legs from the inner pad edges, run as a pair. BR legs keep 0.6 mm."""
    # coil B on F.Cu: R32 (BR_B pad1 left, GND pad2 right) -> R33 (GND, upper) / R34 (BR_B, lower)
    b1 = c.pxy('R32', 1); b2 = c.pxy('R32', 2)
    k_br = c.pxy('R34', 2); k_g = c.pxy('R33', 2)
    xb, xg = 136.9, 137.75
    c.track([(b1[0] + 0.4, b1[1]), (b1[0] + 0.4, b1[1] + 1.2), (xb, b1[1] + 1.8), (xb, k_br[1] - 0.9),
             (xb + 0.9, k_br[1]), k_br], 0.25, F, 'BR_B')
    c.track([(b2[0] - 0.4, b2[1]), (b2[0] - 0.4, b2[1] + 1.2), (xg + 0.4, b2[1] + 4.6), (xg, b2[1] + 5.0),
             (xg, k_g[1] - 0.4), (xg + 0.4, k_g[1]), k_g], 0.25, F, 'GND')
    # coil A: R39 -> R38 (GND, upper) / R37 (BR_A, lower); down to vias, B.Cu pair to the left, vias at the filter
    a1 = c.pxy('R39', 1); a2 = c.pxy('R39', 2)
    k_bra = c.pxy('R37', 2); k_ga = c.pxy('R38', 2)
    ya_g, ya_b = 75.4, 76.6                    # B.Cu run: GND upper, BR lower
    va_b = (a1[0] + 0.6, ya_b); va_g = (a2[0] - 0.6, ya_g)
    c.track([(a1[0] + 0.4, a1[1]), (a1[0] + 0.6, a1[1] + 1.2), va_b], 0.25, F, 'BR_A')
    c.track([(a2[0] - 0.4, a2[1]), (a2[0] - 0.6, a2[1] + 1.2), va_g], 0.25, F, 'GND')
    c.via(va_b, 0.6, 0.3, 'BR_A'); c.via(va_g, 0.6, 0.3, 'GND')
    xg2, xb2 = 139.0, 140.2                    # GND turns down first (left), BR continues further (right)
    c.track([va_g, (xg2, ya_g), (xg2, k_ga[1])], 0.25, B, 'GND')
    c.track([va_b, (xb2, ya_b), (xb2, k_bra[1])], 0.25, B, 'BR_A')
    c.via((xg2, k_ga[1]), 0.6, 0.3, 'GND'); c.via((xb2, k_bra[1]), 0.6, 0.3, 'BR_A')
    c.track([(xg2, k_ga[1]), k_ga], 0.25, F, 'GND')
    c.track([(xb2, k_bra[1]), k_bra], 0.25, F, 'BR_A')


def rs422(c):
    """Encoder pairs (#78): coupled at 0.2/0.2 where they can be, termination + fail-safe bias at the
    receiver. Pair A must cross once (J9: A+ left, A- right; AM26LV32: 1B=A- left, 1A=A+ right) -> A- runs
    on B.Cu from J9 to a via. P/N segments are either coupled or not parallel (diff-pair gap rule)."""
    W = 0.2
    # pair A ------------------------------------------------------------------------------------
    P, N = 'ENC_A_P', 'ENC_A_N'
    c.track([(166.5, 115.4), (166.5, 112.8), (167.4, 111.9), (167.4, 109.3), (168.2, 108.0)], W, F, P)
    c.track([(166.5, 112.8), c.pxy('R58', 1)], W, F, P)                                    # bias A+ -> 3V3
    c.track([(168.2, 108.0), (167.4, 107.5), (167.4, 103.9), (167.82, 103.42)], W, F, P)
    c.track([(169.0, 115.4), (169.0, 114.0), (166.4, 111.4)], W, B, N)                      # crossover on B.Cu
    c.via((166.4, 111.4), 0.6, 0.3, N)
    c.track([(166.4, 111.4), (167.0, 110.6), (167.0, 109.3), (166.2, 108.0)], W, F, N)
    c.track([(166.2, 108.0), c.pxy('R60', 1)], W, F, N)                                     # bias A- -> GND
    c.track([(166.2, 108.0), (167.0, 107.5), (167.0, 103.9), (166.56, 103.42)], W, F, N)
    # pair B ------------------------------------------------------------------------------------
    P, N = 'ENC_B_P', 'ENC_B_N'
    c.track([(171.5, 115.4), (173.3, 113.6), (173.3, 109.3), (172.5, 108.0)], W, F, P)
    c.track([(171.5, 114.6), c.pxy('R59', 1)], W, F, P)                                    # bias B+ -> 3V3
    c.track([(172.5, 108.0), (173.3, 107.5), (173.3, 103.9), (172.91, 103.42)], W, F, P)
    c.track([(174.0, 115.4), (173.7, 115.1), (173.7, 109.3), (174.5, 108.0)], W, F, N)
    c.track([(174.5, 108.0), c.pxy('R61', 1)], W, F, N)                                     # bias B- -> GND
    c.track([(174.5, 108.0), (173.7, 107.5), (173.7, 103.9), (174.18, 103.42)], W, F, N)


def u5_local(c, ends):
    """Short U5-side links next to the fan-out: VCP to C27, the VS_TMC row C27 - C19 - C36 - R42."""
    c.track([ends[3], c.pxy('C21', 1)], 0.3, F, '/12VOUT')
    vcc = ends[29]; p26 = c.pxy('C26', 1)                       # VCC: under the CPO stub, down to C26
    c.track([vcc, (162.6, vcc[1] + 1.03), (162.6, p26[1] - 0.6), (163.2, p26[1]), p26], 0.3, F, 'Net-(U5-VCC)')
    vcp = ends[34]; p1 = c.pxy('C27', 1)
    c.track([vcp, (p1[0] - 0.6, p1[1]), p1], 0.3, F, '/BOOT_VCP')
    vs = ends[33]; a = c.pxy('C27', 2); b19 = c.pxy('C19', 1); b36 = c.pxy('C36', 1); r = c.pxy('R42', 1)
    c.track([vs, (a[0] - 0.6, vs[1]), a], 0.3, F, '/VS_TMC')
    c.track([a, (a[0] + 1.2, a[1]), (b19[0] - 0.6, b19[1]), b19, b36, (r[0] - 0.6, b36[1]), r], 0.3, F, '/VS_TMC')


def vm_taps(c, ends):
    # VSA (U5 pin 4): fan point -> via between C21/C25 -> B.Cu down and around the sense filters -> up the
    # free left side into VM_B. Thin (0.4) - VSA draws mA; the 0.6 mm clearance is what matters (outer layers only).
    vx, fy = ends[4]
    c.via((vx, fy), 0.6, 0.3, '+VM')
    c.track([(vx, fy), (147.4, fy + 3.0), (147.4, 100.6), (146.4, 101.6), (121.2, 101.6), (121.2, 47.0)], 0.4, B, '+VM')
    # R42 (VM -> VS_TMC): F.Cu spur down the free right edge (right of the A1 band, which is on B.Cu),
    # via at the bottom, B.Cu across to R42
    rx, ry = c.pxy('R42', 2)
    c.track([(192.2, 43.0), (192.2, ry)], 0.4, F, '+VM')   # R42 pad 2 (VM) is the upper pad
    c.via((192.2, ry), 0.6, 0.3, '+VM')
    c.track([(192.2, ry), (rx + 1.4, ry)], 0.4, B, '+VM')
    c.via((rx + 1.4, ry), 0.6, 0.3, '+VM')
    c.track([(rx + 1.4, ry), (rx, ry)], 0.4, F, '+VM')


def seg_dist(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    t = 0 if L2 == 0 else max(0, min(1, ((px - x1) * dx + (py - y1) * dy) / L2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def gnd_vias(c, skip=('U5', 'R32', 'R39', 'R33', 'R38')):
    """A GND via (0.6/0.3) next to every SMD GND pad, in the first free direction."""
    gnd = c.net('GND')
    pads = []
    for fp in c.b.GetFootprints():
        for p in fp.Pads():
            bb = p.GetBoundingBox()
            pads.append((fp.GetReference(), p, p.GetNetname(), bb.GetLeft() / 1e6, bb.GetTop() / 1e6, bb.GetRight() / 1e6, bb.GetBottom() / 1e6))
    zones = []
    for z in c.b.Zones():
        if z.GetIsRuleArea() or z.GetNetname() in ('GND', '+VM'): continue
        zones.append((z, z.GetNetname()))
    holes = [(104, 24), (196, 24), (196, 116)]

    def free(x, y, r, own):
        if not (101.0 < x < 199.0 and 21.0 < y < 119.0): return False
        for hx, hy in holes:
            if math.hypot(x - hx, y - hy) < 1.6 + 2.0 + r + 0.05: return False
        for ref, p, n, x0, y0, x1, y1 in pads:
            if p is own: continue
            need = r + max(clr(n), 0.2) + 0.02 if n != 'GND' else r + 0.25
            dx = max(x0 - x, 0, x - x1); dy = max(y0 - y, 0, y - y1)
            if math.hypot(dx, dy) < need: return False
        for kind, g, n in c.items:
            need = (max(clr(n), 0.2) if n != 'GND' else 0.25) + r
            if kind == 'seg':
                if seg_dist(x, y, *g[:4]) < need + g[4] / 2: return False
            else:
                if math.hypot(x - g[0], y - g[1]) < need + g[2]: return False
        for z, n in zones:
            o = z.Outline(); q = c.V(x, y); m = c.MM(r + max(clr(n), 0.2))
            if o.Contains(q) or any(o.Contains(c.V(x + dx * (r + max(clr(n), 0.2)), y + dy * (r + max(clr(n), 0.2))))
                                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (.7, .7), (-.7, .7), (.7, -.7), (-.7, -.7))):
                return False
        return True

    placed = 0; failed = []
    for fp in c.b.GetFootprints():
        ref = fp.GetReference()
        if ref.startswith('H') or ref in skip: continue
        for p in fp.Pads():
            if p.GetNetname() != 'GND' or p.GetAttribute() != pcbnew.PAD_ATTRIB_SMD: continue
            px, py = p.GetPosition().x / 1e6, p.GetPosition().y / 1e6
            fx, fy = fp.GetPosition().x / 1e6, fp.GetPosition().y / 1e6
            ang0 = math.atan2(py - fy, px - fx)
            sx, sy = p.GetBoundingBox().GetWidth() / 2e6, p.GetBoundingBox().GetHeight() / 2e6
            ok = False
            for dist in (0.0, 0.6, 1.2):
                for k in range(16):
                    a = ang0 + (k // 2 + (k % 2) * 0.5) * (math.pi / 4) * (1 if k % 4 < 2 else -1)
                    ex = px + math.cos(a) * (sx + 0.55 + dist); ey = py + math.sin(a) * (sy + 0.55 + dist)
                    if free(ex, ey, 0.3, p):
                        c.track([(px, py), (ex, ey)], 0.4, F, gnd)
                        c.via((ex, ey), 0.6, 0.3, gnd)
                        ok = True; placed += 1; break
                if ok: break
            if not ok: failed.append(f'{ref}.{p.GetNumber()}')
    print(f'GND vias: {placed} placed, failed: {failed}')


def gnd_planes(c):
    """L2 solid GND, L3 GND fill (lowest priority), outer GND fills. Added after routing too."""
    o = rect(100.3, 20.3, 199.7, 119.7)
    c.zone(o, IN1, 'GND', 0, 'GND_L2', full=False)
    c.zone(o, IN2, 'GND', 0, 'GND_L3', full='none')


def outer_gnd_fills(c):
    o = rect(100.3, 20.3, 199.7, 119.7)
    c.zone(o, F, 'GND', 0, 'GND_L1', full='none')
    c.zone(o, B, 'GND', 0, 'GND_L4', full='none')


def hole_keepouts(c):
    for x, y in ((104.0, 24.0), (196.0, 24.0), (196.0, 116.0)):
        c.keepout(x, y, 3.7)


def run(board, V, MM, get_net, stage='pre'):
    c = Ctx(board, V, MM, get_net)
    hole_keepouts(c)
    gnd_planes(c)
    power_zones(c)
    thermal_vias(c)
    phase_caps(c)
    ends = u5_fanout(c)
    kelvin(c)
    vm_taps(c, ends)
    u5_local(c, ends)
    rs422(c)
    gnd_vias(c)
    if stage == 'final':
        outer_gnd_fills(c)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    return c
