#!/usr/bin/env python3
"""CI pipeline (KiCad 10 container): netlist -> placed board + locked power copper -> Freerouting -> fill -> save.

  python3 pipeline.py <netlist.xml> <board.kicad_pcb> <freerouting.jar> <workdir>
"""
import os, sys, subprocess, shutil
import pcbnew
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build, copper

net, pcb, jar, wd = [os.path.abspath(a) for a in sys.argv[1:5]]
os.makedirs(wd, exist_ok=True)
pro = pcb.replace('.kicad_pcb', '.kicad_pro')

# 1) placement + hand-defined copper
board = build.build(net, pcb, base=pcb)
board = pcbnew.LoadBoard(pcb)          # reload so the project's net classes are attached
dsn = os.path.join(wd, 'driver.dsn'); ses = os.path.join(wd, 'driver.ses')
pcbnew.ExportSpecctraDSN(board, dsn)


def virtual_fanout(path, fan, cx=154.0, cy=86.0, half=5.2, mode='fragment'):
    """Freerouting sees the 0.5 mm-pitch U5 pads with 0.6 mm net-class clearances and cannot start from them.
    In the DSN only: move every routed U5 pin to the end of its (locked) fan-out stub and drop the stubs.
    The router then starts at the fan points; in KiCad the stubs join those points to the real pads."""
    import re
    s = open(path).read()
    i = s.index('(image "Package_QFP:TQFP-48')
    j = s.index('\n    )', i)
    img = s[i:j]
    def pin(m):
        n = int(m.group(2))
        if n not in fan:
            return m.group(0)
        fx, fy = fan[n]
        return f'(pin VFAN_U5 {n} {(fx - cx) * 1000:.1f} {-(fy - cy) * 1000:.1f})'
    img2 = re.sub(r'\(pin (\S+) (\d+) (-?[\d.]+) (-?[\d.]+)\)', pin, img)
    s = s[:i] + img2 + s[j:]
    k = s.index('    (padstack ')
    s = s[:k] + '    (padstack VFAN_U5\n      (shape (circle F.Cu 200))\n      (attach off)\n    )\n' + s[k:]
    import math
    def inside(x, y):
        return abs(x / 1000 - cx) <= half and abs(-y / 1000 - cy) <= half
    # keepout on F.Cu over the fan-out: polygon through the fan points,
    # pulled 1.0 mm towards U5; the last 1.0 mm of every stub stays in the DSN as a fixed wire, so the router
    # can leave each fan point and still keeps its clearance from the neighbouring stubs
    pts = sorted(fan.values(), key=lambda p: math.atan2(p[1] - cy, p[0] - cx))
    poly = []
    for x, y in pts:
        d = math.hypot(x - cx, y - cy); k = (d - 1.0) / d
        poly.append((cx + (x - cx) * k, cy + (y - cy) * k))
    ko = '    (keepout "u5_fanout" (polygon F.Cu 0 ' + ' '.join(f'{x * 1000:.0f} {-y * 1000:.0f}' for x, y in poly) + '))\n'
    if mode == 'fragment':
        k2 = s.index('    (rule')
        s = s[:k2] + ko + s[k2:]
    out = []; dropped = 0
    for line in s.split('\n'):
        if '(wire (path' in line and '(type fix)' in line and ')' in line.split('(path', 1)[1]:
            head, rest = line.split('(path', 1)
            body, tail = rest.split(')', 1)
            toks = body.split()
            lay, w, nums = toks[0], toks[1], toks[2:]
            pts = list(zip(nums[0::2], nums[1::2]))
            if any(inside(float(x), float(y)) for x, y in pts):
                dropped += 1
                if mode == 'full':           # 2nd pass: whole stub outside the pads stays, no fan keepout
                    keep = [(a, b_) for a, b_ in pts if not (abs(float(a) / 1000 - cx) <= 4.95 and abs(-float(b_) / 1000 - cy) <= 4.95)]
                    if len(keep) >= 2:
                        out.append(f'{head}(path {lay} {w}  ' + '  '.join(f'{a} {b_}' for a, b_ in keep) + f'){tail}')
                    continue
                (tx, ty), (fx, fy) = [(float(a), float(b)) for a, b in pts[-2:]]
                L = math.hypot(tx - fx, ty - fy)
                if L > 0 and not inside(fx, fy):
                    k = min(1.0, 1000.0 / L)        # keep the last 1.0 mm of the stub, ending at the fan point
                    out.append(f'{head}(path {lay} {w}  {fx + (tx - fx) * k:.1f} {fy + (ty - fy) * k:.1f}  {fx:.1f} {fy:.1f}){tail}')
                continue
        out.append(line)
    open(path, 'w').write('\n'.join(out))
    print(f'virtual fan-out: {len(fan)} U5 pins moved, {dropped} stub wires dropped from the DSN', flush=True)


def power_keepouts(path, board):
    """Freerouting ignores the power net classes and with them their zones (planes): it routed a gate trace
    across the BR_A rail. The two BR rails (F.Cu) become keepouts for the routed nets."""
    POWER = lambda n: n.endswith(('/BR_A', '/BR_B'))      # the BR rails: the only power copper the router crossed
    s = open(path).read()
    kos = []
    for z in board.Zones():
        if z.GetIsRuleArea() or not POWER(z.GetNetname()):
            continue
        o = z.Outline().Outline(0)
        pts = ' '.join(f'{o.CPoint(i).x / 1000:.0f} {-o.CPoint(i).y / 1000:.0f}' for i in range(o.PointCount()))
        for lay in ('F.Cu',):
            if z.IsOnLayer(pcbnew.F_Cu if lay == 'F.Cu' else pcbnew.B_Cu):
                kos.append(f'    (keepout "pwr_{len(kos)}" (polygon {lay} 0 {pts}))\n')
    k = s.index('    (rule')
    open(path, 'w').write(s[:k] + ''.join(kos) + s[k:])
    print('power keepouts:', len(kos), flush=True)


def route(board, passes, tag, mode='fragment'):
    pcbnew.ExportSpecctraDSN(board, dsn)
    virtual_fanout(dsn, copper.FAN, mode=mode)
    power_keepouts(dsn, board)
    cmd = ['java', '-jar', jar, '-de', dsn + '+' + pro + '+' + pcb, '-do', ses,
           '--gui.enabled=false', '--router.autorouter.ignore_net_classes=' + IGN,
           '--router.max_passes=' + str(passes), '--router.max_threads=4']
    print(tag, ' '.join(cmd), flush=True)
    try:
        r = subprocess.run(cmd, cwd=wd, timeout=int(os.environ.get('FR_TIMEOUT', '1200')))
        print('freerouting exit', r.returncode, flush=True)
    except subprocess.TimeoutExpired:
        print('freerouting timeout', flush=True)
    if os.path.exists(ses):
        pcbnew.ImportSpecctraSES(board, ses)
        os.replace(ses, ses + '.' + tag)

# 2) Freerouting: power, phase and GND copper is hand-made (zones + locked tracks) -> ignored.
IGN = 'PWR_48V,MOTOR_PHASE,GND'
n_locked = sum(1 for t in board.GetTracks() if t.IsLocked())
route(board, int(os.environ.get('FR_PASSES', '40')), 'pass1')
# 2nd pass from the 1st result: the full stubs (outside the pads) are obstacles instead of the fan keepout,
# so the last connections can use the space around the fan line
os.environ['FR_TIMEOUT'] = '900'
route(board, 40, 'pass2', mode='full')

# 3) import the session, keep the locked hand copper, add the outer GND fills, refill
n_after = sum(1 for t in board.GetTracks() if t.IsLocked())
print(f'locked items before/after SES import: {n_locked}/{n_after}', flush=True)
# GND is the L2 plane (+ placed vias) and power/phase/BR copper is hand-made: drop anything the router added there
rm = 0
for t in list(board.GetTracks()):
    n = t.GetNetname()
    if not t.IsLocked() and (n in ('GND', '+VM') or '/MOT_' in n or n.endswith(('/BR_A', '/BR_B'))):
        board.Remove(t); rm += 1
print('removed router copper on GND/power nets:', rm, flush=True)
if n_after < n_locked:
    # SES import replaced the copper: put the hand-made items back (same net names, deterministic)
    keep = {'+VM', 'GND'} | {n for n in (board.GetNetsByName().keys()) if 'MOT_' in str(n) or 'BR_' in str(n)}
    for t in list(board.GetTracks()):
        if t.GetNetname() in keep or t.GetNetname().endswith(('BR_A', 'BR_B')) or '/MOT_' in t.GetNetname():
            board.Remove(t)
    c = copper.Ctx(board, build.V, build.MM, build.get_net)
    copper.thermal_vias(c); copper.phase_caps(c)
    ends = copper.u5_fanout(c); copper.kelvin(c); copper.vm_taps(c, ends); copper.u5_local(c, ends); copper.rs422(c); copper.gnd_vias(c)
c = copper.Ctx(board, build.V, build.MM, build.get_net)
copper.outer_gnd_fills(c)
pcbnew.ZONE_FILLER(board).Fill(board.Zones())
board.Save(pcb)
print('saved', pcb)
