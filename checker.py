#!/usr/bin/env python3
"""Independent checker following the contest statement.
usage: python3 checker.py input.json output.json
"""
import json, math, sys
from collections import Counter, defaultdict
from shapely.geometry import Polygon, Point
from shapely.strtree import STRtree

EPS = 1e-6
G = 1.0


def area(v):
    return abs(0.5 * sum(v[i][0] * v[i - 1][1] - v[i - 1][0] * v[i][1] for i in range(len(v))))


def fit(P, Q):
    """Best rotation+translation P->Q (complex mean + rotation), returns fitted points."""
    p = [complex(*a) for a in P]; q = [complex(*b) for b in Q]
    pc = sum(p) / len(p); qc = sum(q) / len(q)
    z = sum((b - qc) * (a - pc).conjugate() for a, b in zip(p, q))
    rot = z / abs(z) if abs(z) > 0 else 1
    return [qc + rot * (a - pc) for a in p]


def main():
    inst = json.load(open(sys.argv[1])); sol = json.load(open(sys.argv[2]))
    L, W = inst['L'], inst['W']
    types = {p['id']: p for p in inst['pieces']}
    A_set = sum(p['quantity'] * (math.pi * p['radius'] ** 2 if 'radius' in p else area(p['vertices'])) for p in inst['pieces'])
    errors, shapes, owners = [], [], []
    bad_sets = set()
    for k, pl in enumerate(sol['placements']):
        t = types.get(pl['piece_id'])
        if t is None:
            errors.append(f'#{k}: unknown piece'); bad_sets.add(pl['set_id']); continue
        if 'radius' in t:
            c = pl['center']; S = Point(c).buffer(t['radius'], 256)  # display only; exact check below
            shapes.append(('c', c, t['radius'])); owners.append(pl['set_id']); continue
        Q = pl.get('vertices', [])
        if len(Q) != len(t['vertices']):
            errors.append(f'#{k}: vertex count'); bad_sets.add(pl['set_id']); shapes.append(None); owners.append(pl['set_id']); continue
        F = fit(t['vertices'], Q)
        dev = max(abs(f - complex(*b)) for f, b in zip(F, Q))
        if dev > EPS:
            errors.append(f'#{k}: not a rigid copy (dev {dev:.2e})'); bad_sets.add(pl['set_id'])
        shapes.append(('p', Polygon([(f.real, f.imag) for f in F]))); owners.append(pl['set_id'])
    geoms = []
    for k, s in enumerate(shapes):
        if s is None: geoms.append(None); continue
        if s[0] == 'p':
            g = s[1]; x0, y0, x1, y1 = g.bounds
        else:
            (cx, cy), r = s[1], s[2]; g = Point(cx, cy); x0, y0, x1, y1 = cx - r, cy - r, cx + r, cy + r
        if x0 < -EPS or y0 < -EPS or x1 > L + EPS or y1 > W + EPS:
            errors.append(f'#{k}: outside fabric'); bad_sets.add(owners[k])
        geoms.append(g)
    idx = [i for i, g in enumerate(geoms) if g is not None]
    tree = STRtree([geoms[i] for i in idx])
    def rad(i): return shapes[i][2] if shapes[i][0] == 'c' else 0.0
    min_gap = math.inf
    for a, i in enumerate(idx):
        gi = geoms[i]
        for b in tree.query(gi.buffer(G + rad(i) + 1)):
            j = idx[b]
            if j <= i: continue
            d = gi.distance(geoms[j]) - rad(i) - rad(j)
            if shapes[i][0] == 'p' and shapes[j][0] == 'p' and (gi.intersects(geoms[j])): d = 0.0
            min_gap = min(min_gap, d)
            if d < G - EPS:
                errors.append(f'gap #{i}-#{j} = {d:.6f}'); bad_sets.update({owners[i], owners[j]})
    # completeness of sets
    need = Counter({p['id']: p['quantity'] for p in inst['pieces']})
    have = defaultdict(Counter)
    for pl in sol['placements']: have[pl['set_id']][pl['piece_id']] += 1
    for sid, c in have.items():
        if c != need: errors.append(f'set {sid} incomplete'); bad_sets.add(sid)
    n = len([s for s in have if s not in bad_sets])
    print(json.dumps({'valid': not errors, 'n': n, 'WA': round(L * W - n * A_set, 3),
                      'utilization': round(n * A_set / (L * W), 5), 'min_gap': round(min_gap, 6),
                      'errors': errors[:20]}))


if __name__ == '__main__':
    main()
