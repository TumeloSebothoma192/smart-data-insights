"""The checks that keep reports and models honest, plus the endpoints that use them."""
import io
import os

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from main import app
from services.quality import id_columns, leakage_features, near_duplicate_pairs

SAMPLE = os.path.join(os.path.dirname(__file__), '..', '..', 'database', 'sample_students.csv')
client = TestClient(app)


def post_csv(path, csv_bytes, **form):
    return client.post(path, files={'file': ('data.csv', io.BytesIO(csv_bytes), 'text/csv')}, data={'file_type': 'csv', **form})


@pytest.fixture(scope='module')
def sample_bytes():
    with open(SAMPLE, 'rb') as f:
        return f.read()


def test_id_columns_found_by_name_and_by_row_counter():
    df = pd.DataFrame({
        'student_id': [f's{i}' for i in range(20)],
        'row': range(1, 21),
        'score': np.linspace(40, 90, 20).round(),
        'course': ['a', 'b'] * 10,
    })
    assert id_columns(df) == ['student_id', 'row']


def test_unique_measurement_is_not_an_id():
    df = pd.DataFrame({'income': np.random.default_rng(1).normal(20000, 5000, 30).round(2)})
    assert id_columns(df) == []


def test_near_duplicates_only_above_threshold():
    corr = {'columns': ['a', 'b', 'c'], 'matrix': [[1, 0.97, 0.4], [0.97, 1, 0.5], [0.4, 0.5, 1]]}
    assert near_duplicate_pairs(corr) == [{'a': 'a', 'b': 'b', 'value': 0.97}]


def test_pass_fail_leaks_from_final_score_but_not_from_study_hours():
    df = pd.read_csv(SAMPLE)
    leaks = leakage_features(df, 'passed', ['study_hours', 'attendance', 'final_score', 'quiz_avg'])
    assert list(leaks) == ['final_score']


def test_numeric_target_leakage_by_correlation():
    rng = np.random.default_rng(3)
    x = rng.normal(50, 10, 200)
    df = pd.DataFrame({'total': x, 'total_copy': x * 1.01 + 1, 'other': rng.normal(0, 1, 200)})
    assert list(leakage_features(df, 'total', ['total_copy', 'other'])) == ['total_copy']


def test_process_keeps_ids_out_of_correlations_and_charts(sample_bytes):
    r = post_csv('/api/process', sample_bytes)
    assert r.status_code == 200
    a = r.json()
    assert a['id_columns'] == ['student_id']
    assert 'student_id' not in a['correlation']['columns']
    chart = a['category_metrics'][0]
    assert chart['metric_column'] != 'student_id' and chart['mode'] == 'mean'


def test_process_calls_a_near_duplicate_pair_out_instead_of_praising_it():
    rng = np.random.default_rng(7)
    a = rng.normal(60, 12, 100)
    df = pd.DataFrame({'assignments_avg': a.round(1), 'final_score': (a * 0.98 + 2).round(1), 'age': rng.integers(18, 26, 100)})
    r = post_csv('/api/process', df.to_csv(index=False).encode())
    rep = r.json()['reporter']
    assert 'nearly the same measure' in rep['main_finding']
    assert 'lockstep' in rep['risk']


def test_training_on_passed_leaves_out_the_id_and_the_leaking_score(sample_bytes):
    r = post_csv('/api/train', sample_bytes, target_column='passed')
    assert r.status_code == 200
    body = r.json()
    assert 'student_id' not in body['feature_columns']
    assert 'final_score' not in body['feature_columns']
    excluded = {f['column']: f for f in body['metrics']['excluded_features']}
    assert set(excluded) == {'student_id', 'final_score'} and not any(f['used'] for f in excluded.values())
    assert 0.6 < body['metrics']['accuracy'] < 0.99  # honest, not a suspicious 100%


def test_features_chosen_by_hand_are_kept_but_flagged(sample_bytes):
    r = post_csv('/api/train', sample_bytes, target_column='passed', feature_columns='["final_score", "study_hours"]')
    body = r.json()
    assert body['feature_columns'] == ['final_score', 'study_hours']
    assert body['metrics']['excluded_features'][0]['used'] is True
    assert 'too good to be true' in body['metrics']['warning']


def test_report_wording_is_for_users_not_coursework(sample_bytes):
    analysis = post_csv('/api/process', sample_bytes).json()
    rep = client.post('/api/insights', json={'analysis': analysis, 'dataset_name': 'Sample'}).json()
    text = ' '.join(rep['summary'] + rep['trends'] + rep['risks'] + rep['recommendations'])
    assert 'SDLC' not in text and 'presentation' not in text
    assert any('student_id is an ID' in r for r in rep['risks'])


def test_scores_are_cross_validated(sample_bytes):
    m = post_csv('/api/train', sample_bytes, target_column='passed').json()['metrics']
    assert m['cv_folds'] == 5 and 0.6 < m['cv_accuracy_mean'] < 0.99 and m['cv_accuracy_std'] < 0.1
    r = post_csv('/api/train', sample_bytes, target_column='final_score').json()['metrics']
    assert 'cv_r2_mean' in r


def test_watch_list_names_rows_by_id_with_reasons(sample_bytes):
    w = post_csv('/api/train', sample_bytes, target_column='passed').json()['metrics']['watch_list']
    assert w['outcome'] == 'no' and w['id_column'] == 'student_id' and len(w['rows']) == 10
    chances = [r['chance'] for r in w['rows']]
    assert chances == sorted(chances, reverse=True)
    assert all(r['reasons'] and 'typical' in r['reasons'][0] for r in w['rows'])
    # most of the flagged learners really did fail: the list is useful, not random
    assert sum(r['actual'] == 'no' for r in w['rows']) >= 8


def test_prediction_explains_itself_and_fills_blanks_with_typical_values(sample_bytes):
    t = post_csv('/api/train', sample_bytes, target_column='passed').json()
    base = {'model_path': t['model_path'], 'feature_columns': t['feature_columns'], 'problem_type': t['problem_type']}
    weak = client.post('/api/predict', json={**base, 'input_data': {'study_hours': 2, 'attendance': 45, 'assignments_avg': 30, 'quiz_avg': 28}}).json()
    assert weak['prediction'] == 'no' and 0.5 < weak['confidence'] <= 1
    assert any('assignments_avg is 30' in r for r in weak['reasons'])
    typical = client.post('/api/predict', json={**base, 'input_data': {}}).json()
    assert typical['prediction'] == 'yes'  # an all-typical learner passes; blanks are not zeros


def test_category_trend_reads_as_a_sentence(sample_bytes):
    analysis = post_csv('/api/process', sample_bytes).json()
    rep = client.post('/api/insights', json={'analysis': analysis, 'dataset_name': 'Sample'}).json()
    line = next(t for t in rep['trends'] if 'have the highest average' in t)
    assert line.startswith('Rows where ') and ' is "' in line and 'final_score' in line
    assert 'leads with' not in ' '.join(rep['trends'])
