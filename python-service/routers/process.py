import re

from fastapi import APIRouter, File, UploadFile, Form, HTTPException
import numpy as np
import pandas as pd
from services.statement import detect_and_analyze, reporter_overrides
from services.data_loader import UnreadableFile, load_dataframe, clean_dataframe, get_column_types, safe
from services.quality import NEAR_DUPLICATE, id_columns, near_duplicate_pairs

router = APIRouter()


def _series_to_float(series):
    return pd.to_numeric(series, errors='coerce')


def _build_time_series(df, numeric_cols):
    # Only real date columns (clean_dataframe already parsed text dates); numeric columns named
    # like 'time_spent' must not be read as timestamps.
    date_cols = [c for c in df.columns if pd.api.types.is_datetime64_any_dtype(df[c])]
    if not date_cols or not numeric_cols:
        return None
    date_col = date_cols[0]
    metric_col = numeric_cols[0]
    tmp = df[[date_col, metric_col]].copy()
    tmp[date_col] = pd.to_datetime(tmp[date_col], errors='coerce')
    tmp[metric_col] = pd.to_numeric(tmp[metric_col], errors='coerce')
    tmp = tmp.dropna()
    if tmp.empty:
        return None
    tmp['period'] = tmp[date_col].dt.to_period('M').astype(str)
    grouped = tmp.groupby('period')[metric_col].sum().reset_index().head(24)
    return {
        'date_column': date_col,
        'metric_column': metric_col,
        'points': [{'period': str(r['period']), 'value': safe(r[metric_col])} for _, r in grouped.iterrows()]
    }


ADDITIVE = re.compile(r'amount|sales|revenue|income|spend|cost|price|total|qty|quantity|units|count|value', re.I)
AVERAGED = re.compile(r'score|mark|grade|rate|avg|average|mean|percent|pct|age|rating|attendance|hours', re.I)


def _pick_metric(numeric_cols):
    """The measure to break down by category, and whether adding it up makes sense."""
    for c in numeric_cols:
        if ADDITIVE.search(str(c)) and not AVERAGED.search(str(c)):
            return c, 'sum'
    for c in reversed(numeric_cols):  # outcome columns (final_score, total) tend to come last
        if AVERAGED.search(str(c)):
            return c, 'mean'
    return numeric_cols[-1], 'mean'


def _build_category_metrics(df, categorical_cols, numeric_cols):
    charts = []
    for cat_col in categorical_cols[:4]:
        if numeric_cols:
            metric, mode = _pick_metric(numeric_cols)
            tmp = df[[cat_col, metric]].copy()
            tmp[metric] = pd.to_numeric(tmp[metric], errors='coerce')
            tmp = tmp.dropna(subset=[cat_col])
            agg = tmp.groupby(cat_col)[metric]
            grouped = (agg.sum() if mode == 'sum' else agg.mean().round(1)).sort_values(ascending=False).head(10)
            charts.append({
                'category_column': cat_col,
                'metric_column': metric,
                'mode': mode,
                'points': [{'name': str(idx), 'value': safe(val)} for idx, val in grouped.items()]
            })
        else:
            counts = df[cat_col].astype(str).value_counts().head(10)
            charts.append({
                'category_column': cat_col,
                'metric_column': 'record_count',
                'mode': 'count',
                'points': [{'name': str(idx), 'value': int(val)} for idx, val in counts.items()]
            })
    return charts


def _build_scatter(df, numeric_cols):
    if len(numeric_cols) < 2:
        return None
    x, y = numeric_cols[0], numeric_cols[1]
    tmp = df[[x, y]].copy()
    tmp[x] = pd.to_numeric(tmp[x], errors='coerce')
    tmp[y] = pd.to_numeric(tmp[y], errors='coerce')
    tmp = tmp.dropna().head(200)
    return {'x': x, 'y': y, 'points': [{'x': safe(r[x]), 'y': safe(r[y])} for _, r in tmp.iterrows()]}


def _strong_correlation(corr):
    if not corr.get('columns') or not corr.get('matrix'):
        return None
    cols = corr['columns']
    matrix = corr['matrix']
    best = None
    for i in range(len(cols)):
        for j in range(i + 1, len(cols)):
            val = matrix[i][j]
            if val is None:
                continue
            if best is None or abs(val) > abs(best['value']):
                best = {'a': cols[i], 'b': cols[j], 'value': val}
    return best


@router.post('/process')
def process_dataset(file: UploadFile = File(...), file_type: str = Form(...)):
    try:
        df = load_dataframe(file, file_type)
        original = df.shape
        statement = detect_and_analyze(df)
        df = clean_dataframe(df)
        col_types = get_column_types(df)
        numeric = [c for c, t in col_types.items() if t == 'numeric']
        categorical = [c for c, t in col_types.items() if t == 'categorical']
        ids = id_columns(df)

        missing = df.isnull().sum()
        miss_pct = (missing / max(len(df), 1) * 100).round(2)

        stats = {}
        for c in numeric:
            s = pd.to_numeric(df[c], errors='coerce').dropna()
            if s.empty:
                continue
            stats[c] = {k: safe(v) for k, v in {
                'mean': s.mean(), 'median': s.median(), 'std': s.std(), 'min': s.min(), 'max': s.max(),
                'q25': s.quantile(.25), 'q75': s.quantile(.75), 'skewness': s.skew(), 'kurtosis': s.kurtosis()
            }.items()}

        category_distributions = {}
        for c in categorical[:12]:
            vc = df[c].astype(str).value_counts().head(20)
            category_distributions[c] = {'labels': [str(x) for x in vc.index.tolist()], 'values': [int(x) for x in vc.values.tolist()]}

        corr = {}
        measures = [c for c in numeric if c not in ids]  # an ID number correlates with nothing meaningful
        if len(measures) > 1:
            cols = measures[:15]
            m = df[cols].apply(pd.to_numeric, errors='coerce').corr().round(3)
            corr = {'columns': cols, 'matrix': m.replace({np.nan: None}).values.tolist()}

        distributions = {}
        for c in numeric[:8]:
            vals = pd.to_numeric(df[c], errors='coerce').dropna()
            if vals.empty:
                continue
            counts, bins = np.histogram(vals, bins=14)
            distributions[c] = {'counts': counts.tolist(), 'bins': [safe(b) for b in bins]}

        preview = df.head(10).replace({np.nan: None}).to_dict(orient='records')
        duplicate_rows = int(df.duplicated().sum())
        total_cells = max(int(df.shape[0] * df.shape[1]), 1)
        missing_total = int(df.isnull().sum().sum())
        missing_rate = round(missing_total / total_cells * 100, 2)
        duplicate_rate = round(duplicate_rows / max(len(df), 1) * 100, 2)
        quality_score = max(0, min(100, round(100 - missing_rate * 1.7 - duplicate_rate * 1.1, 1)))
        if df.shape[0] == 0 or df.shape[1] == 0:
            quality_score = 0  # nothing to analyse is not 'Excellent'
        strongest = _strong_correlation(corr)
        duplicates_of = near_duplicate_pairs(corr)
        data_warnings = []
        if ids:
            data_warnings.append(f"{', '.join(ids)} {'is an ID' if len(ids) == 1 else 'are IDs'}: one unique value per row. "
                                 "The ML Lab leaves ID columns out of models.")
        duplicate_warnings = []
        for p in duplicates_of[:3]:
            duplicate_warnings.append(f"{p['a']} and {p['b']} move almost in lockstep (r = {p['value']}). They probably measure the same thing; "
                                 f"if one of them is your target, leave the other out or the model will look better than it is.")
        data_warnings += duplicate_warnings
        if strongest and abs(strongest['value']) >= NEAR_DUPLICATE:
            main_finding = (f"{strongest['a']} and {strongest['b']} are nearly the same measure (r = {strongest['value']}), "
                            "so that relationship is not a discovery. Look at the next-strongest pairs in the correlation chart.")
        elif strongest:
            main_finding = f"The strongest numeric relationship is between {strongest['a']} and {strongest['b']} with correlation {strongest['value']}."
        else:
            main_finding = None

        reporter = {
            'quality_score': quality_score,
            'dataset_health': 'Excellent' if quality_score >= 90 else 'Good' if quality_score >= 75 else 'Needs cleaning' if quality_score >= 55 else 'High risk',
            'headline': f"The dataset contains {df.shape[0]:,} records, {df.shape[1]} columns, and a data quality score of {quality_score}%.",
            'main_finding': (
                main_finding
                if main_finding else
                (f"The dashboard found {len(categorical)} categorical segment(s) and {len(numeric)} numeric metric(s) for analysis." if categorical or numeric else "The file loaded successfully, but it has limited analytical columns.")
            ),
            'risk': (
                duplicate_warnings[0]
                if duplicate_warnings else
                f"Missing values affect {missing_rate}% of all cells. Clean or impute them before training a model."
                if missing_total else
                (f"There are {duplicate_rows} duplicated records. Remove duplicates before final reporting." if duplicate_rows else
                 "The file has no data rows left after cleaning (empty, or every cell was blank)." if df.shape[0] == 0 else
                 "No data quality problem found. This score measures completeness and duplicates only, not what the values mean.")
            ),
            'recommendation': (
                "Use regression if your target column is numeric, classification if it is a category, or clustering if you only want grouping."
                if numeric else "Add numeric fields such as marks, sales, income, quantity, time, or score to unlock deeper ML analysis."
            ),
            'best_ml_option': 'Regression / Random Forest' if numeric else 'Classification / Decision Tree' if categorical else 'Clustering / K-Means',
            'next_action': 'Open ML Lab, choose a target column, and train a model after reviewing missing values and outliers.'
        }

        if statement:
            reporter.update(reporter_overrides(statement))

        return {
            'statement': statement,
            'shape': {'rows': df.shape[0], 'columns': df.shape[1]},
            'original_shape': {'rows': original[0], 'columns': original[1]},
            'columns': df.columns.tolist(),
            'column_types': col_types,
            'numeric_columns': numeric,
            'categorical_columns': categorical,
            'missing_values': {
                'total': missing_total,
                'rate': missing_rate,
                'by_column': {c: {'count': int(missing[c]), 'percentage': float(miss_pct[c])} for c in df.columns if missing[c] > 0}
            },
            'duplicates': {'count': duplicate_rows, 'rate': duplicate_rate},
            'statistics': stats,
            'category_distributions': category_distributions,
            'correlation': corr,
            'distributions': distributions,
            'time_series': _build_time_series(df, numeric),
            'category_metrics': _build_category_metrics(df, [c for c in categorical if c not in ids], measures),
            'scatter': _build_scatter(df, measures),
            'reporter': reporter,
            'id_columns': ids,
            'near_duplicates': duplicates_of,
            'data_warnings': data_warnings,
            'preview': preview,
            'dtypes': {c: str(dt) for c, dt in df.dtypes.items()}
        }
    except UnreadableFile as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
