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

# 2) Freerouting: power, phase and GND copper is hand-made (zones + locked tracks) -> ignored
IGN = 'PWR_48V,MOTOR_PHASE,GND'
cmd = ['java', '-jar', jar, '-de', dsn + '+' + pro + '+' + pcb, '-do', ses,
       '--gui.enabled=false', '--router.autorouter.ignore_net_classes=' + IGN,
       '--router.max_passes=' + os.environ.get('FR_PASSES', '60'),
       '--router.max_threads=4']
print(' '.join(cmd), flush=True)
r = subprocess.run(cmd, cwd=wd, timeout=int(os.environ.get('FR_TIMEOUT', '2400')))
print('freerouting exit', r.returncode, flush=True)

# 3) import the session, keep the locked hand copper, add the outer GND fills, refill
n_locked = sum(1 for t in board.GetTracks() if t.IsLocked())
pcbnew.ImportSpecctraSES(board, ses)
n_after = sum(1 for t in board.GetTracks() if t.IsLocked())
print(f'locked items before/after SES import: {n_locked}/{n_after}', flush=True)
if n_after < n_locked:
    # SES import replaced the copper: put the hand-made items back (same net names, deterministic)
    keep = {'+VM', 'GND'} | {n for n in (board.GetNetsByName().keys()) if 'MOT_' in str(n) or 'BR_' in str(n)}
    for t in list(board.GetTracks()):
        if t.GetNetname() in keep or t.GetNetname().endswith(('BR_A', 'BR_B')) or '/MOT_' in t.GetNetname():
            board.Remove(t)
    c = copper.Ctx(board, build.V, build.MM, build.get_net)
    copper.thermal_vias(c); copper.phase_caps(c)
    ends = copper.u5_fanout(c); copper.kelvin(c); copper.vm_taps(c, ends); copper.gnd_vias(c)
c = copper.Ctx(board, build.V, build.MM, build.get_net)
copper.outer_gnd_fills(c)
pcbnew.ZONE_FILLER(board).Fill(board.Zones())
board.Save(pcb)
print('saved', pcb)
