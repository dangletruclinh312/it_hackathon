#!/usr/bin/env python3
import csv, sys, statistics

def load(path):
    rows = {}
    with open(path, newline='', encoding='utf-8') as f:
        for r in csv.DictReader(f):
            rows[r['file']] = r
    return rows

def fnum(x):
    try:
        return float(x)
    except Exception:
        return 0.0

if len(sys.argv) != 3:
    sys.exit('Dung: python compare_experiments.py baseline_results.csv multiseed_results.csv')

base = load(sys.argv[1])
multi = load(sys.argv[2])
files = sorted(set(base) & set(multi))
if not files:
    sys.exit('Khong co file chung')

b_util = [fnum(base[f]['util']) for f in files]
m_util = [fnum(multi[f]['util']) for f in files]
b_time = [fnum(base[f]['time_s']) for f in files]
m_time = [fnum(multi[f]['time_s']) for f in files]

inc = sum(1 for b, m in zip(b_util, m_util) if m > b + 1e-12)
dec = sum(1 for b, m in zip(b_util, m_util) if m < b - 1e-12)

def valid_rate(rows):
    ok = sum(1 for f in files if str(rows[f].get('checker_valid', '')).lower() == 'true')
    return ok, ok / len(files)

bv, bvr = valid_rate(base)
mv, mvr = valid_rate(multi)

print('So file:', len(files))
print(f'Baseline  avg={statistics.mean(b_util):.5f} max={max(b_util):.5f} '
      f'min={min(b_util):.5f} avg_time={statistics.mean(b_time):.2f}s')
print(f'MultiSeed avg={statistics.mean(m_util):.5f} max={max(m_util):.5f} '
      f'min={min(m_util):.5f} avg_time={statistics.mean(m_time):.2f}s')
print(f'Utility tang: {inc}, giam: {dec}, bang/khac: {len(files) - inc - dec}')
print(f'Checker valid: Baseline {bv}/{len(files)} ({bvr:.2%}), '
      f'MultiSeed {mv}/{len(files)} ({mvr:.2%})')