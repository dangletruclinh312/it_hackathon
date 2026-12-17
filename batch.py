#!/usr/bin/env python3
"""Solve a sample of instances and score each one with checker.py.

usage: python batch.py 10 --data train --sparrow sparrow/target/release/sparrow.exe --budget 100 --threads 2
"""
import argparse, csv, glob, json, math, os, random, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

ap = argparse.ArgumentParser()
ap.add_argument('n', type=int, help='number of files sampled at random (seed 2026)')
ap.add_argument('--data', default='train')
ap.add_argument('--sparrow', default=os.path.expanduser('~/sparrow/target/release/sparrow'))
ap.add_argument('--budget', default='100')
ap.add_argument('--threads', default='2', help='threads per instance')
ap.add_argument('--jobs', type=int, default=1, help='instances solved at the same time')
ap.add_argument('--pick', default='', help='file indices, e.g. 0,1,3,5')
ap.add_argument('--out', default='out')
ap.add_argument('--solver', default='solve.py', help='solve.py or solve_baseline.py')
ap.add_argument('--seeds', default='', help="e.g. 1,2,3 or auto; empty = solver default")
ap.add_argument('--results', default='results.csv')
ap.add_argument('--extra', default='', help="extra solver arguments, e.g. \"--phase2 0\"")
a = ap.parse_args()

here = os.path.dirname(os.path.abspath(__file__))
solver = a.solver if os.path.isabs(a.solver) else os.path.join(here, a.solver)
if not os.path.exists(solver):
    sys.exit('solver not found: ' + solver)

files = sorted(glob.glob(os.path.join(a.data, '*.json')))
if not files:
    sys.exit('no .json files in ' + a.data)
if a.pick:
    sample = [files[int(i)] for i in a.pick.split(',')]
else:
    random.seed(2026)
    sample = sorted(random.sample(files, a.n))

os.makedirs(a.out, exist_ok=True)
res_dir = os.path.dirname(os.path.abspath(a.results))
os.makedirs(res_dir, exist_ok=True)


def set_area(pieces):
    def area(v):
        return abs(0.5 * sum(v[i][0] * v[i - 1][1] - v[i - 1][0] * v[i][1] for i in range(len(v))))
    return sum(p['quantity'] * (math.pi * p['radius'] ** 2 if 'radius' in p else area(p['vertices']))
               for p in pieces)


def solve_one(f):
    d = json.load(open(f))
    base = os.path.basename(f)
    outp = os.path.join(a.out, base)
    cmd = [sys.executable, '-I', solver, f, outp,
           '--budget', a.budget, '--threads', a.threads, '--sparrow', a.sparrow]
    seed_log = ''
    if a.seeds:
        seed_log = os.path.join(a.out, f'seed_results_{os.path.splitext(base)[0]}.csv')
        cmd += ['--seeds', a.seeds, '--seed-log', seed_log]
    cmd += a.extra.split()
    r = subprocess.run(cmd, capture_output=True, text=True)
    try:
        j = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        return base, None, None, r.stderr[-300:], seed_log
    c = subprocess.run([sys.executable, os.path.join(here, 'checker.py'), f, outp], capture_output=True, text=True)
    try:
        cj = json.loads(c.stdout.strip().splitlines()[-1])
    except Exception:
        cj = {'valid': 'ERR', 'n': -1}
    row = [base, sum(p['quantity'] for p in d['pieces']), round(set_area(d['pieces']) / 1e6, 4),
           j['n'], j['util'], round(j['WA']), '+'.join(map(str, j['blocks'])), j['time_s'],
           cj['valid'], cj['n']]
    return base, row, j, r.stderr.strip()[-200:], seed_log


with open(a.results, 'w', newline='', encoding='utf-8') as fh:
    w = csv.writer(fh)
    w.writerow(['file', 'pieces_per_set', 'A_set_m2', 'n', 'util', 'WA',
                'blocks', 'time_s', 'checker_valid', 'checker_n'])
    seed_logs = []
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as ex:
        for base, row, j, err, seed_log in ex.map(solve_one, sample):   # keeps input order
            if row is None:
                print('FAIL', base, err, flush=True)
                continue
            w.writerow(row)
            fh.flush()
            if seed_log:
                seed_logs.append(seed_log)
            print(base, 'n=%d' % row[3], 'util=%s' % row[4], 'blocks=%s' % row[6],
                  'time=%ss' % row[7], 'checker:', row[8], row[9], flush=True)

if seed_logs:
    header, all_rows = None, []
    for p in seed_logs:
        if not os.path.exists(p):
            continue
        with open(p, newline='', encoding='utf-8') as f:
            rd = csv.reader(f)
            h = next(rd, None)
            if h is None:
                continue
            header = header or h
            all_rows.extend(rd)
    if header:
        allp = os.path.join(a.out, 'seed_results_all.csv')
        with open(allp, 'w', newline='', encoding='utf-8') as f:
            wr = csv.writer(f)
            wr.writerow(header)
            wr.writerows(all_rows)
        print('Seed results all:', allp, flush=True)
