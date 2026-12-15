"""Plain-language reasons for a prediction, and a 'who to look at first' list.

Reasons use a what-if test that works for every model type: swap one value for the typical
value from training and see how far the prediction moves. The biggest moves are the reasons.
"""
import numpy as np
import pandas as pd

from services.data_loader import is_text


def reference_values(df: pd.DataFrame, X_encoded: pd.DataFrame, feats: list) -> dict:
    """Typical value per feature: median for numbers, most common value for categories."""
    ref = {}
    for c in feats:
        raw = df[c].dropna()
        if is_text(df[c]) or pd.api.types.is_bool_dtype(df[c]):
            display = str(raw.astype(str).mode().iloc[0]) if len(raw) else ''
        else:
            num = pd.to_numeric(raw, errors='coerce').dropna()
            display = float(num.median()) if len(num) else 0.0
        ref[c] = {'encoded': float(X_encoded[c].median()), 'display': display}
    return ref


def encode(bundle: dict, rows: list) -> pd.DataFrame:
    """Turn raw input dicts into the numeric frame the model was trained on.
    A blank or unknown value becomes the typical training value, never 0."""
    feats = bundle['feature_columns']
    ref = bundle.get('reference', {})
    encoders = bundle.get('encoders', {})
    X = pd.DataFrame([{c: r.get(c) for c in feats} for r in rows], columns=feats)
    for c in feats:
        typical = ref.get(c, {}).get('encoded', 0.0)
        if c in encoders:
            known = set(encoders[c].classes_)
            X[c] = [encoders[c].transform([str(v)])[0] if v is not None and str(v) in known else typical for v in X[c]]
        else:
            X[c] = pd.to_numeric(X[c], errors='coerce')
        X[c] = X[c].astype(float).fillna(typical)
    return X


def _score(bundle, X: pd.DataFrame, class_index=None):
    Xs = bundle['scaler'].transform(X)
    model = bundle['model']
    if bundle['problem_type'] == 'classification' and hasattr(model, 'predict_proba'):
        p = model.predict_proba(Xs)
        return p[:, class_index] if class_index is not None else p
    return model.predict(Xs).astype(float)


def _fmt(v):
    if isinstance(v, float):
        return f'{v:,.1f}'.rstrip('0').rstrip('.') if abs(v) < 1e6 else f'{v:,.0f}'
    return str(v)


def reasons(bundle: dict, raw: dict, X_row: pd.DataFrame, class_index=None, label=None, top: int = 3) -> list:
    """The features that move this prediction most, compared with a typical value."""
    ref = bundle.get('reference', {})
    base = float(_score(bundle, X_row, class_index)[0])
    out = []
    for c in bundle['feature_columns']:
        if c not in ref:
            continue
        typical = ref[c]['encoded']
        if float(X_row.iloc[0][c]) == typical:
            continue
        alt = X_row.copy()
        alt[c] = typical
        delta = base - float(_score(bundle, alt, class_index)[0])
        if abs(delta) < 1e-6:
            continue
        given = raw.get(c)
        given = _fmt(float(given)) if isinstance(given, (int, float)) else str(given)
        typical_text = _fmt(ref[c]['display'])
        if class_index is not None:
            effect = f"{'raises' if delta > 0 else 'lowers'} the chance of \"{label}\" by {abs(delta) * 100:.0f} points"
        else:
            effect = f"{'raises' if delta > 0 else 'lowers'} the prediction by {_fmt(abs(delta))}"
        out.append({'feature': c, 'value': given, 'typical': typical_text, 'impact': round(delta, 4),
                    'text': f'{c} is {given} (typical {typical_text}), which {effect}.'})
    return sorted(out, key=lambda r: -abs(r['impact']))[:top]


def concern_class(y_labels: pd.Series) -> str:
    """The outcome worth flagging: the rarer class (for example 'no' when most learners pass)."""
    return str(y_labels.astype(str).value_counts().idxmin())
