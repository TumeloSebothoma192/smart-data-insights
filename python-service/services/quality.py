"""Checks that stop the dashboard from reporting results that look good but mean nothing.

- ID columns (one unique value per row) describe *which* row it is, not anything about it.
- Near-duplicate measures (|r| >= 0.95) usually record the same thing twice.
- Target leakage: a feature that already contains the answer (for example the final score
  when predicting pass/fail) makes a model look perfect and fail on real data.
"""
import re

import numpy as np
import pandas as pd

ID_NAME = re.compile(r'(^id$|_id$|^id_|\bid\b|uuid|guid|number$|_no$|^no$|code$|reference|^ref)', re.IGNORECASE)
NEAR_DUPLICATE = 0.95
LEAKAGE_CORR = 0.95
LEAKAGE_SPLIT = 0.99


def id_columns(df: pd.DataFrame) -> list:
    """Columns that identify a row rather than describe it."""
    out = []
    n = len(df)
    if n < 5:
        return out
    for c in df.columns:
        s = df[c].dropna()
        if len(s) < n * 0.95 or s.nunique() != len(s):
            continue  # not one unique value per row
        if ID_NAME.search(str(c)):
            out.append(c)
            continue
        num = pd.to_numeric(s, errors='coerce')
        if num.notna().all() and np.all(np.mod(num, 1) == 0):
            steps = np.diff(np.sort(num.values))
            if len(steps) and np.all(steps == 1):
                out.append(c)  # a 1, 2, 3 ... row counter
    return out


def near_duplicate_pairs(corr: dict, threshold: float = NEAR_DUPLICATE) -> list:
    cols, matrix = corr.get('columns') or [], corr.get('matrix') or []
    pairs = []
    for i in range(len(cols)):
        for j in range(i + 1, len(cols)):
            v = matrix[i][j]
            if v is not None and abs(v) >= threshold:
                pairs.append({'a': cols[i], 'b': cols[j], 'value': v})
    return sorted(pairs, key=lambda p: -abs(p['value']))


def _single_split_accuracy(x: pd.Series, y: pd.Series) -> float:
    """Best accuracy of a single threshold on x for predicting y (a one-question decision stump)."""
    df = pd.DataFrame({'x': pd.to_numeric(x, errors='coerce'), 'y': y.astype(str)}).dropna()
    if len(df) < 10 or not 2 <= df['y'].nunique() <= 10:
        return 0.0
    if len(df) > 2000:
        df = df.sample(2000, random_state=0)
    xs, ys = df['x'].values, df['y'].values
    classes = list(pd.unique(ys))
    thresholds = np.unique(np.quantile(xs, np.linspace(0, 1, 201)))  # at most ~200 cut-offs
    best = 0.0
    for t in thresholds:
        left, right = ys[xs <= t], ys[xs > t]
        for a in classes:
            for b in classes:
                if a == b:
                    continue
                acc = ((left == a).sum() + (right == b).sum()) / len(ys)
                best = max(best, acc)
    return float(best)


def leakage_features(df: pd.DataFrame, target: str, feats: list) -> dict:
    """Features that give the target away. Returns {column: reason}."""
    if not target or target not in df.columns:
        return {}
    y = df[target]
    y_num = pd.to_numeric(y, errors='coerce')
    target_is_number = y_num.notna().mean() > 0.95 and y_num.nunique() > 10
    out = {}
    for c in feats:
        x = pd.to_numeric(df[c], errors='coerce')
        if x.notna().mean() < 0.9 or x.nunique() < 3:
            continue
        if target_is_number:
            r = x.corr(y_num)
            if r is not None and not np.isnan(r) and abs(r) >= LEAKAGE_CORR:
                out[c] = f'moves almost exactly with {target} (r = {r:.2f}), so it probably is {target} or is calculated from it'
        else:
            acc = _single_split_accuracy(x, y)
            if acc >= LEAKAGE_SPLIT:
                out[c] = f'one cut-off on {c} alone predicts {target} {acc:.0%} of the time, so {target} is probably decided from it'
    return out
