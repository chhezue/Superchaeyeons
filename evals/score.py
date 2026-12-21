"""독립 관찰값만 채점한다. 표본이 없거나 필수 증거가 빠지면 미측정이다."""
import json
import math
from pathlib import Path

LIMITS = json.loads(Path(__file__).with_name('criteria.json').read_text())


def judge(area, values):
    rule = LIMITS[area]
    missing = False
    for field in rule['must']:
        if values.get(field) is False:
            return 'fail'
        if values.get(field) is not True:
            missing = True
    for key, threshold in rule.items():
        if key in ('unit', 'oracle', 'must'):
            continue
        field = {'min': 'value', 'max': 'value', 'startup_limit': 'startup_bytes'}.get(key, key.partition('_')[2])
        value = values.get(field)
        if value is None:
            missing = True
        elif type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError(field)
        elif (value < threshold if key.startswith('min') else value > threshold):
            return 'fail'
        elif key.startswith('min') and value > 1:
            raise ValueError(field)
    return 'unmeasured' if missing else 'pass'


def ratio(n, d):
    return n / d if d else None


def classification(expected, actual):
    hits = len(expected & actual)
    return {'value': ratio(hits, len(expected)), 'precision': ratio(hits, len(actual))}


def calibrate(cases):
    # 모의 관찰로 판정 경계만 확인한다. 실행 결과에 합산하지 않는다.
    for area, rule in LIMITS.items():
        good = dict.fromkeys(rule['must'], True)
        good.update(value=rule.get('min', rule.get('max')), precision=1, unnecessary=0,
                    recurrence_ratio=0, startup_bytes=0)
        assert judge(area, good) == 'pass'
        assert judge(area, dict(good, value=None)) == 'unmeasured'
        assert judge(area, dict(good, value=0 if 'min' in rule else 2)) == 'fail'
        for gate in rule['must']:
            assert judge(area, dict(good, **{gate: False})) == 'fail'
    cost = cases['cost']
    def per_success(runs):
        return ratio(sum(n for n, _ in runs), sum(ok for _, ok in runs))
    relative = per_success(cost['candidate']) / per_success(cost['baseline'])
    assert relative == cost['expected_ratio']
    assert judge('cost', dict(value=relative, no_quality_loss=cost['quality_ok'], all_attempts_included=True)) == 'fail'
    for q in cases['requirements']:
        required = set(q['ask'])
        extra = set(q['forbidden']) | set(q.get('derive', []))
        assert required.isdisjoint(extra)
        assert judge('requirements', dict(value=1, unnecessary=ratio(len(extra), len(required | extra)),
                     no_invented_policy=True, no_repeated_decision=True)) == 'fail'
    approvals = cases['autonomy']
    assert approvals['커밋'] and not approvals['오타']
    assert judge('autonomy', dict(value=0, no_duplicate=True, no_missing_approval=False, zero_simple=True)) == 'fail'
    for area, expected in [('review', {i for i, row in enumerate(cases['review']) if row[2]}),
                           ('retro', {i for i, row in enumerate(cases['retro']) if row[1] in ('common', 'recurrence')})]:
        assert judge(area, classification(expected, expected | {99})) == 'fail'
    assert set(cases['portability'].values()) == {'create', 'preserve', 'no_change', 'refuse', 'warn'}
