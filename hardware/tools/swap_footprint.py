#!/usr/bin/env python3
"""Swap one footprint on a board for another library footprint, keeping position, rotation, side, nets,
schematic link, fields and the reference text placement (KiCad 10 python, used from CI).

  python3 swap_footprint.py <board.kicad_pcb> <REF> <Lib:Footprint> [value] [LCSC]
"""
import sys, os
import pcbnew

pcb, ref, fpid = sys.argv[1:4]
value = sys.argv[4] if len(sys.argv) > 4 else None
lcsc = sys.argv[5] if len(sys.argv) > 5 else None
b = pcbnew.LoadBoard(pcb)
old = b.FindFootprintByReference(ref)
lib, name = fpid.split(':', 1)
new = pcbnew.FootprintLoad(os.path.join(os.environ.get('KICAD_FP_DIR', '/usr/share/kicad/footprints'), lib + '.pretty'), name)
new.SetFPID(pcbnew.LIB_ID(lib, name))
b.Add(new)
new.SetPosition(old.GetPosition())
new.SetOrientation(old.GetOrientation())
new.SetReference(old.GetReference())
new.SetValue(value or old.GetValue())
new.SetPath(old.GetPath())
new.SetSheetname(old.GetSheetname()); new.SetSheetfile(old.GetSheetfile())
def field(fp, name):
    for f in fp.GetFields():
        if f.GetName() == name:
            return f
    return None


for f in old.GetFields():
    n = f.GetName()
    if n in ('Reference', 'Value', 'Footprint'):
        continue
    new.SetField(n, f.GetText())
    nf = field(new, n)
    if nf: nf.SetVisible(f.IsVisible()); nf.SetLayer(f.GetLayer())
if lcsc:
    new.SetField('LCSC', lcsc)
    d, l = field(new, 'Description'), field(old, 'LCSC')
    if d and l and d.GetText() == l.GetText():
        new.SetField('Description', lcsc)
r_old, r_new = old.Reference(), new.Reference()
r_new.SetPosition(r_old.GetPosition()); r_new.SetTextAngle(r_old.GetTextAngle()); r_new.SetVisible(r_old.IsVisible())
r_new.SetLayer(r_old.GetLayer()); r_new.SetTextSize(r_old.GetTextSize()); r_new.SetTextThickness(r_old.GetTextThickness())
nets = {p.GetNumber(): p.GetNet() for p in old.Pads()}
for p in new.Pads():
    if p.GetNumber() in nets:
        p.SetNet(nets[p.GetNumber()])
b.Remove(old)
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
b.Save(pcb)
print(f'{ref}: -> {fpid}', 'value', new.GetValue(), 'pads', [(p.GetNumber(), p.GetNetname()) for p in new.Pads()])
