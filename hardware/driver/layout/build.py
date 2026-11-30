#!/usr/bin/env python3
"""Build the driver board layout from the schematic netlist (scripted, reproducible).

Usage: python3 build.py <netlist.xml> <out.kicad_pcb> [--base existing.kicad_pcb]

Runs with KiCad 10 (CI, final file) and KiCad 7 (local preview). Steps:
  1. footprints from the libraries, refs/values/fields/UUID paths from the netlist (F8 equivalent)
  2. placement from place.py
  3. outline, M3 holes, keep-outs
  4. power copper (zones), thermal vias, Kelvin lines, GND stitching (copper.py)
"""
import os, sys, xml.etree.ElementTree as ET
import pcbnew
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import place

MM = pcbnew.FromMM
def V(x, y): return pcbnew.VECTOR2I(MM(x), MM(y))

KV = int(pcbnew.Version().split('.')[0])
REPO_LIB = os.path.normpath(os.path.join(HERE, '..', '..', 'lib', 'footprints'))
SYS_FP = os.environ.get('KICAD_FP_DIR', '/usr/share/kicad/footprints')
LIBS = {'Step Motor Controller': REPO_LIB, 'JLCImport': os.path.join(HERE, '..', 'JLCImport.pretty')}

BOARD = (100.0, 20.0, 200.0, 120.0)
HOLES = {"H1": (104.0, 24.0), "H2": (196.0, 24.0), "H3": (196.0, 116.0)}   # same corners as the power board


def lib_path(nick):
    return LIBS.get(nick) or os.path.join(SYS_FP, nick + '.pretty')


def read_netlist(path):
    root = ET.parse(path).getroot()
    comps = []
    for c in root.find('components'):
        props = {p.get('name'): p.get('value') for p in c.findall('property')}
        fields = {f.get('name'): (f.text or '') for f in c.find('fields')} if c.find('fields') is not None else {}
        sp = c.find('sheetpath')
        comps.append(dict(ref=c.get('ref'), value=c.findtext('value'), fp=c.findtext('footprint'),
                          fields=fields, props=props, sheet_names=sp.get('names'), sheet_ts=sp.get('tstamps'),
                          ts=c.findtext('tstamps').split()[0]))
    pins = {}
    for n in root.find('nets'):
        name = n.get('name')
        if name.startswith(('Net-(', 'unconnected-(')):
            name = name.replace('/', '{slash}')     # KiCad escapes '/' inside pin-derived net names
        for node in n:
            pins[(node.get('ref'), node.get('pin'))] = name
    return comps, pins


def get_net(board, name):
    ni = board.FindNet(name)
    if ni is None:
        ni = pcbnew.NETINFO_ITEM(board, name)
        board.Add(ni)
    return ni


def add_fp(board, lib, name, ref, value, pos, rot):
    fp = pcbnew.FootprintLoad(lib_path(lib), name)
    if fp is None:
        raise SystemExit(f'footprint not found: {lib}:{name}')
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    fp.SetReference(ref)
    fp.SetValue(value)
    board.Add(fp)
    fp.SetPosition(V(*pos))
    fp.SetOrientationDegrees(rot)
    return fp


def build(netlist, out, base=None):
    comps, pins = read_netlist(netlist)
    if base and os.path.exists(base):
        # keep only the header / stackup / setup of the existing board (removing hundreds of items through the
        # python bindings segfaults KiCad 10): cut the file before the first board item
        txt = open(base).read()
        cut = min([i for i in (txt.find('\n\t(' + k) for k in ('net ', 'footprint', 'gr_', 'segment', 'via', 'arc', 'zone',
                                                             'embedded_fonts', 'generator ', 'group', 'dimension', 'image', 'text'))
                   if i > txt.find('(setup')] or [len(txt) - 2])
        # same base name next to a copy of the project file, so KiCad loads the net classes / rules with it
        import tempfile, shutil
        tdir = tempfile.mkdtemp()
        stem = os.path.splitext(os.path.basename(base))[0]
        tmp = os.path.join(tdir, stem + '.kicad_pcb')
        open(tmp, 'w').write(txt[:cut] + '\n\t(embedded_fonts no)\n)\n')
        for ext in ('.kicad_pro', '.kicad_dru'):
            src = os.path.splitext(base)[0] + ext
            if os.path.exists(src): shutil.copy(src, os.path.join(tdir, stem + ext))
        board = pcbnew.LoadBoard(tmp)
    else:
        board = pcbnew.NewBoard(out)
        board.SetCopperLayerCount(4)

    missing = []
    for c in comps:
        lib, name = c['fp'].split(':', 1)
        pos = place.P.get(c['ref'])
        if pos is None:
            missing.append(c['ref']); pos = (210.0 + 4 * (len(missing) % 10), 30.0 + 5 * (len(missing) // 10), 0)
        fp = add_fp(board, lib, name, c['ref'], c['value'], pos[:2], pos[2])
        # schematic link (parity): KIID path = sheet tstamps + symbol uuid
        fp.SetPath(pcbnew.KIID_PATH(c['sheet_ts'] + c['ts']))
        if hasattr(fp, 'SetSheetname'):
            fp.SetSheetname(c['props'].get('Sheetname', ''))
            fp.SetSheetfile(c['props'].get('Sheetfile', ''))
        for k, v in c['fields'].items():
            if k in ('Footprint', 'Datasheet', 'Description', 'Reference', 'Value'):
                continue
            fp.SetField(k, v) if hasattr(fp, 'SetField') else None
            f = fp.GetFieldByName(k) if hasattr(fp, 'GetFieldByName') else None
            if f is not None: f.SetVisible(False)
        if hasattr(fp, 'SetField'):
            for k in ('Datasheet', 'Description'):
                if c['fields'].get(k):
                    fp.SetField(k, c['fields'][k])
        fields = fp.GetFields() if hasattr(fp, 'GetFields') else [fp.Value()]   # KiCad 7 preview: no extra fields
        for f in fields:
            nm = f.GetName() if hasattr(f, 'GetName') else 'Value'
            if f is None or nm == 'Reference':
                continue
            f.SetVisible(False) if nm != 'Value' else None
            f.SetLayer(pcbnew.F_Fab)
        for pad in fp.Pads():
            n = pins.get((c['ref'], pad.GetNumber()))
            if n: pad.SetNet(get_net(board, n))
        fp.Reference().SetVisible(True)
    if missing:
        print('NOT PLACED:', ' '.join(missing))

    # mounting holes (board only, not in the schematic)
    for ref, (x, y) in HOLES.items():
        fp = add_fp(board, 'MountingHole', 'MountingHole_3.2mm_M3', ref, 'MountingHole_M3', (x, y), 0)
        fp.SetBoardOnly(True); fp.SetExcludedFromBOM(True); fp.SetExcludedFromPosFiles(True)
        fp.Reference().SetVisible(False); fp.Value().SetLayer(pcbnew.F_Fab); fp.Value().SetVisible(False)

    outline(board)
    j1_polarity(board)
    import copper
    copper.run(board, V, MM, get_net)
    import silk
    silk.run(board, place)
    board.Save(out)
    return board


def j1_polarity(board):
    """#76: the library XT30 footprint prints '-' next to pad 1 and '+' next to pad 2. On this board pad 1 is
    +VM, so drop the footprint's own marks and put board texts next to the pads by net."""
    fp = board.FindFootprintByReference('J1')
    for g in list(fp.GraphicalItems()):
        if g.GetClass() in ('PCB_TEXT', 'FP_TEXT') and g.GetText() in ('+', '-'):
            fp.Remove(g)
    for p in fp.Pads():
        n = p.GetNetname()
        if n not in ('+VM', 'GND'): continue
        t = pcbnew.PCB_TEXT(board)
        t.SetText('+' if n == '+VM' else '−')
        pos = p.GetPosition()
        t.SetPosition(pcbnew.VECTOR2I(pos.x + (MM(3.0) if n == '+VM' else -MM(3.0)), pos.y))
        t.SetLayer(pcbnew.F_SilkS); t.SetTextSize(pcbnew.VECTOR2I(MM(2.0), MM(2.0))); t.SetTextThickness(MM(0.3))
        board.Add(t)


def outline(board):
    x0, y0, x1, y1 = BOARD
    r = 2.0
    def seg(a, b):
        s = pcbnew.PCB_SHAPE(board); s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(V(*a)); s.SetEnd(V(*b)); s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(MM(0.1)); board.Add(s)
    def arc(c, start, deg):
        s = pcbnew.PCB_SHAPE(board); s.SetShape(pcbnew.SHAPE_T_ARC)
        s.SetCenter(V(*c)); s.SetStart(V(*start)); s.SetArcAngleAndEnd(pcbnew.EDA_ANGLE(deg, pcbnew.DEGREES_T))
        s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(MM(0.1)); board.Add(s)
    seg((x0 + r, y0), (x1 - r, y0)); seg((x1, y0 + r), (x1, y1 - r))
    seg((x1 - r, y1), (x0 + r, y1)); seg((x0, y1 - r), (x0, y0 + r))
    arc((x0 + r, y0 + r), (x0, y0 + r), 90); arc((x1 - r, y0 + r), (x1 - r, y0), 90)
    arc((x1 - r, y1 - r), (x1, y1 - r), 90); arc((x0 + r, y1 - r), (x0 + r, y1), 90)


if __name__ == '__main__':
    a = sys.argv[1:]
    base = a[a.index('--base') + 1] if '--base' in a else None
    build(a[0], a[1], base)
