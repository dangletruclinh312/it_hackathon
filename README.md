# 🧵 Fabric Pattern Nesting with sparrow + Block Tiling

> **IT Hackathon 2026** — pack as many complete garment sets as possible onto a 6000 × 1500 mm fabric roll.

![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python)
![Rust](https://img.shields.io/badge/Rust-1.90%2B-orange?logo=rust)
![Checker](https://img.shields.io/badge/checker-10%2F10%20valid-brightgreen)
![Utilization](https://img.shields.io/badge/avg%20utilization-79.7%25-success)

---

## 💡 Approach

All of this lives in `solve.py`:

1. 🧩 **Nest small blocks (phase 1).** The [sparrow](https://github.com/JeroenGar/sparrow) nesting solver packs *k* complete sets into a 1500 mm high strip, for k = 1 … 8 (more seeds when there are spare threads). These small problems converge fast.
2. 🧲 **Interlock the blocks.** Instead of butting bounding boxes together, each block slides left into the previous blocks' outline. Every block also has a 180°-rotated version, which often fits the previous one's edge better. The slide is computed from per-height profiles (0.2 mm bins) of the pieces grown by 1.012 mm, so the gap stays ≥ 1 mm.
3. 📏 **Plan the roll.** An exact dynamic program over *(sets placed, last block pose)* uses the pairwise interlock offsets and picks the sequence that fits the most sets into 6000 mm.
4. 🎯 **Focus the remaining time (phase 2).** The DP also reports which block would need to shrink the least to fit one more set. The last ~30 % of the time warm-starts sparrow on those blocks, then the roll is planned again.
5. ✅ **Self-check.** Shapely re-validates the final layout. If it fails, the solver falls back to plain bounding-box tiling, and only writes an empty solution if that fails too.

---

## 🆕 Changes since the last commit (`9b95fcf`)

**Result:** 196 sets on the 10-file benchmark (79.7 % average utilization), up from 190–192 (77.1–78.1 %). All 10 layouts still pass `checker.py`. Details in the [benchmark](#-benchmark-10-training-sets-budget-100-s-2-threads-each).

### Algorithm upgrades (`solve.py`)
- **Interlocking blocks.** Blocks slide into the outline of the blocks already placed instead of being joined at their bounding boxes. A 180°-rotated version of every block is tried as well.
- **Exact planner.** The 0.01 mm grid knapsack is replaced by an exact DP over *(sets placed, last block pose)* that uses the real interlock offsets. It takes about the same time as before (~0.2–0.3 s), but it plans the interlocked layout and has no grid rounding.
- **Phase 2 warm start.** About 30 % of the time goes to continuing sparrow from its best block, for the block sizes closest to fitting one more set (`--phase2`, 0 = off).
- **Fallback.** If the final check fails, the solver falls back to plain bounding-box tiling before giving up with an empty solution.
- **More seeds on big machines.** `--seeds auto` (default) adds seeds when there are more threads than block sizes.

### Bug fixes
- Parallel sparrow runs each get their own folder; they used to share one `output/` folder and `log.txt`.
- A relative `--sparrow` path now works (it is made absolute before use).
- The sparrow time limit leaves room for start-up, and the process timeout was widened, so blocks are no longer lost to timeouts.
- Circle pieces are packed as polygons that contain them, instead of stopping the solver.
- The solver no longer overwrites `seed_results.csv` on every run (`--seed-log` is now off by default).
- Gap checks use Shapely's `dwithin` query instead of buffering every polygon (about 25–35 % faster, though both take only hundredths of a second).

### Speed
**Not faster: the upgrade gives better layouts in the same time.** The solver uses its whole `--budget` on purpose, because sparrow keeps improving blocks for as long as it runs. Wall time per file is about the same: 92.1 s new vs 93.0 s old on average, with `--budget 100`.

Steps after sparrow, measured on the same machine (one thread):

| Step | Old | New |
|---|---:|---:|
| Plan the roll | 0.20–0.24 s | 0.20–0.28 s |
| Final layout check (320–702 pieces) | 0.02–0.04 s | 0.02–0.03 s |
| Check one block | 8–11 ms | 6–7 ms |

These steps take under half a second either way. Almost all the time is sparrow, so the default `--reserve` dropped from 10 s to 8 s, leaving 2 s more for sparrow.

`batch.py --jobs N` makes a benchmark faster to run: 10 files took about 3.5 minutes with `--jobs 5` instead of about 16 minutes one at a time. It loads the CPU heavily, though.

### Tooling
- `batch.py`: new `--jobs N` (solve several files at once) and `--extra` (pass options to the solver). The default data folder is now `train/`, and set area is computed from the instance instead of a hard-coded fabric size.
- `solve_baseline.py` is the original solver, kept for comparison.
- `results.csv` holds the new benchmark.
- `.gitignore` now also ignores: sparrow's `/output/` folder (when run by hand), per-instance `seed_results_*.csv` logs, Python virtual environments and caches, OS files (`Thumbs.db`, `desktop.ini`, `.DS_Store`) and `.claude/settings.local.json`.

### Still to do
- The layout images below are from the previous solver and have not been regenerated.
- `sparrow/` is committed as a submodule pointer (commit `6186a79`), but the repo has no `.gitmodules`. Anyone cloning the repo gets an empty `sparrow/` folder and has to clone sparrow by hand (see Installation).

---

## 📸 Proof: results

Every layout below passes the independent checker (`checker.py`), with **no overlaps** and a **≥ 1 mm gap** between pieces.

**🥇 `set_000002`: 27 sets, 84.1 % utilization**
![set_000002 layout](docs/images/set_000002.svg)

**`set_000000`: 29 sets, 80.9 % utilization**
![set_000000 layout](docs/images/set_000000.svg)

**`set_000004`: 13 sets, 75.0 % utilization (30 pieces per set, the hardest case)**
![set_000004 layout](docs/images/set_000004.svg)

### 📊 Benchmark (10 training sets, budget 100 s, 2 threads each)

| File | Pieces / set | Sets placed | Utilization | Waste area (mm²) | Time (s) | Checker |
|---|---:|---:|---:|---:|---:|:---:|
| set_000000 | 12 | 30 | 83.6 % | 1,472,151 | 92.6 | ✅ |
| set_000001 | 19 | 23 | 81.7 % | 1,647,704 | 91.3 | ✅ |
| set_000002 | 26 | 27 | **84.1 %** | 1,428,882 | 91.7 | ✅ |
| set_000003 | 25 | 16 | 77.9 % | 1,990,662 | 92.3 | ✅ |
| set_000004 | 30 | 14 | 80.8 % | 1,729,176 | 91.8 | ✅ |
| set_000005 | 13 | 21 | 80.1 % | 1,794,270 | 92.0 | ✅ |
| set_000006 | 14 | 15 | 74.4 % | 2,301,474 | 92.1 | ✅ |
| set_000007 | 21 | 14 | 76.2 % | 2,146,731 | 91.9 | ✅ |
| set_000008 | 32 | 10 | 76.1 % | 2,149,982 | 92.5 | ✅ |
| set_000009 | 17 | 26 | 81.7 % | 1,647,040 | 93.2 | ✅ |
| **Average** | | **196 total** | **79.7 %** | | | **10 / 10** |

Same 10 files, same machine and settings:

| Solver | Total sets | Avg utilization |
|---|---:|---:|
| Original (`solve_baseline.py`, earlier run in the README) | 192 | 78.1 % |
| Original (`solve_baseline.py`, rerun) | 190 | 77.1 % |
| New, phase 2 off (`--phase2 0`) | 195 | 79.6 % |
| **New (default)** | **196** | **79.7 %** |

Raw data: [`results.csv`](results.csv). To browse every layout, run the batch script and open `out/gallery.html`.

---

## 📁 Project structure

| File | Purpose |
|---|---|
| 🧠 `solve.py` | The solver |
| 🧾 `solve_baseline.py` | The original solver (bounding-box tiling, one phase), kept for comparison |
| 🔍 `checker.py` | Independent checker that follows the contest statement |
| 🏃 `batch.py` | Runs a random sample (seed 2026) or chosen indices (`--pick`), then scores each with `checker.py` |
| 🎨 `visualize.py` | Draws layouts as SVG and builds `gallery.html` |
| 📈 `compare_experiments.py` | Compares results from different runs |
| 🗂️ `train/` | Training instances (`set_000000.json` …) |
| 🦀 `sparrow/` | The sparrow nesting solver (Rust) |

---

## ⚙️ Installation

1. **Python 3.10+** 🐍
   ```bash
   pip install shapely
   ```
2. **Build sparrow** 🦀 (Rust ≥ 1.90, get it at <https://rustup.rs>)
   ```bash
   git clone https://github.com/JeroenGar/sparrow.git
   cd sparrow && cargo build --release
   ```
   The binary ends up at `sparrow/target/release/sparrow` (`sparrow.exe` on Windows).
   Tested with sparrow **0.3.0** (commit `6186a79`) and Rust 1.91. Other versions may change the input format (`orientation.rotation`, `min_item_separation`).

---

## 🚀 Usage

```bash
# Solve one instance
python solve.py train/set_000000.json out.json --budget 100 --threads 2 --sparrow sparrow/target/release/sparrow.exe

# Verify the result
python checker.py train/set_000000.json out.json

# Solve and score 10 instances, 5 at a time
python batch.py 10 --data train --sparrow sparrow/target/release/sparrow.exe --budget 100 --threads 2 --jobs 5

# Compare with the original solver
python batch.py 10 --solver solve_baseline.py --results old.csv --out out_baseline ...
python compare_experiments.py old.csv results.csv
```

Useful `solve.py` options:

| Option | Default | Meaning |
|---|---|---|
| `--budget` | 105 | Total wall-clock seconds |
| `--threads` | CPU count | sparrow runs in parallel |
| `--seeds` | `auto` | Seeds per k; `auto` fills spare threads |
| `--phase2` | 0.3 | Share of sparrow time for warm-start refinement (0 = off) |
| `--no-compact` | off | Old plain bounding-box tiling |
| `--seed-log` | off | CSV with every sparrow run |
| `--reserve` | 8 | Seconds kept for planning, checking and SVG |

Example checker output:
```json
{"valid": true, "n": 29, "utilization": 0.80855, "min_gap": 1.004788, "errors": []}
```

💡 `--threads` sets how many block sizes *k* run in parallel (one worker each). More CPU cores give better results.

---

## 📜 License & credits

- 🙏 **sparrow** is MIT-licensed, © 2025 Jeroen Gardeyn, KU Leuven. Credit it in the proposal and report.
- 📄 Paper: Gardeyn, Vanden Berghe, Wauters, *"An open-source heuristic to reboot 2D nesting research"*, [arXiv:2509.13329](https://arxiv.org/abs/2509.13329).
- ⚠️ **Ask the organizers** whether external programs (sparrow, written in Rust) are allowed in submissions, and whether to submit code or only results. The problem statement does not say.
