"""V14.6b Stage 2A — synthetic benchmark of the future external-training worker pipeline.

Synthetic only. No row of any external or research dataset is read. The generator reproduces only the
*shape* of the approved mapping 4bd34397 (dataset 17df4f1f v2):

* 27 numeric features + 2 categorical features (4 and 8 categories) = 29 features;
* group column with groups of 24 rows (graph_instance_id: 16 groups x 24 rows at n = 384);
* an artificially generated continuous target.

Pipeline measured per implementation (pure Python / NumPy):
  generate -> HMAC group split 70/15/15 (whole groups, no overlap) -> fit preprocessing on train
  (median impute, z-score, one-hot with min_frequency/max_categories) -> ridge (closed form, alpha grid
  selected on validation) -> metrics on validation/test -> row accounting -> checksums.

Nothing is persisted: no model, no dataset, no metrics file unless --json-out is given explicitly.

Usage:
  python3 -I worker_benchmark.py --impl python --rows 384           # one measurement, JSON to stdout
  python3 -I worker_benchmark.py --suite --repeat 3                 # every impl x size in subprocesses
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import math
import os
import random
import resource
import statistics
import subprocess
import sys
import time
from typing import Any

NUMERIC = 27
CATEGORIES = (4, 8)          # graph_family_id, entry_component_type
GROUP_SIZE = 24              # rows per graph_instance_id
FRACTIONS = (0.70, 0.85)     # cumulative train / validation boundaries
MIN_ROWS = (200, 40, 40)
ALPHAS = (0.01, 0.1, 1.0, 10.0, 100.0)
MIN_FREQUENCY = 5
MAX_CATEGORIES = 20
SEED = 20261116
SPLIT_KEY = b"benchmark-only-not-a-secret"   # stand-in for the server HMAC key
SIZES = (384, 1_000, 10_000, 50_000)


def canonical(value: Any) -> str:
    """Stable digest; floats rounded to 9 significant digits so both implementations can agree."""
    def norm(v: Any) -> Any:
        if isinstance(v, float):
            return float(f"{v:.9g}")
        if isinstance(v, dict):
            return {k: norm(v[k]) for k in sorted(v)}
        if isinstance(v, (list, tuple)):
            return [norm(x) for x in v]
        return v
    return hashlib.sha256(json.dumps(norm(value), separators=(",", ":"), sort_keys=True).encode()).hexdigest()


# --------------------------------------------------------------------------- synthetic data
def generate(n: int) -> dict[str, Any]:
    rng = random.Random(SEED)
    groups = max(1, math.ceil(n / GROUP_SIZE))
    weights = [rng.uniform(-2.0, 2.0) for _ in range(NUMERIC)]
    cat_effect = [[rng.uniform(-5.0, 5.0) for _ in range(k)] for k in CATEGORIES]
    # Per-group structural block (like graph features that are constant within a graph instance).
    group_base = [[rng.gauss(0.0, 1.0) for _ in range(NUMERIC)] for _ in range(groups)]
    group_family = [rng.randrange(CATEGORIES[0]) for _ in range(groups)]
    rows_num, rows_cat, group_ids, target = [], [], [], []
    for i in range(n):
        g = i // GROUP_SIZE
        x = [group_base[g][j] * (j < 15) + rng.gauss(0.0, 1.0) * (j >= 15) for j in range(NUMERIC)]
        if rng.random() < 0.01:                       # 1 % missing cells exercise median imputation
            x[rng.randrange(NUMERIC)] = None
        c = [group_family[g], rng.randrange(CATEGORIES[1])]
        y = 50.0 + sum(w * (v or 0.0) for w, v in zip(weights, x, strict=True))
        y += cat_effect[0][c[0]] + cat_effect[1][c[1]]
        y += rng.gauss(0.0, 3.0)
        rows_num.append(x)
        rows_cat.append(c)
        group_ids.append(f"g{g:06d}")
        target.append(min(100.0, max(0.0, y)))
    return {"num": rows_num, "cat": rows_cat, "group": group_ids, "y": target}


def group_split(group_ids: list[str]) -> list[int]:
    """Whole groups, ordered by HMAC token, assigned by cumulative row share before the group."""
    sizes: dict[str, int] = {}
    for g in group_ids:
        sizes[g] = sizes.get(g, 0) + 1
    order = sorted(sizes, key=lambda g: hmac.new(SPLIT_KEY, g.encode(), hashlib.sha256).hexdigest())
    total, acc, part_of = len(group_ids), 0, {}
    for g in order:
        share = acc / total
        part_of[g] = 0 if share < FRACTIONS[0] else 1 if share < FRACTIONS[1] else 2
        acc += sizes[g]
    return [part_of[g] for g in group_ids]


# --------------------------------------------------------------------------- pure Python
def run_python(data: dict[str, Any]) -> dict[str, Any]:
    part = group_split(data["group"])
    idx = [[i for i, p in enumerate(part) if p == s] for s in range(3)]
    tr = idx[0]
    medians, means, scales = [], [], []
    for j in range(NUMERIC):
        col = sorted(data["num"][i][j] for i in tr if data["num"][i][j] is not None)
        med = statistics.median(col)
        filled = [data["num"][i][j] if data["num"][i][j] is not None else med for i in tr]
        mu = math.fsum(filled) / len(filled)
        var = math.fsum((v - mu) ** 2 for v in filled) / len(filled)
        medians.append(med)
        means.append(mu)
        scales.append(math.sqrt(var) if var > 1e-12 else 1.0)
    levels = []
    for k in range(len(CATEGORIES)):
        counts: dict[int, int] = {}
        for i in tr:
            counts[data["cat"][i][k]] = counts.get(data["cat"][i][k], 0) + 1
        keep = sorted(v for v, c in counts.items() if c >= MIN_FREQUENCY)[: MAX_CATEGORIES - 1]
        levels.append(keep)

    def design(i: int) -> list[float]:
        row = []
        for j in range(NUMERIC):
            v = data["num"][i][j]
            row.append(((medians[j] if v is None else v) - means[j]) / scales[j])
        for k, keep in enumerate(levels):
            v = data["cat"][i][k]
            row.extend(1.0 if v == level else 0.0 for level in keep)
            row.append(0.0 if v in keep else 1.0)     # "other" bucket
        return row

    xs = [[design(i) for i in s] for s in idx]
    ys = [[data["y"][i] for i in s] for s in idx]
    d = len(xs[0][0])
    y_mean = math.fsum(ys[0]) / len(ys[0])
    gram = [[0.0] * d for _ in range(d)]
    rhs = [0.0] * d
    for row, y in zip(xs[0], ys[0], strict=True):
        t = y - y_mean
        for a in range(d):
            ra = row[a]
            rhs[a] += ra * t
            ga = gram[a]
            for b in range(a, d):
                ga[b] += ra * row[b]
    for a in range(d):
        for b in range(a):
            gram[a][b] = gram[b][a]

    def solve(alpha: float) -> list[float]:
        m = [gram[a][:] + [rhs[a]] for a in range(d)]
        for a in range(d):
            m[a][a] += alpha
        for c in range(d):
            p = max(range(c, d), key=lambda r: abs(m[r][c]))
            m[c], m[p] = m[p], m[c]
            div = m[c][c]
            m[c] = [v / div for v in m[c]]
            for r in range(d):
                if r != c and m[r][c] != 0.0:
                    f = m[r][c]
                    m[r] = [cur - f * src for cur, src in zip(m[r], m[c], strict=True)]
        return [m[a][d] for a in range(d)]

    def predict(coef: list[float], x: list[list[float]]) -> list[float]:
        return [min(100.0, max(0.0, y_mean + math.fsum(c * v for c, v in zip(coef, row, strict=True)))) for row in x]

    best = None
    for alpha in ALPHAS:
        coef = solve(alpha)
        err = [p - t for p, t in zip(predict(coef, xs[1]), ys[1], strict=True)]
        rmse = math.sqrt(math.fsum(e * e for e in err) / len(err))
        if best is None or rmse < best[1] - 1e-12:
            best = (alpha, rmse, coef)
    alpha, _, coef = best
    return finish(data, part, {"medians": medians, "means": means, "scales": scales, "levels": levels},
                  alpha, coef, [predict(coef, xs[s]) for s in (1, 2)], [ys[1], ys[2]])


# --------------------------------------------------------------------------- NumPy
def run_numpy(data: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    part = np.asarray(group_split(data["group"]))
    num = np.array([[np.nan if v is None else v for v in r] for r in data["num"]], dtype=np.float64)
    cat = np.asarray(data["cat"], dtype=np.int64)
    y = np.asarray(data["y"], dtype=np.float64)
    tr = part == 0
    medians = np.nanmedian(num[tr], axis=0)
    filled = np.where(np.isnan(num), medians, num)
    means = filled[tr].mean(axis=0)
    var = filled[tr].var(axis=0)
    scales = np.where(var > 1e-12, np.sqrt(var), 1.0)
    blocks = [(filled - means) / scales]
    levels = []
    for k in range(len(CATEGORIES)):
        vals, counts = np.unique(cat[tr, k], return_counts=True)
        keep = sorted(int(v) for v, c in zip(vals, counts, strict=True) if c >= MIN_FREQUENCY)[: MAX_CATEGORIES - 1]
        levels.append(keep)
        onehot = (cat[:, k : k + 1] == np.asarray(keep)[None, :]).astype(np.float64)
        other = (~np.isin(cat[:, k], keep)).astype(np.float64)[:, None]
        blocks += [onehot, other]
    x = np.hstack(blocks)
    y_mean = y[tr].mean()
    gram = x[tr].T @ x[tr]
    rhs = x[tr].T @ (y[tr] - y_mean)
    best = None
    for alpha in ALPHAS:
        coef = np.linalg.solve(gram + alpha * np.eye(gram.shape[0]), rhs)
        pv = np.clip(y_mean + x[part == 1] @ coef, 0.0, 100.0)
        rmse = float(np.sqrt(np.mean((pv - y[part == 1]) ** 2)))
        if best is None or rmse < best[1] - 1e-12:
            best = (alpha, rmse, coef)
    alpha, _, coef = best
    preds = [np.clip(y_mean + x[part == s] @ coef, 0.0, 100.0).tolist() for s in (1, 2)]
    return finish(data, part.tolist(), {"medians": medians.tolist(), "means": means.tolist(),
                  "scales": scales.tolist(), "levels": levels}, alpha, coef.tolist(), preds,
                  [y[part == 1].tolist(), y[part == 2].tolist()])


# --------------------------------------------------------------------------- shared tail
def finish(data, part, prep, alpha, coef, preds, truths) -> dict[str, Any]:
    n = len(data["y"])
    counts = [part.count(s) for s in range(3)]
    groups = [{g for g, p in zip(data["group"], part, strict=True) if p == s} for s in range(3)]
    overlap = len(groups[0] & groups[1]) + len(groups[0] & groups[2]) + len(groups[1] & groups[2])

    def metrics(p, t):
        err = [a - b for a, b in zip(p, t, strict=True)]
        mu = math.fsum(t) / len(t)
        sst = math.fsum((v - mu) ** 2 for v in t)
        sse = math.fsum(e * e for e in err)
        return {"mae": math.fsum(abs(e) for e in err) / len(err), "rmse": math.sqrt(sse / len(err)),
                "r2": 1.0 - sse / sst if sst else 0.0}

    return {
        "rows": n,
        "accounting": {"train": counts[0], "validation": counts[1], "test": counts[2],
                       "sum_equals_rows": sum(counts) == n, "group_overlap": overlap,
                       "min_rows_ok": all(c >= m for c, m in zip(counts, MIN_ROWS, strict=True))},
        "alpha": alpha,
        "design_width": len(coef),
        "metrics": {"validation": metrics(preds[0], truths[0]), "test": metrics(preds[1], truths[1])},
        "preprocessing_checksum": canonical(prep),
        "model_checksum": canonical({"alpha": alpha, "coef": coef}),
    }


def measure(impl: str, rows: int) -> dict[str, Any]:
    t0 = time.perf_counter()
    data = generate(rows)
    t1, c1 = time.perf_counter(), time.process_time()
    result = (run_python if impl == "python" else run_numpy)(data)
    t2, c2 = time.perf_counter(), time.process_time()
    usage = resource.getrusage(resource.RUSAGE_SELF)
    result.update({
        "impl": impl,
        "generate_wall_s": round(t1 - t0, 4),
        "pipeline_wall_s": round(t2 - t1, 4),
        "pipeline_cpu_s": round(c2 - c1, 4),
        "cpu_utilisation": round((c2 - c1) / (t2 - t1), 2) if t2 > t1 else None,
        "peak_rss_mib": round(usage.ru_maxrss / 1024, 1),     # Linux: KiB
        "python": sys.version.split()[0],
    })
    if impl == "numpy":
        import numpy as np
        result["numpy"] = np.__version__
    return result


def suite(repeat: int, sizes: tuple[int, ...], impls: tuple[str, ...], threads: str) -> list[dict[str, Any]]:
    env = dict(os.environ, OMP_NUM_THREADS=threads, OPENBLAS_NUM_THREADS=threads, MKL_NUM_THREADS=threads,
               PYTHONHASHSEED="0")
    out = []
    for impl in impls:
        for rows in sizes:
            runs = []
            for _ in range(repeat):
                proc = subprocess.run([sys.executable, "-I", __file__, "--impl", impl, "--rows", str(rows)],
                                      capture_output=True, text=True, env=env, check=True)
                runs.append(json.loads(proc.stdout))
            first = runs[0]
            out.append({
                "impl": impl, "rows": rows, "repeat": repeat, "blas_threads": threads,
                "pipeline_wall_s_median": statistics.median(r["pipeline_wall_s"] for r in runs),
                "pipeline_cpu_s_median": statistics.median(r["pipeline_cpu_s"] for r in runs),
                "cpu_utilisation_median": statistics.median(r["cpu_utilisation"] for r in runs),
                "generate_wall_s_median": statistics.median(r["generate_wall_s"] for r in runs),
                "peak_rss_mib_max": max(r["peak_rss_mib"] for r in runs),
                "deterministic_across_runs": len(
                    {(r["model_checksum"], r["preprocessing_checksum"]) for r in runs}
                ) == 1,
                "model_checksum": first["model_checksum"], "preprocessing_checksum": first["preprocessing_checksum"],
                "accounting": first["accounting"], "alpha": first["alpha"], "design_width": first["design_width"],
                "test_rmse": round(first["metrics"]["test"]["rmse"], 6),
                "test_r2": round(first["metrics"]["test"]["r2"], 6),
            })
            print(f"{impl:6} rows={rows:>6} wall={out[-1]['pipeline_wall_s_median']:.3f}s "
                  f"rss={out[-1]['peak_rss_mib_max']}MiB det={out[-1]['deterministic_across_runs']}", file=sys.stderr)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--impl", choices=("python", "numpy"))
    ap.add_argument("--rows", type=int)
    ap.add_argument("--suite", action="store_true")
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--threads", default="1")
    ap.add_argument("--impls", default="python,numpy")
    ap.add_argument("--json-out")
    a = ap.parse_args()
    if a.suite:
        res = suite(a.repeat, SIZES, tuple(a.impls.split(",")), a.threads)
    else:
        res = measure(a.impl, a.rows)
    text = json.dumps(res, indent=2)
    if a.json_out:
        with open(a.json_out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
