"""Builds the demo dataset: 400 synthetic learners (no real people).

The scores depend on study hours, attendance and some luck, so the analysis has real
patterns to find and the model has something honest to learn. `passed` is decided
from `final_score` (pass mark 50): the ML Lab should spot that and leave final_score
out when `passed` is the target.

    python database/make_sample.py
"""
import csv
import os

import numpy as np

rng = np.random.default_rng(2026)
N = 400
COURSES = ['Data Science', 'Java Programming', 'Web Development', 'Information Systems']

rows = []
for i in range(N):
    course = COURSES[rng.integers(len(COURSES))]
    age = int(rng.integers(18, 27))
    works_part_time = rng.random() < 0.35
    study_hours = float(np.clip(rng.normal(9 - 2.5 * works_part_time, 3.5), 0, 25))
    attendance = float(np.clip(rng.normal(78 - 6 * works_part_time + 0.8 * study_hours, 11), 20, 100))
    ability = rng.normal(0, 9)
    assignments = np.clip(22 + 2.1 * study_hours + 0.33 * attendance + ability + rng.normal(0, 8), 0, 100)
    quiz = np.clip(18 + 1.9 * study_hours + 0.30 * attendance + ability + rng.normal(0, 10), 0, 100)
    exam = np.clip(15 + 2.0 * study_hours + 0.28 * attendance + ability + {'Data Science': 2, 'Java Programming': -4}.get(course, 0) + rng.normal(0, 12), 0, 100)
    final = 0.3 * assignments + 0.2 * quiz + 0.5 * exam
    rows.append({
        'student_id': 1000 + i,
        'age': age,
        'works_part_time': 'yes' if works_part_time else 'no',
        'study_hours': round(study_hours, 1),
        'attendance': round(attendance, 1),
        'assignments_avg': round(float(assignments), 1),
        'quiz_avg': round(float(quiz), 1),
        'final_score': round(float(final), 1),
        'course': course,
        'passed': 'yes' if final >= 50 else 'no',
    })

here = os.path.dirname(os.path.abspath(__file__))
for out in (os.path.join(here, 'sample_students.csv'), os.path.join(here, '..', 'server', 'demo', 'sample_students.csv')):
    with open(out, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
print(f'{N} rows, pass rate {sum(r["passed"] == "yes" for r in rows) / N:.0%}')
