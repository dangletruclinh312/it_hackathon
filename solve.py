#!/usr/bin/env python3
"""Block-tiling solver for IT Hackathon 2026 fabric layout, using sparrow as the block packer.

Pipeline
  1. Phase 1: sparrow packs k complete sets into a W-high strip for every k (and seed).
  2. Planner: blocks are placed left to right and slid into the previous block's profile
     (keeping >= 1 mm between pieces), optionally rotated 180 degrees. An exact DP over
     (sets placed, last block pose) picks the sequence that fits the most sets.
  3. Phase 2: the remaining time warm-starts sparrow on the blocks that are closest to
     unlocking one more set, then the planner runs again.
  4. Shapely re-checks the final layout; on failure it falls back to plain bounding-box
     tiling, and writes an empty solution only if that fails too.
"""
import argparse, csv, json, math, os, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

SEP = 1.005          # piece spacing requested from sparrow inside a block
JOIN_GAP = 1.001     # bounding-box gap of the plain (fallback) tiling
BUF = 1.012          # gap kept when sliding blocks together; >= 1.007 mm after arc approximation
BUF_QUAD_SEGS = 8
EDGE = 1e-4          # distance kept from the fabric border
GAP_MIN = 1.0
CIRCLE_SIDES = 32    # circles are packed as circumscribed polygons (conservative)
PROFILE_H = 0.2      # height of a profile bin (mm)


# ---------------------------------------------------------------- geometry helpers

def poly_area(v):
    return abs(0.5 * sum(v[i][0] * v[i - 1][1] - v[i - 1][0] * v[i][1] for i in range(len(v))))


def set_area(pieces):
    return sum(p['quantity'] * (math.pi * p['radius'] ** 2 if 'radius' in p else poly_area(p['vertices']))
               for p in pieces)


def item_shape(p):
    """Polygon handed to sparrow. A circle becomes a regular polygon that contains it, centred on (0, 0)."""
    if 'radius' in p:
        R = p['radius'] / math.cos(math.pi / CIRCLE_SIDES)
        return [[R * math.cos((i + 0.5) * 2 * math.pi / CIRCLE_SIDES),
                 R * math.sin((i + 0.5) * 2 * math.pi / CIRCLE_SIDES)] for i in range(CIRCLE_SIDES)]
    return p['vertices']


def rot180_allowed(rot):
    if rot == 'continuous':
        return True
    step = int(rot)
    return step > 0 and 180 % step == 0


def parse_seeds(text, threads, n_ks):
    text = '' if text is None else str(text).strip()
    if text in ('', 'auto'):
        return list(range(1, max(1, threads // max(1, n_ks)) + 1))
    vals = []
    for part in text.split(','):
        part = part.strip()
        if part and int(part) not in vals:
            vals.append(int(part))
    return vals or [1]


def gap_violation(geoms, gap=GAP_MIN):
    """Return (i, j, d) for the first pair closer than `gap`, or None."""
    from shapely.strtree import STRtree
    if len(geoms) < 2:
        return None
    tree = STRtree(geoms)
    pairs = tree.query(geoms, predicate='dwithin', distance=gap + 1e-7)
    for i, j in zip(*pairs):
        if i < j:
            d = geoms[i].distance(geoms[j])
            if d < gap + 1e-7:
                return int(i), int(j), d
    return None


# ---------------------------------------------------------------- sparrow blocks

def to_sparrow(inst, k, name, rot):
    items = []
    for i, p in enumerate(inst['pieces']):
        r = {'mode': 'continuous'} if rot == 'continuous' else {'mode': 'stepped', 'step': int(rot)}
        items.append({'id': i, 'demand': p['quantity'] * k, 'orientation': {'rotation': r},
                      'shape': {'type': 'simple_polygon', 'data': item_shape(p)}})
    return {'name': name, 'min_item_separation': SEP, 'strip_height': inst['W'] + SEP, 'items': items}


def validate_block_geometry(inst, block):
    from shapely.geometry import Polygon
    placed, k = block['placed'], block['k']
    counts = {}
    for item_idx, _, _ in placed:
        counts[item_idx] = counts.get(item_idx, 0) + 1
    for i, p in enumerate(inst['pieces']):
        if counts.get(i, 0) != p['quantity'] * k:
            return False, f'piece_count item {i}: {counts.get(i, 0)} != {p["quantity"] * k}'
    if not placed:
        return False, 'no placed items'
    polys = []
    for _, V, _ in placed:
        P = Polygon(V)
        if len(V) < 3 or not P.is_valid or P.area <= 0:
            return False, 'invalid polygon'
        polys.append(P)
    bad = gap_violation(polys)
    if bad:
        return False, f'gap {bad[0]}-{bad[1]}: {bad[2]:.6f}'
    return True, 'ok'


def new_record(k, seed, phase, expected):
    return {'k': k, 'seed': seed, 'phase': phase, 'status': 'init', 'time_s': 0.0,
            'width': 0.0, 'height': 0.0, 'placed_count': 0, 'expected_count': expected,
            'geometry_valid': False, 'error': '', 'block': None}


def run_block(inst, k, seed, secs, sparrow, tmp, rot, phase=1, warm=None):
    """Run sparrow for k sets. `warm` is a previous sparrow output JSON to continue from."""
    t_start = time.time()
    per_set = sum(p['quantity'] for p in inst['pieces'])
    rec = new_record(k, seed, phase, per_set * k)
    name = f'blk_p{phase}_k{k}_s{seed}'
    wd = os.path.join(tmp, name)          # own folder: parallel runs must not share output/log.txt
    os.makedirs(wd, exist_ok=True)
    path = os.path.join(wd, name + '.json')

    def done(status, error=''):
        rec.update(status=status, error=error, time_s=round(time.time() - t_start, 3))
        return rec

    try:
        if warm:
            data = json.load(open(warm))
            data['name'] = name
        else:
            data = to_sparrow(inst, k, name, rot)
        json.dump(data, open(path, 'w'))
    except Exception as e:
        return done('exception', f'input_error: {e}')

    t_arg = max(1, int(math.floor(secs - 0.5)))
    try:
        subprocess.run([sparrow, '-i', path, '-t', str(t_arg), '-s', str(seed), '--workers', '1'],
                       cwd=wd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=t_arg + 6.0)
    except subprocess.TimeoutExpired:
        return done('timeout', 'sparrow timeout')
    except Exception as e:
        return done('exception', f'sparrow_error: {e}')

    out_path = os.path.join(wd, 'output', f'final_{name}.json')
    if not os.path.exists(out_path):
        return done('no_output', 'missing output')

    try:
        out = json.load(open(out_path))
        pieces = inst['pieces']
        placed = []
        for pi in out['solution']['layout']['placed_items']:
            t = pi['transformation']
            a = math.radians(t['rotation'])
            c, s = math.cos(a), math.sin(a)
            tx, ty = t['translation'][0] - SEP / 2, t['translation'][1] - SEP / 2
            idx = pi['item_id']
            V = [(c * x - s * y + tx, s * x + c * y + ty) for x, y in item_shape(pieces[idx])]
            C = (tx, ty) if 'radius' in pieces[idx] else None
            placed.append((idx, V, C))
        if not placed:
            return done('invalid_geometry', 'no placed items')

        xs = [x for _, V, _ in placed for x, _ in V]
        ys = [y for _, V, _ in placed for _, y in V]
        block = {'k': k, 'seed': seed, 'placed': placed, 'src': out_path,
                 'xmin': min(xs), 'xmax': max(xs), 'ymin': min(ys), 'ymax': max(ys)}
        ok, msg = validate_block_geometry(inst, block)
        rec.update(width=block['xmax'] - block['xmin'], height=block['ymax'] - block['ymin'],
                   placed_count=len(placed), geometry_valid=ok)
        if not ok:
            return done('invalid_geometry', msg)
        if rec['height'] > inst['W'] - 2 * EDGE + 1e-9:
            return done('invalid_fit', f'height {rec["height"]:.3f} > {inst["W"] - 2 * EDGE:.3f}')
        rec['block'] = block
        return done('ok')
    except Exception as e:
        return done('exception', f'parse_error: {e}')


def run_tasks(inst, tasks, secs, args, tmp, phase):
    """tasks: list of (k, seed, warm_path). Runs them `args.threads` at a time."""
    per_set = sum(p['quantity'] for p in inst['pieces'])
    records = []
    with ThreadPoolExecutor(max_workers=max(1, args.threads)) as ex:
        futs = {ex.submit(run_block, inst, k, seed, secs, args.sparrow, tmp, args.rot, phase, warm): (k, seed)
                for k, seed, warm in tasks}
        for fut in as_completed(futs):
            k, seed = futs[fut]
            try:
                records.append(fut.result())
            except Exception as e:
                rec = new_record(k, seed, phase, per_set * k)
                rec.update(status='exception', error=str(e))
                records.append(rec)
    return records


def select_best_per_k(records):
    """Narrowest valid block for each k (then lowest height, then lowest seed)."""
    best_by_k = {}
    for rec in records:
        if rec.get('status') != 'ok' or rec.get('block') is None:
            continue
        key = (round(rec['width'], 6), round(rec['height'], 6), rec['phase'], rec['seed'])
        cur = best_by_k.get(rec['k'])
        if cur is None or key < (round(cur['width'], 6), round(cur['height'], 6), cur['phase'], cur['seed']):
            best_by_k[rec['k']] = rec
    return best_by_k


# ---------------------------------------------------------------- profiles and planner

class Grid:
    def __init__(self, W):
        self.y0 = -3.0
        self.h = PROFILE_H
        self.nb = int(math.ceil((W + 6.0) / self.h)) + 1


def _profile(rings, grid, want_max):
    """Per horizontal bin [y_j, y_j+h]: max (or min) x of the polygons inside that bin (exact for polygons)."""
    out = np.full(grid.nb, -np.inf if want_max else np.inf)
    if not rings:
        return out
    red = np.maximum.at if want_max else np.minimum.at
    E = np.vstack([np.hstack([r[:-1], r[1:]]) for r in rings])
    x1, y1, x2, y2 = E.T
    red(out, np.clip(np.floor((y1 - grid.y0) / grid.h).astype(int), 0, grid.nb - 1), x1)
    jlo = np.ceil((np.minimum(y1, y2) - grid.y0) / grid.h).astype(int)
    jhi = np.floor((np.maximum(y1, y2) - grid.y0) / grid.h).astype(int)
    cnt = np.where(y1 != y2, np.maximum(jhi - jlo + 1, 0), 0)
    tot = int(cnt.sum())
    if tot:
        idx = np.repeat(np.arange(len(E)), cnt)
        starts = np.cumsum(cnt) - cnt
        j = jlo[idx] + (np.arange(tot) - starts[idx])
        t = (grid.y0 + j * grid.h - y1[idx]) / (y2[idx] - y1[idx])
        xs = x1[idx] + np.clip(t, 0.0, 1.0) * (x2[idx] - x1[idx])
        for b in (j - 1, j):   # a grid line bounds the bin below and the bin above
            red(out, np.clip(b, 0, grid.nb - 1), xs)
    return out


class Pose:
    """A block in one orientation and vertical position, in a frame where its bbox starts at x = 0."""

    def __init__(self, inst, block, rot, ybase, grid):
        from shapely.geometry import Polygon
        xmin, xmax, ymin, ymax = block['xmin'], block['xmax'], block['ymin'], block['ymax']
        self.block, self.k, self.rot, self.ybase = block, block['k'], rot, ybase
        self.width = xmax - xmin

        def tf(x, y):
            return (xmax - x, ymax - y + ybase) if rot else (x - xmin, y - ymin + ybase)

        self.pieces = [(idx, [tf(x, y) for x, y in V], tf(*C) if C else None) for idx, V, C in block['placed']]
        raw = [np.asarray(V + [V[0]], dtype=float) for _, V, _ in self.pieces]
        buf = []
        for _, V, _ in self.pieces:
            g = Polygon(V).buffer(BUF, quad_segs=BUF_QUAD_SEGS)
            for P in getattr(g, 'geoms', [g]):
                buf.append(np.asarray(P.exterior.coords))
                buf.extend(np.asarray(r.coords) for r in P.interiors)
        self.left = _profile(raw, grid, want_max=False)    # leftmost material per bin
        self.right = _profile(buf, grid, want_max=True)    # rightmost buffered material per bin


def make_poses(inst, blocks, rot, grid, compact=True):
    W = inst['W']
    poses = []
    for b in blocks:
        h = b['ymax'] - b['ymin']
        lo, hi = EDGE, W - EDGE - h
        ybases = [lo] if hi - lo < 2.0 else [lo, hi]
        rots = [False, True] if compact and rot180_allowed(rot) else [False]
        for r in rots:
            for yb in ybases:
                poses.append(Pose(inst, b, r, yb, grid))
    return poses


def pair_offsets(poses, compact):
    """o[p, q]: gap from the right edge of pose p's bbox to the left edge of pose q's bbox."""
    P = len(poses)
    if not compact:
        return np.full((P, P), JOIN_GAP)
    Lm = np.vstack([q.left for q in poses])
    o = np.empty((P, P))
    for i, p in enumerate(poses):
        d = (p.right - p.width)[None, :] - Lm
        o[i] = d.max(axis=1)
    w = np.array([p.width for p in poses])
    o = np.maximum(o, -0.5 * np.minimum(w[:, None], w[None, :]))   # guard against deep (3-block) estimates
    return np.minimum(o, JOIN_GAP)


def assemble(inst, seq, compact, grid):
    """Place poses left to right. Returns (placements, end_x, starts)."""
    out, starts, set_id, end = [], [], 0, EDGE
    glob = np.full(grid.nb, -np.inf)
    for q in seq:
        if not starts:
            X = EDGE
        elif compact:
            # Leftmost x where, in every bin, the new block's material lies right of all buffered
            # material already placed. Never further right than plain tiling (bbox gap >= 1 mm).
            X = min(max(EDGE, float(np.max(glob - q.left))), end + JOIN_GAP)
        else:
            X = end + JOIN_GAP
        if compact:
            glob = np.maximum(glob, q.right + X)
        starts.append(X)
        counters = {}
        for item, V, C in q.pieces:
            qty = inst['pieces'][item]['quantity']
            j = counters.get(item, 0)
            counters[item] = j + 1
            pl = {'set_id': set_id + j // qty + 1, 'piece_id': inst['pieces'][item]['id']}
            if C is not None:
                pl['center'] = [round(C[0] + X, 9), round(C[1], 9)]
            else:
                pl['vertices'] = [[round(x + X, 9), round(y, 9)] for x, y in V]
            out.append(pl)
        set_id += q.k
        end = max(end, X + q.width)
    return out, end, starts


def plan(inst, blocks, rot, grid, compact=True, max_tries=4):
    """Exact DP over (sets placed, last pose). Returns the best verified-geometry plan or None."""
    if not blocks:
        return None
    poses = make_poses(inst, blocks, rot, grid, compact)
    o = pair_offsets(poses, compact)
    K = np.array([p.k for p in poses])
    w = np.array([p.width for p in poses])
    limit = inst['L'] - EDGE
    nmax = int(limit / min(w / K)) + 2
    P = len(poses)
    dp = np.full((nmax + 1, P), np.inf)
    par = np.full((nmax + 1, P), -1, dtype=int)
    for n in range(1, nmax + 1):
        for q in range(P):
            k = K[q]
            if k > n:
                continue
            if k == n:
                dp[n, q], par[n, q] = EDGE + w[q], -2
                continue
            cand = dp[n - k] + o[:, q] + w[q]
            p = int(np.argmin(cand))
            if cand[p] < dp[n, q]:
                dp[n, q], par[n, q] = cand[p], p

    def reconstruct(n, q):
        seq = []
        while q >= 0:
            seq.append(q)
            p = par[n, q]
            n -= K[q]
            q = p if p != -2 else -1
        return seq[::-1]

    best = None
    for n in range(nmax, 0, -1):
        order = [q for q in np.argsort(dp[n]) if dp[n, q] <= limit + 1e-9][:max_tries]
        for q in order:
            seq = [poses[i] for i in reconstruct(n, int(q))]
            placements, end, _ = assemble(inst, seq, compact, grid)
            if end <= limit + 1e-9:
                best = {'n': n, 'seq': seq, 'placements': placements, 'end': end, 'compact': compact}
                break
        if best:
            break
    if best is None:
        return None
    # Data for phase 2: the cheapest layout with one more set, and how far it overshoots.
    n1 = best['n'] + 1
    if n1 <= nmax and np.isfinite(dp[n1]).any():
        q = int(np.argmin(dp[n1]))
        best['next_seq'] = [poses[i] for i in reconstruct(n1, q)]
        best['next_excess'] = float(dp[n1, q] - limit)
    return best


def verify(inst, placements):
    from shapely.geometry import Polygon
    L, W = inst['L'], inst['W']
    types = {p['id']: p for p in inst['pieces']}
    polys = []
    for pl in placements:
        if 'center' in pl:
            cx, cy = pl['center']
            polys.append(Polygon([(x + cx, y + cy) for x, y in item_shape(types[pl['piece_id']])]))
        else:
            polys.append(Polygon(pl['vertices']))
    for P in polys:
        x0, y0, x1, y1 = P.bounds
        if x0 < 0 or y0 < 0 or x1 > L or y1 > W:
            return False, 'out of fabric'
    bad = gap_violation(polys)
    if bad:
        return False, f'gap violation {bad[0]}-{bad[1]}: {bad[2]:.6f}'
    return True, 'ok'


def phase2_targets(pl, best_by_k):
    """Rank k by the relative shrink one of its blocks needs to unlock one more set."""
    seq, excess = pl.get('next_seq'), pl.get('next_excess')
    if not seq or excess is None:
        return []
    cnt = {}
    for p in seq:
        cnt[p.k] = cnt.get(p.k, 0) + 1
    ranked = sorted(cnt, key=lambda k: max(excess, 0.0) / cnt[k] / best_by_k[k]['width'])
    return [k for k in ranked if best_by_k[k]['block'].get('src')]


# ---------------------------------------------------------------- output

def write_seed_csv(path, input_basename, records, selected_ids):
    if not path:
        return
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['file', 'phase', 'k', 'seed', 'status', 'time_s', 'width', 'height',
                    'placed_count', 'expected_count', 'geometry_valid', 'error', 'selected_for_k'])
        for rec in sorted(records, key=lambda r: (r['phase'], r['k'], r['seed'])):
            w.writerow([input_basename, rec['phase'], rec['k'], rec['seed'], rec['status'],
                        round(float(rec['time_s']), 3), round(float(rec['width']), 3),
                        round(float(rec['height']), 3), rec['placed_count'], rec['expected_count'],
                        bool(rec['geometry_valid']), rec['error'], id(rec) in selected_ids])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('output')
    ap.add_argument('--budget', type=float, default=105, help='total wall-clock seconds')
    ap.add_argument('--sparrow', default=os.path.expanduser('~/sparrow/target/release/sparrow'))
    ap.add_argument('--rot', default='continuous')
    ap.add_argument('--threads', type=int, default=os.cpu_count() or 2)
    ap.add_argument('--kmax', type=int, default=8)
    ap.add_argument('--seeds', default='auto',
                    help="comma list, e.g. 1,2,3; 'auto' = enough seeds to keep every thread busy")
    ap.add_argument('--phase2', type=float, default=0.3,
                    help='share of the sparrow time spent warm-starting the most promising blocks (0 = off)')
    ap.add_argument('--no-compact', action='store_true', help='plain bounding-box tiling (old behaviour)')
    ap.add_argument('--svg', default='auto', help="'auto' = .svg next to output; '' = off; or a path")
    ap.add_argument('--seed-log', default='', help='CSV log of every sparrow run; empty = off')
    ap.add_argument('--reserve', type=float, default=8.0,
                    help='seconds kept for planning, verification and SVG')
    a = ap.parse_args()

    t0 = time.time()
    deadline = t0 + a.budget - a.reserve
    # sparrow runs in per-task folders, so a relative path would no longer resolve.
    for cand in (a.sparrow, a.sparrow + '.exe'):
        if os.path.isfile(cand):
            a.sparrow = os.path.abspath(cand)
            break
    inst = json.load(open(a.input))
    A = set_area(inst['pieces'])
    per_set = sum(p['quantity'] for p in inst['pieces'])
    threads = max(1, a.threads)
    a.threads = threads
    compact = not a.no_compact
    grid = Grid(inst['W'])

    ks = list(range(1, max(1, min(a.kmax, 150 // per_set)) + 1))
    seeds = parse_seeds(a.seeds, threads, len(ks))
    tasks = [(k, s, None) for s in seeds for k in ks]
    rounds = math.ceil(len(tasks) / threads)
    p1_time = (deadline - time.time()) * (1.0 - max(0.0, min(a.phase2, 0.9)))
    if p1_time / rounds < 2.0:
        keep = max(1, int(p1_time // 2.0)) * threads
        print(f'Warning: too many tasks for budget; keeping {keep} of {len(tasks)}', file=sys.stderr)
        tasks = sorted(tasks, key=lambda t: (t[1], t[0]))[:keep]
        rounds = math.ceil(len(tasks) / threads)
    per_run = p1_time / rounds
    print(f'phase1: {len(tasks)} runs, threads={threads}, {per_run:.1f}s each', file=sys.stderr)

    records, plans = [], []
    with tempfile.TemporaryDirectory() as tmp:
        records += run_tasks(inst, tasks, per_run, a, tmp, phase=1)
        best_by_k = select_best_per_k(records)
        pl = plan(inst, [r['block'] for r in best_by_k.values()], a.rot, grid, compact)
        if pl:
            plans.append(pl)

        left = deadline - time.time() - 1.0
        if pl and a.phase2 > 0 and left >= 3.0:
            targets = phase2_targets(pl, best_by_k)
            if targets:
                jobs = [(targets[i % len(targets)], 1000 + i,
                         best_by_k[targets[i % len(targets)]]['block']['src']) for i in range(threads)]
                print(f'phase2: n={pl["n"]}, excess for n+1 = {pl.get("next_excess", 0):.1f} mm, '
                      f'warm-starting k={[j[0] for j in jobs]} for {left:.1f}s', file=sys.stderr)
                records += run_tasks(inst, jobs, left, a, tmp, phase=2)
                best_by_k = select_best_per_k(records)
                pl2 = plan(inst, [r['block'] for r in best_by_k.values()], a.rot, grid, compact)
                if pl2:
                    plans.append(pl2)

    selected_ids = {id(r) for r in best_by_k.values()}
    write_seed_csv(a.seed_log, os.path.basename(a.input), records, selected_ids)

    # Best plan first; fall back to plain tiling if the geometric check ever fails.
    plans.sort(key=lambda p: (-p['n'], p['end']))
    if compact and best_by_k:
        fb = plan(inst, [r['block'] for r in best_by_k.values()], a.rot, grid, compact=False)
        if fb:
            plans.append(fb)
    chosen, placements, ok, msg = None, [], True, 'no plan'
    for p in plans:
        ok, msg = verify(inst, p['placements'])
        if ok:
            chosen, placements = p, p['placements']
            break
        print('VERIFY FAILED:', msg, '-> trying next plan', file=sys.stderr)
    if chosen is None:
        print('no valid plan -> writing empty solution', file=sys.stderr)

    n = len({p['set_id'] for p in placements})
    json.dump({'placements': placements}, open(a.output, 'w'))
    seq = chosen['seq'] if chosen else []
    blocks_str = '+'.join(f'{q.k}{"r" if q.rot else ""}' for q in seq)

    svg_path = ''
    if a.svg:
        svg_path = os.path.splitext(a.output)[0] + '.svg' if a.svg == 'auto' else a.svg
        try:
            import visualize
            visualize.render_svg(inst, {'placements': placements}, svg_path, title=os.path.basename(a.input),
                                 extra_info={'blocks': blocks_str or '0', 'time_s': round(time.time() - t0, 1),
                                             'verify': 'OK' if chosen else 'FAIL'})
        except Exception as e:
            print('SVG warning:', e, file=sys.stderr)

    print(json.dumps({
        'n': n,
        'util': round(n * A / (inst['L'] * inst['W']), 4),
        'WA': inst['L'] * inst['W'] - n * A,
        'blocks': [q.k for q in seq],
        'layout': blocks_str,
        'compact': bool(chosen and chosen['compact']),
        'end_x': round(chosen['end'], 1) if chosen else 0,
        'block_len_per_set': {k: round(r['width'] / k, 1) for k, r in sorted(best_by_k.items())},
        'block_seeds': {str(k): f"p{r['phase']}s{r['seed']}" for k, r in sorted(best_by_k.items())},
        'svg': os.path.basename(svg_path) if svg_path else '',
        'time_s': round(time.time() - t0, 1),
    }))


if __name__ == '__main__':
    main()
