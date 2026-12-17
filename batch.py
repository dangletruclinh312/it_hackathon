import argparse, csv, glob, json, os, random, subprocess, sys

ap = argparse.ArgumentParser()
ap.add_argument('n', type=int, help='số file lấy mẫu ngẫu nhiên (seed 2026)')
ap.add_argument('--data', default='../ITH/train')
ap.add_argument('--sparrow', default=os.path.expanduser('~/sparrow/target/release/sparrow'))
ap.add_argument('--budget', default='100')
ap.add_argument('--threads', default='2')
ap.add_argument('--pick', default='', help='chỉ số file, ví dụ 0,1,3,5')
ap.add_argument('--out', default='out')
ap.add_argument('--solver', default='solve.py',
                help='đường dẫn solver: solve.py hoặc solve_baseline.py')
ap.add_argument('--seeds', default='',
                help='ví dụ 1,2,3,4,5; bỏ trống để tương thích solver cũ (Baseline)')
ap.add_argument('--results', default='results.csv')
a = ap.parse_args()

here = os.path.dirname(os.path.abspath(__file__))
solver = a.solver
if not os.path.isabs(solver):
    solver = os.path.join(here, solver)
if not os.path.exists(solver):
    sys.exit('Khong thay solver: ' + solver)

files = sorted(glob.glob(os.path.join(a.data, '*.json')))
if not files:
    sys.exit('Khong thay file .json trong ' + a.data)

if a.pick:
    sample = [files[int(i)] for i in a.pick.split(',')]
else:
    random.seed(2026)
    sample = sorted(random.sample(files, a.n))

os.makedirs(a.out, exist_ok=True)
res_dir = os.path.dirname(os.path.abspath(a.results))
if res_dir:
    os.makedirs(res_dir, exist_ok=True)

w = csv.writer(open(a.results, 'w', newline='', encoding='utf-8'))
w.writerow(['file', 'pieces_per_set', 'A_set_m2', 'n', 'util', 'WA',
            'blocks', 'time_s', 'checker_valid', 'checker_n'])

seed_logs = []

for f in sample:
    d = json.load(open(f))
    ps = sum(p['quantity'] for p in d['pieces'])
    base = os.path.basename(f)
    outp = os.path.join(a.out, base)

    cmd = [
        sys.executable, '-I', solver, f, outp,
        '--budget', a.budget, '--threads', a.threads, '--sparrow', a.sparrow,
    ]

    if a.seeds:
        seed_log = os.path.join(a.out, f'seed_results_{os.path.splitext(base)[0]}.csv')
        cmd += ['--seeds', a.seeds, '--seed-log', seed_log]
        seed_logs.append(seed_log)

    r = subprocess.run(cmd, capture_output=True, text=True)

    try:
        j = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        print('FAIL', f, r.stderr[-300:])
        continue

    A = (9e6 - j['WA']) / max(j['n'], 1) / 1e6
    c = subprocess.run([sys.executable, os.path.join(here, 'checker.py'), f, outp],
                       capture_output=True, text=True)
    try:
        cj = json.loads(c.stdout.strip().splitlines()[-1])
    except Exception:
        cj = {'valid': 'ERR', 'n': -1}

    w.writerow([
        base, ps, round(A, 4), j['n'], j['util'], round(j['WA']),
        '+'.join(map(str, j['blocks'])), j['time_s'], cj['valid'], cj['n']
    ])
    sys.stdout.flush()
    print(base, 'n=%d' % j['n'], 'util=%s' % j['util'],
          'blocks=%s' % '+'.join(map(str, j['blocks'])),
          'time=%ss' % j['time_s'], 'checker:', cj['valid'], cj['n'],
          r.stderr.strip()[-150:], flush=True)

if seed_logs:
    header = None
    all_rows = []
    for p in seed_logs:
        if not os.path.exists(p):
            continue
        with open(p, newline='', encoding='utf-8') as f:
            rd = csv.reader(f)
            try:
                h = next(rd)
            except StopIteration:
                continue
            if header is None:
                header = h
            all_rows.extend(list(rd))
    if header:
        allp = os.path.join(a.out, 'seed_results_all.csv')
        with open(allp, 'w', newline='', encoding='utf-8') as f:
            wr = csv.writer(f)
            wr.writerow(header)
            wr.writerows(all_rows)
        print('Seed results all:', allp, flush=True)