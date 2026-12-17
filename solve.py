#!/usr/bin/env python3
"""Block-tiling solver for IT Hackathon 2026 fabric layout, using sparrow as the block packer.

Multi-Seed version:
- --seeds 1,2,3,4,5 : chạy nhiều seed cho mỗi k
- --seed-log PATH   : ghi log từng (k, seed) ra CSV
- --reserve SEC     : thời gian dự phòng cho DP/assemble/verify/svg
"""
import argparse, csv, json, math, os, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor, as_completed

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

SEP = 1.005
JOIN_GAP = 1.001
EDGE = 1e-4
GAP_MIN = 1.0


def poly_area(v):
    return abs(0.5 * sum(v[i][0] * v[i - 1][1] - v[i - 1][0] * v[i][1] for i in range(len(v))))


def set_area(pieces):
    return sum(p['quantity'] * (math.pi * p['radius'] ** 2 if 'radius' in p else poly_area(p['vertices']))
               for p in pieces)


def parse_seeds(text):
    if text is None or str(text).strip() == '':
        return [1]
    vals = []
    for part in str(text).split(','):
        part = part.strip()
        if not part:
            continue
        v = int(part)
        if v not in vals:
            vals.append(v)
    return vals or [1]


def to_sparrow(inst, k, name, rot):
    items = []
    for i, p in enumerate(inst['pieces']):
        if 'radius' in p:
            raise SystemExit('circles not handled in this prototype')
        r = {'mode': 'continuous'} if rot == 'continuous' else {'mode': 'stepped', 'step': int(rot)}
        items.append({'id': i, 'demand': p['quantity'] * k, 'orientation': {'rotation': r},
                      'shape': {'type': 'simple_polygon', 'data': p['vertices']}})
    return {'name': name, 'min_item_separation': SEP, 'strip_height': inst['W'] + SEP, 'items': items}


def validate_block_geometry(inst, block):
    pieces = inst['pieces']
    placed = block['placed']
    k = block['k']

    counts = {}
    for item_idx, _ in placed:
        counts[item_idx] = counts.get(item_idx, 0) + 1

    expected_total = 0
    for i, p in enumerate(pieces):
        need = p['quantity'] * k
        expected_total += need
        if counts.get(i, 0) != need:
            return False, f'piece_count item {i}: {counts.get(i, 0)} != {need}'
    if len(placed) != expected_total:
        return False, f'total placed {len(placed)} != {expected_total}'
    if not placed:
        return False, 'no placed items'

    from shapely.geometry import Polygon
    from shapely.strtree import STRtree

    polys = []
    for _, V in placed:
        if len(V) < 3:
            return False, 'degenerate polygon'
        P = Polygon(V)
        if (not P.is_valid) or P.area <= 0:
            return False, 'invalid polygon'
        polys.append(P)

    tree = STRtree(polys)
    for i, P in enumerate(polys):
        for j in tree.query(P.buffer(1.0)):
            if j > i:
                d = P.distance(polys[j])
                if d < GAP_MIN + 1e-7:
                    return False, f'gap {i}-{j}: {d:.6f}'
    return True, 'ok'


def run_block(inst, k, seed, secs, sparrow, tmp, rot):
    t_start = time.time()
    per_set = sum(p['quantity'] for p in inst['pieces'])
    expected_total = per_set * k

    rec = {
        'k': k, 'seed': seed, 'status': 'init', 'time_s': 0.0,
        'width': 0.0, 'height': 0.0, 'placed_count': 0,
        'expected_count': expected_total, 'geometry_valid': False,
        'error': '', 'block': None,
    }

    name = f'blk_k{k}_s{seed}'
    path = os.path.join(tmp, name + '.json')

    try:
        json.dump(to_sparrow(inst, k, name, rot), open(path, 'w'))
    except Exception as e:
        rec.update(status='exception', error=f'input_error: {e}',
                   time_s=round(time.time() - t_start, 3))
        return rec

    t_arg = max(1, int(math.floor(secs)))
    timeout = max(1.0, secs) + 1.0

    try:
        subprocess.run([sparrow, '-i', path, '-t', str(t_arg), '-s', str(seed),
                        '--workers', '1'], cwd=tmp, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired:
        rec.update(status='timeout', error='sparrow timeout',
                   time_s=round(time.time() - t_start, 3))
        return rec
    except Exception as e:
        rec.update(status='exception', error=f'sparrow_error: {e}',
                   time_s=round(time.time() - t_start, 3))
        return rec

    out_path = os.path.join(tmp, 'output', f'final_{name}.json')
    if not os.path.exists(out_path):
        rec.update(status='no_output', error='missing output',
                   time_s=round(time.time() - t_start, 3))
        return rec

    try:
        out = json.load(open(out_path))
        pieces = inst['pieces']
        placed = []
        for pi in out['solution']['layout']['placed_items']:
            t = pi['transformation']
            a = math.radians(t['rotation'])
            c, s = math.cos(a), math.sin(a)
            tx, ty = t['translation']
            V = [(c * x - s * y + tx - SEP / 2,
                  s * x + c * y + ty - SEP / 2)
                 for x, y in pieces[pi['item_id']]['vertices']]
            placed.append((pi['item_id'], V))

        if not placed:
            rec.update(status='invalid_geometry', error='no placed items',
                       time_s=round(time.time() - t_start, 3))
            return rec

        xs = [x for _, V in placed for x, _ in V]
        ys = [y for _, V in placed for _, y in V]
        xmin, xmax = min(xs), max(xs)
        ymin, ymax = min(ys), max(ys)
        width = xmax - xmin
        height = ymax - ymin

        block = {
            'k': k, 'seed': seed, 'placed': placed,
            'xmin': xmin, 'xmax': xmax, 'ymin': ymin, 'ymax': ymax,
        }

        ok_geom, msg = validate_block_geometry(inst, block)
        rec.update(time_s=round(time.time() - t_start, 3),
                   width=width, height=height,
                   placed_count=len(placed),
                   geometry_valid=ok_geom,
                   error='' if ok_geom else msg)

        if not ok_geom:
            rec['status'] = 'invalid_geometry'
            return rec

        if height > inst['W'] - 2 * EDGE + 1e-9:
            rec['status'] = 'invalid_fit'
            rec['error'] = f'height {height:.3f} > {inst["W"] - 2 * EDGE:.3f}'
            return rec

        rec['status'] = 'ok'
        rec['block'] = block
        return rec

    except Exception as e:
        rec.update(status='exception', error=f'parse_error: {e}',
                   time_s=round(time.time() - t_start, 3))
        return rec


def best_combo(blocks, L, W=1500):
    """Unbounded knapsack: lengths (with join gaps) summing <= L, maximise total sets."""
    step = 0.01
    cap = int(L / step)
    opts = []
    for b in blocks:
        if b['ymax'] - b['ymin'] > W - 2 * EDGE:
            continue
        w = b['xmax'] - b['xmin']
        opts.append((int(math.ceil((w + JOIN_GAP) / step)), b['k'], b))
    if not opts:
        return []

    best = [0] * (cap + int(JOIN_GAP / step) + 2)
    choice = [None] * len(best)

    for c in range(len(best)):
        for wt, k, b in opts:
            if wt <= c and best[c - wt] + k > best[c]:
                best[c], choice[c] = best[c - wt] + k, (wt, b)

    c = int((L - 2 * EDGE + JOIN_GAP) / step)
    seq = []
    while c > 0 and choice[c] is not None and best[c] > 0:
        wt, b = choice[c]
        if best[c - wt] + b['k'] != best[c]:
            break
        seq.append(b)
        c -= wt
    return seq


def assemble(inst, seq):
    W = inst['W']
    out, x0, set_id = [], EDGE, 0
    for b in seq:
        dx = x0 - b['xmin']
        dy = max(EDGE - b['ymin'], 0) if b['ymin'] < EDGE else (min(0, W - EDGE - b['ymax']))
        counters = {}
        for item, V in b['placed']:
            q = inst['pieces'][item]['quantity']
            j = counters.get(item, 0)
            counters[item] = j + 1
            out.append({
                'set_id': set_id + j // q + 1,
                'piece_id': inst['pieces'][item]['id'],
                'vertices': [[round(x + dx, 9), round(y + dy, 9)] for x, y in V],
            })
        set_id += b['k']
        x0 = b['xmax'] + dx + JOIN_GAP
    return out


def verify(inst, placements):
    from shapely.geometry import Polygon
    from shapely.strtree import STRtree

    L, W = inst['L'], inst['W']
    polys = [Polygon(p['vertices']) for p in placements]

    for P in polys:
        x0, y0, x1, y1 = P.bounds
        if x0 < 0 or y0 < 0 or x1 > L or y1 > W:
            return False, 'out of fabric'

    tree = STRtree(polys)
    for i, P in enumerate(polys):
        for j in tree.query(P.buffer(1.0)):
            if j > i and P.distance(polys[j]) < 1.0 + 1e-7:
                return False, f'gap violation {i}-{j}: {P.distance(polys[j]):.6f}'
    return True, 'ok'


def select_best_per_k(records):
    best_by_k = {}
    for rec in records:
        if rec.get('status') != 'ok' or not rec.get('geometry_valid') or rec.get('block') is None:
            continue
        k = rec['k']
        best = best_by_k.get(k)
        if best is None:
            best_by_k[k] = rec
            continue

        w, h, s = rec['width'], rec['height'], rec['seed']
        bw, bh, bs = best['width'], best['height'], best['seed']

        choose = False
        if w < bw - 1e-6:
            choose = True
        elif abs(w - bw) <= 1e-6:
            if h < bh - 1e-6:
                choose = True
            elif abs(h - bh) <= 1e-6 and s < bs:
                choose = True

        if choose:
            best_by_k[k] = rec
    return best_by_k


def write_seed_csv(path, input_basename, records, selected_ids):
    if not path:
        return
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow([
            'file', 'k', 'seed', 'status', 'time_s', 'width', 'height',
            'placed_count', 'expected_count', 'geometry_valid', 'error',
            'selected_for_k'
        ])
        for rec in sorted(records, key=lambda r: (r['k'], r['seed'])):
            w.writerow([
                input_basename,
                rec['k'], rec['seed'], rec['status'],
                round(float(rec.get('time_s', 0.0)), 3),
                round(float(rec.get('width', 0.0)), 3),
                round(float(rec.get('height', 0.0)), 3),
                int(rec.get('placed_count', 0)),
                int(rec.get('expected_count', 0)),
                bool(rec.get('geometry_valid', False)),
                rec.get('error', ''),
                id(rec) in selected_ids,
            ])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('output')
    ap.add_argument('--budget', type=float, default=105)
    ap.add_argument('--sparrow', default=os.path.expanduser('~/sparrow/target/release/sparrow'))
    ap.add_argument('--rot', default='continuous')
    ap.add_argument('--threads', type=int, default=os.cpu_count() or 2)
    ap.add_argument('--svg', default='auto',
                    help="'auto' = tạo file .svg cạnh output.json; '' = tắt; hoặc đường dẫn cụ thể")
    ap.add_argument('--seeds', default='1',
                    help='danh sách seed cách nhau bằng dấu phẩy, ví dụ 1,2,3,4,5')
    ap.add_argument('--seed-log', default='seed_results.csv',
                    help="đường dẫn CSV log seed; '' để tắt")
    ap.add_argument('--reserve', type=float, default=10.0,
                    help='thời gian dự phòng cho DP/assemble/verify/svg (giây)')
    a = ap.parse_args()

    t0 = time.time()
    inst = json.load(open(a.input))
    A = set_area(inst['pieces'])
    per_set = sum(p['quantity'] for p in inst['pieces'])
    seeds = parse_seeds(a.seeds)

    kmax = max(1, min(8, 150 // per_set))
    ks = list(range(1, kmax + 1))

    tasks = [(k, seed) for k in ks for seed in seeds]

    threads = max(1, int(a.threads))
    usable = max(1.0, a.budget - a.reserve)
    rounds = max(1, math.ceil(len(tasks) / threads))
    per_run = usable / rounds

    if per_run < 1.0:
        max_rounds = max(1, int(math.floor(usable / 1.0)))
        max_tasks = max_rounds * threads
        if len(tasks) > max_tasks:
            print(f'Warning: too many (k,seed) tasks for budget; truncating {len(tasks)} -> {max_tasks}',
                  file=sys.stderr)
            tasks = tasks[:max_tasks]
            rounds = max(1, math.ceil(len(tasks) / threads))
            per_run = usable / rounds

    print(f'Multi-seed: {len(tasks)} tasks, threads={threads}, per_run={per_run:.2f}s, budget={a.budget}s',
          file=sys.stderr)

    records = []
    with tempfile.TemporaryDirectory() as tmp:
        with ThreadPoolExecutor(max_workers=threads) as ex:
            futs = {
                ex.submit(run_block, inst, k, seed, per_run, a.sparrow, tmp, a.rot): (k, seed)
                for k, seed in tasks
            }
            for fut in as_completed(futs):
                k, seed = futs[fut]
                try:
                    rec = fut.result()
                except Exception as e:
                    rec = {
                        'k': k, 'seed': seed, 'status': 'exception', 'time_s': 0.0,
                        'width': 0.0, 'height': 0.0, 'placed_count': 0,
                        'expected_count': per_set * k, 'geometry_valid': False,
                        'error': str(e), 'block': None,
                    }
                records.append(rec)

    records.sort(key=lambda r: (r['k'], r['seed']))
    best_by_k = select_best_per_k(records)
    selected_ids = {id(r) for r in best_by_k.values()}

    write_seed_csv(a.seed_log, os.path.basename(a.input), records, selected_ids)

    blocks = [best_by_k[k]['block'] for k in sorted(best_by_k.keys())]
    seq = best_combo(blocks, inst['L'], inst['W']) if blocks else []
    placements = assemble(inst, seq) if seq else []

    ok, msg = verify(inst, placements)
    if not ok:
        print('VERIFY FAILED:', msg, '-> writing empty solution', file=sys.stderr)
        placements = []

    n = len({p['set_id'] for p in placements})
    json.dump({'placements': placements}, open(a.output, 'w'))

    svg_path = ''
    if a.svg:
        svg_path = os.path.splitext(a.output)[0] + '.svg' if a.svg == 'auto' else a.svg
        try:
            import visualize
            visualize.render_svg(
                inst, {'placements': placements}, svg_path,
                title=os.path.basename(a.input),
                extra_info={
                    'blocks': '+'.join(map(str, [b['k'] for b in seq])) or '0',
                    'time_s': round(time.time() - t0, 1),
                    'verify': 'OK' if ok else 'FAIL',
                },
            )
        except Exception as e:
            print('SVG warning:', e, file=sys.stderr)

    print(json.dumps({
        'n': n,
        'util': round(n * A / (inst['L'] * inst['W']), 4),
        'WA': inst['L'] * inst['W'] - n * A,
        'blocks': [b['k'] for b in seq],
        'block_len_per_set': {b['k']: round((b['xmax'] - b['xmin']) / b['k'], 1) for b in blocks},
        'block_seeds': {str(k): best_by_k[k]['seed'] for k in sorted(best_by_k.keys())},
        'svg': os.path.basename(svg_path) if svg_path else '',
        'seed_results_csv': a.seed_log if a.seed_log else '',
        'time_s': round(time.time() - t0, 1),
    }))


if __name__ == '__main__':
    main()