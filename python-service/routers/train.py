import json
import os
import uuid

import joblib
import numpy as np
import pandas as pd
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from sklearn.cluster import KMeans
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.metrics import accuracy_score, mean_absolute_error, mean_squared_error, r2_score, silhouette_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import LabelEncoder, StandardScaler
from sklearn.tree import DecisionTreeClassifier, DecisionTreeRegressor

from services.data_loader import UnreadableFile, clean_dataframe, is_text, load_dataframe
from services.quality import id_columns, leakage_features
from services.explain import concern_class, encode, reasons, reference_values
from sklearn.base import clone
from sklearn.model_selection import KFold, StratifiedKFold, cross_val_predict, cross_val_score

CV_MAX_ROWS = 5_000
WATCH_LIST_SIZE = 10


def cross_validate(model, Xs, y, problem):
    """Average score over 5 different train/test splits: one split on a small file can be luck."""
    n = len(y)
    if n < 30:
        return {}
    idx = np.random.default_rng(42).choice(n, CV_MAX_ROWS, replace=False) if n > CV_MAX_ROWS else np.arange(n)
    Xc, yc = Xs[idx], np.asarray(y)[idx]
    if problem == 'classification':
        smallest = int(pd.Series(yc).value_counts().min())
        if smallest < 2:
            return {}
        cv = StratifiedKFold(n_splits=min(5, smallest), shuffle=True, random_state=42)
        scores = cross_val_score(clone(model), Xc, yc, cv=cv, scoring='accuracy')
        return {'cv_accuracy_mean': round(float(scores.mean()), 4), 'cv_accuracy_std': round(float(scores.std()), 4), 'cv_folds': len(scores)}
    cv = KFold(n_splits=5, shuffle=True, random_state=42)
    scores = cross_val_score(clone(model), Xc, yc, cv=cv, scoring='r2')
    return {'cv_r2_mean': round(float(scores.mean()), 4), 'cv_r2_std': round(float(scores.std()), 4), 'cv_folds': len(scores)}


def watch_list(bundle, df, Xs, y, te, feats, ids):
    """Rows most likely to end in the rarer outcome, scored by models that never saw them."""
    model = bundle['model']
    if not hasattr(model, 'predict_proba') or len(df) < 20 or len(df) > CV_MAX_ROWS:
        return None
    labels = pd.Series(te.inverse_transform(y) if te is not None else y).astype(str)
    concern = concern_class(labels)
    classes = [str(c) for c in (te.classes_ if te is not None else model.classes_)]
    k = classes.index(concern)
    smallest = int(labels.value_counts().min())
    if smallest < 2:
        return None
    cv = StratifiedKFold(n_splits=min(5, smallest), shuffle=True, random_state=42)
    proba = cross_val_predict(clone(model), Xs, y, cv=cv, method='predict_proba')[:, k]
    order = np.argsort(-proba)[:WATCH_LIST_SIZE]
    id_col = ids[0] if ids else None
    rows = []
    for i in order:
        raw = {c: (None if pd.isna(df.iloc[i][c]) else df.iloc[i][c]) for c in feats}
        raw = {c: (v.item() if hasattr(v, 'item') else v) for c, v in raw.items()}
        X_row = encode(bundle, [raw])
        why = reasons(bundle, raw, X_row, class_index=k, label=concern, top=2)
        rows.append({
            'row': (str(df.iloc[i][id_col]) if id_col else f'Row {int(i) + 1}'),
            'chance': round(float(proba[i]), 3),
            'actual': labels.iloc[i],
            'reasons': [r['text'] for r in why],
        })
    return {'outcome': concern, 'id_column': id_col, 'rows': rows,
            'note': 'Each chance comes from a model that did not see that row while training.'}

router = APIRouter()
MODELS_DIR = 'saved_models'
os.makedirs(MODELS_DIR, exist_ok=True)

REGRESSION_ALGOS = {'linear_regression'}
CLASSIFICATION_ALGOS = {'logistic_regression'}


def detect(df, target, algorithm='auto'):
    """Pick the problem type. An explicit algorithm choice wins; otherwise text targets and
    small sets of whole-number labels are classification, other numbers are regression."""
    if not target or target not in df.columns:
        return 'clustering'
    if algorithm in REGRESSION_ALGOS:
        return 'regression'
    if algorithm in CLASSIFICATION_ALGOS:
        return 'classification'
    y = df[target].dropna()
    if is_text(y) or pd.api.types.is_bool_dtype(y):
        return 'classification'
    whole_numbers = bool(np.all(np.mod(y.astype(float), 1) == 0)) if len(y) else False
    unique = y.nunique()
    if whole_numbers and unique <= 10 and unique < max(len(y) * 0.5, 3):
        return 'classification'
    return 'regression'


def prep(df, feats, target=None):
    X = df[feats].copy()
    enc = {}
    for c in X.columns:
        if pd.api.types.is_datetime64_any_dtype(X[c]):
            # Dates become numbers (seconds since 1970) so the scaler and models can use them.
            X[c] = X[c].astype('int64', errors='ignore') // 10**9
            X[c] = X[c].where(df[c].notna(), np.nan)
        elif is_text(X[c]) or pd.api.types.is_bool_dtype(X[c]):
            le = LabelEncoder()
            X[c] = le.fit_transform(X[c].astype(str))
            enc[c] = le
    X = X.apply(pd.to_numeric, errors='coerce')
    X = X.fillna(X.median(numeric_only=True)).fillna(0)
    y = None
    te = None
    if target and target in df.columns:
        y = df[target].copy()
        if is_text(y) or pd.api.types.is_bool_dtype(y):
            te = LabelEncoder()
            y = te.fit_transform(y.astype(str))
        else:
            y = pd.to_numeric(y, errors='coerce')
            y = y.fillna(y.median())
    return X, y, enc, te


MAX_TRAIN_ROWS = 20_000


@router.post('/train')
def train_model(
    file: UploadFile = File(...),
    file_type: str = Form(...),
    target_column: str = Form(default=''),
    algorithm: str = Form(default='auto'),
    feature_columns: str = Form(default=''),
):
    try:
        df = clean_dataframe(load_dataframe(file, file_type))
        # The free hosting tier has a fraction of one CPU: train on a random sample of large files.
        total_rows = len(df)
        sampled = total_rows > MAX_TRAIN_ROWS
        if sampled:
            df = df.sample(MAX_TRAIN_ROWS, random_state=42).reset_index(drop=True)
        target = target_column.strip() or None
        problem = detect(df, target, algorithm)
        if target:
            # Rows without a target value can't be learned from; don't invent a 'nan' class for them.
            df = df[df[target].notna()].reset_index(drop=True)
            if len(df) < 5:
                raise HTTPException(status_code=400, detail=f'Not enough rows with a value in "{target}" to train on.')
            y_raw = df[target]
            target_is_text = is_text(y_raw) or pd.api.types.is_bool_dtype(y_raw)
            if problem == 'regression' and target_is_text:
                raise HTTPException(status_code=400, detail=f'"{target}" is a category, not a number: use a classification algorithm.')
            if problem == 'classification' and y_raw.nunique() < 2:
                raise HTTPException(status_code=400, detail=f'"{target}" has only one value, so there is nothing to classify.')
            if problem == 'classification' and not target_is_text and y_raw.nunique() > 20:
                raise HTTPException(status_code=400, detail=f'"{target}" has too many distinct numeric values for classification: use a regression algorithm.')
        chosen = bool(feature_columns)
        feats = json.loads(feature_columns) if chosen else [c for c in df.columns if c != target]
        feats = [c for c in feats if c in df.columns and c != target]
        # ID columns and features that give the target away make a model look perfect and fail on new data.
        # Left out automatically unless the user picked the features themselves; then they are only flagged.
        excluded = {c: 'an ID: it names the row and says nothing about it' for c in id_columns(df) if c in feats}
        excluded.update(leakage_features(df, target, [c for c in feats if c not in excluded]))
        if not chosen:
            feats = [c for c in feats if c not in excluded]
        feats = feats[:20]
        if not feats:
            raise HTTPException(status_code=400, detail='No usable feature columns.')
        X, y, enc, te = prep(df, feats, target)
        scaler = StandardScaler()
        Xs = scaler.fit_transform(X)
        metrics = {}
        reference = reference_values(df, X, feats)
        watch = None

        if problem == 'clustering':
            k = max(2, min(5, len(df) // 5 or 2))
            model = KMeans(n_clusters=k, random_state=42, n_init=10)
            labels = model.fit_predict(Xs)
            sil = float(silhouette_score(Xs, labels)) if len(set(labels)) > 1 and len(df) > k else 0
            metrics = {'silhouette_score': round(sil, 4), 'n_clusters': k, 'inertia': round(float(model.inertia_), 2)}
            algo = 'kmeans'
        elif problem == 'classification':
            Xtr, Xte, ytr, yte = train_test_split(Xs, y, test_size=.2, random_state=42)
            if algorithm == 'logistic_regression':
                model, algo = LogisticRegression(max_iter=1000), 'logistic_regression'
            elif algorithm == 'decision_tree':
                model, algo = DecisionTreeClassifier(random_state=42), 'decision_tree'
            else:
                model, algo = RandomForestClassifier(n_estimators=100, random_state=42), 'random_forest'
            model.fit(Xtr, ytr)
            yp = model.predict(Xte)
            metrics = {'accuracy': round(float(accuracy_score(yte, yp)), 4), 'test_samples': len(yte), 'train_samples': len(ytr)}
            metrics.update(cross_validate(model, Xs, y, 'classification'))
            if hasattr(model, 'feature_importances_'):
                metrics['feature_importances'] = {feats[i]: round(float(v), 4) for i, v in enumerate(model.feature_importances_)}
        else:
            Xtr, Xte, ytr, yte = train_test_split(Xs, y, test_size=.2, random_state=42)
            if algorithm == 'linear_regression':
                model, algo = LinearRegression(), 'linear_regression'
            elif algorithm == 'decision_tree':
                model, algo = DecisionTreeRegressor(random_state=42), 'decision_tree'
            else:
                model, algo = RandomForestRegressor(n_estimators=100, random_state=42), 'random_forest'
            model.fit(Xtr, ytr)
            yp = model.predict(Xte)
            metrics = {
                'rmse': round(float(np.sqrt(mean_squared_error(yte, yp))), 4),
                'mae': round(float(mean_absolute_error(yte, yp)), 4),
                'r2_score': round(float(r2_score(yte, yp)), 4) if len(yte) > 1 else None,
                'test_samples': len(yte),
                'train_samples': len(ytr),
            }
            metrics.update(cross_validate(model, Xs, y, 'regression'))
            if hasattr(model, 'feature_importances_'):
                metrics['feature_importances'] = {feats[i]: round(float(v), 4) for i, v in enumerate(model.feature_importances_)}

        if sampled:
            metrics['sampled_from_rows'] = total_rows
        r2 = metrics.get('r2_score')
        if r2 is not None and r2 < 0.1:
            metrics['warning'] = 'The model explains almost none of the variation in the target: its predictions are close to guessing the average.'
        if len(df) < 50:
            metrics['warning'] = f'Only {len(df)} rows: too few for reliable results.'
        if excluded:
            metrics['excluded_features'] = [{'column': c, 'reason': r, 'used': c in feats} for c, r in excluded.items()]
            if chosen and any(c in feats for c in excluded):
                metrics['warning'] = 'Some chosen features give the answer away (see below), so this score is likely too good to be true.'
        bundle = {'model': model, 'scaler': scaler, 'encoders': enc, 'target_encoder': te, 'feature_columns': feats,
                  'problem_type': problem, 'reference': reference}
        if problem == 'classification':
            watch = watch_list(bundle, df, Xs, y, te, feats, [c for c in id_columns(df) if c != target])
        model_id = f'{uuid.uuid4()}.joblib'
        joblib.dump(bundle, os.path.join(MODELS_DIR, model_id))
        # Only the file name is returned; /predict resolves it inside MODELS_DIR.
        if watch:
            metrics['watch_list'] = watch
        return {'success': True, 'algorithm': algo, 'problem_type': problem, 'feature_columns': feats,
                'target_column': target, 'metrics': metrics, 'model_path': model_id}
    except HTTPException:
        raise
    except UnreadableFile as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
