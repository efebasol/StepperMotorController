"""Quick geometry checks for the preview: courtyard bbox overlaps, parts outside the board."""
import pcbnew, sys, itertools
def crt(fp):
    xs = []; ys = []
    for g in fp.GraphicalItems():
        if g.GetLayer() in (pcbnew.F_CrtYd, pcbnew.B_CrtYd):
            b = g.GetBoundingBox(); xs += [b.GetLeft()/1e6, b.GetRight()/1e6]; ys += [b.GetTop()/1e6, b.GetBottom()/1e6]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None
def run(board, x0=100, y0=20, x1=200, y1=120):
    fps = [(f.GetReference(), crt(f)) for f in board.GetFootprints()]
    fps = [(r, b) for r, b in fps if b is not None]
    bad = []
    for (ra, a), (rb, b) in itertools.combinations(fps, 2):
        ix = min(a[2], b[2]) - max(a[0], b[0]); iy = min(a[3], b[3]) - max(a[1], b[1])
        if ix > 0.01 and iy > 0.01: bad.append(f'{ra}-{rb} {ix:.2f}x{iy:.2f}')
    out = [r for r, b in fps if b[0] < x0-0.5 or b[2] > x1+0.5 or b[1] < y0-0.5 or b[3] > y1+0.5]
    print('OVERLAP:', ', '.join(bad) or 'none'); print('OUTSIDE:', ', '.join(out) or 'none')
if __name__ == '__main__':
    run(pcbnew.LoadBoard(sys.argv[1]))
