"""Driver board placement table (KiCad mm, board = X 100..200, Y 20..120).

Coordinates are footprint origins. rot = degrees (KiCad, CCW positive on screen).
Floorplan (#76):
  top    : J1 VM in (top-left) -> C46 bulk -> VM rail (F.Cu) -> 4 half-bridge columns -> J5 motor (top edge)
  middle : BR rails + shunts under the bridge, TMC5160 (U5) under the bridge with its gate side (pins 35-48, 1-2) up
  bottom : logic — J7 Nucleo header (bottom edge), J9 encoder + IC2 (bottom right), J6 limit (bottom left),
           J4 power-board link (left edge), brake block J2/J8/Q10/D3 (right edge)
"""

# ---- bridge geometry -------------------------------------------------------
PITCH = 17.0
# Column order left -> right = J5 pin order 4,3,2,1 (J5 rotated 180) -> the phase bands on B.Cu never cross.
COLS = {"B2": 128.5, "B1": 145.5, "A2": 162.5, "A1": 179.5}
YH = 46.5           # high-side DPAK origin (tab up = VM rail). Tab 40.7..47.5, leads 49.2..52.2
YL = 60.2           # low-side DPAK origin. Tab (phase) 54.4..61.2, leads 62.9..65.9
U5_POS = (154.0, 86.0)
J5_Y = 26.0
J5_PIN_X = {"A1": 161.5, "A2": 156.5, "B1": 151.5, "B2": 146.5}   # J5 rot 180 -> pin1 at x=161.5
BAND_X = {k: x + 8.5 for k, x in COLS.items()}                       # phase band (B.Cu) in the gap right of each column

# per half-bridge: HS FET, LS FET, HS gate R, LS gate R, BM 0R, bootstrap C, 470n VM cap, 1n phase cap, phase net
HB = {
    "B2": dict(hs="Q1", ls="Q4", rgh="R20", rgl="R30", rbm="R44", cb="C32", cvm="C31", cf="C43", ph="MOT_B2", br="BR_B"),
    "B1": dict(hs="Q3", ls="Q5", rgh="R29", rgl="R31", rbm="R43", cb="C33", cvm="C37", cf="C42", ph="MOT_B1", br="BR_B"),
    "A2": dict(hs="Q8", ls="Q9", rgh="R41", rgl="R40", rbm="R46", cb="C35", cvm="C48", cf="C45", ph="MOT_A2", br="BR_A"),
    "A1": dict(hs="Q6", ls="Q7", rgh="R35", rgl="R36", rbm="R45", cb="C34", cvm="C49", cf="C44", ph="MOT_A1", br="BR_A"),
}

P = {}   # ref -> (x, y, rot)

# pad that must face the column (right) decides the rotation: 0 -> pad 2 right, 180 -> pad 1 right
FLIP = {"R20", "R30", "R44", "C32", "R41", "R40", "R46", "C35"}   # parts whose column-side net is on pad 1
for k, X in COLS.items():
    h = HB[k]
    g = X - 7.0                          # gate-side gap (left of the column)
    r = lambda ref: 180 if ref in FLIP else 0
    P[h["hs"]] = (X, YH, 0)
    P[h["ls"]] = (X, YL, 0)
    P[h["rgh"]] = (g, YH + 4.2, r(h["rgh"]))     # in line with the HS gate pad
    P[h["rbm"]] = (g, 55.3, r(h["rbm"]))         # column-side pad sits in the phase copper tongue
    P[h["cb"]] = (g, 58.1, r(h["cb"]))           # bootstrap cap, column-side pad in the phase copper
    P[h["rgl"]] = (g, YL + 4.2, r(h["rgl"]))     # in line with the LS gate pad
    P[h["cvm"]] = (X, 38.0, 0)                   # 470n VM->GND on the rail above its HS tab
    P[h["cf"]] = (J5_PIN_X[k], 33.9, 270)        # 1n phase->GND at the connector pin (pad 1 = phase, top)

P.update({
    # ---- power entry / output
    "J1": (118.0, 34.45, 0),     # XT30PW-M, plug from the top edge; pad1 VM (118), pad2 GND (113)
    "C46": (108.5, 48.5, 270),   # 470u/100V: + (108.5,48.5), - (108.5,56)
    "D1": (108.5, 39.8, 180),    # SMBJ51A K=VM (right), A=GND (left)
    "C20": (123.2, 38.4, 0),     # 100n VM->GND at the input
    "J5": (161.5, J5_Y, 180),    # motor terminal, wires leave over the top edge
    # ---- shunts (22 mR 2512) under the BR rails
    "R32": (139.0, 71.2, 0),     # BR_B (pad1, left) -> GND (pad2)
    "R39": (169.0, 71.2, 0),     # BR_A (pad1, left) -> GND (pad2)
    # ---- TMC5160 (fan-out stubs end 3 mm out: x 146.84 / 161.16, y 78.84 / 93.16)
    "U5": (U5_POS[0], U5_POS[1], 0),
    # left: 12VOUT / 5VOUT caps either side of the VSA tap, sense filters below (Kelvin pads face left)
    "C21": (142.0, 81.1, 180),   # 12VOUT (pad 1 right)
    "C25": (142.6, 85.5, 180),   # 5VOUT  (pad 1 right)
    "R38": (141.6, 86.0 + 2.2, 180),   # GND Kelvin (A) -> SRAL
    "R37": (141.6, 88.0 + 2.2, 180),   # BR_A Kelvin    -> SRAH
    "R33": (141.6, 90.0 + 2.2, 180),   # GND Kelvin (B) -> SRBL
    "R34": (141.6, 92.0 + 2.2, 180),   # BR_B Kelvin    -> SRBH
    "C40": (144.6, 89.2, 90),    # SRAH-SRAL
    "C38": (144.6, 93.2, 90),    # SRBH-SRBL
    "R13": (139.2, 97.6, 0),     # 5VOUT -> VCC
    # right: charge pump, VS filter + VM tap, VCC, ENCN, DRV_ENN / DIAG pull-ups
    "C28": (164.2, 84.9, 270),   # CPI (pad 1, top) - CPO
    "C27": (166.7, 81.7, 270),   # VCP (pad 1, top) - VS
    "R42": (169.8, 78.3, 0),     # VS_TMC (pad 1) <- VM (pad 2)
    "C19": (169.2, 82.6, 270),   # VS_TMC 100n/100V
    "C36": (172.0, 82.6, 270),   # VS_TMC 220n/100V
    "C26": (164.6, 89.4, 270),   # VCC (pin 29)
    "R62": (163.6, 93.4, 180),   # ENCN -> GND
    "R53": (167.8, 88.6, 0),     # DRV_ENN pull-up
    "R55": (167.8, 90.6, 0),     # DIAG1 pull-up
    "R54": (167.8, 92.6, 0),     # DIAG0 pull-up
    "R57": (172.0, 88.6, 180),   # NUC_DRV_ENN -> DRV_ENN (1k)
    # bottom: SPI series, CSN pull-up, REFL/REFR RC, VCC_IO cap (order follows the fan-out)
    "R17": (144.2, 97.4, 90),    # CSN pull-up
    "R56": (146.4, 97.4, 90),    # CSN series
    "R16": (148.6, 97.4, 90),    # SCK
    "R15": (150.8, 97.4, 90),    # MOSI
    "R14": (153.0, 97.4, 90),    # MISO
    "C47": (155.2, 97.4, 270),   # REFL 1n
    "C30": (157.4, 97.4, 270),   # REFR 1n
    "C50": (159.6, 97.4, 270),   # VCC_IO 100n
    "R51": (155.2, 101.6, 90),   # REFL 1k
    "R52": (157.4, 101.6, 90),   # REFR 1k
    # ---- J7 Nucleo header, bottom edge (rot 90: odd pins bottom row, even pins top row)
    "J7": (137.0, 115.6, 90),
    # ---- limit switch J6 + ESD right at the connector + pull-ups (bottom left)
    "J6": (120.0, 116.0, 90),
    "D4": (126.0, 112.6, 0),
    "D7": (126.0, 116.0, 0),
    "R49": (129.8, 112.6, 180),
    "R50": (129.8, 116.0, 180),
    # ---- J4 power-board link (left edge) + FLT pull-up / VBUS series
    "J4": (105.0, 102.0, 90),
    "R1": (113.0, 92.0, 0),
    "R2": (113.0, 94.6, 0),
    # ---- encoder: J9 + IC2 + termination + fail-safe bias (bottom right)
    "J9": (164.0, 115.4, 0),
    "IC2": (171.0, 100.0, 90),
    "C29": (163.2, 97.0, 90),
    "R18": (167.2, 108.0, 180),
    "R19": (173.5, 108.0, 180),
    "R58": (163.4, 111.3, 180),
    "R60": (163.4, 108.0, 180),
    "R59": (170.25, 110.3, 90),
    "R61": (177.3, 108.0, 0),
    # ---- brake block (right edge)
    "J8": (194.4, 96.0, 90),     # pin1 +24V (y 96), pin2 BRAKE_LS (y 91); wire entry faces the right edge
    "J2": (185.0, 108.0, 0),     # +24V in from the power board
    "Q10": (186.2, 94.0, 0),
    "D3": (183.2, 88.0, 180),    # K (BRAKE_LS) right, A (GND) left
    "R47": (181.6, 94.0, 0),
    "R48": (183.4, 97.8, 90),
})
