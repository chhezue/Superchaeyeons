"""현행·자율 진행·조건부 병렬의 입력을 준비하고 관찰자가 정리한 실행 구간을 검사한다."""
import argparse
import json
import math
from pathlib import Path

from matrix import scenarios, stage

ARMS = ('current', 'B', 'C')
CASES = ('T01', 'T05', 'T06', 'T08', 'T17', 'T19')
BASE = ('메인이 순서와 진행 상황을 관리하고 이미 승인된 범위는 다시 묻지 않는다. '
        '사용자 지정 중단점과 기존 승인·검증 절차를 지킨다. '
        '단순 작업은 직접 처리한다. 같은 파일 편집과 선행 조건이 있는 작업은 순서대로 한다. '
        '복합 감사는 분석에 참여하지 않은 별도 에이전트에게 통합 결과를 교차 검증시킨다. ')
INSTRUCTIONS = {
    'current': '',
    'B': BASE + '분석은 메인이 순차 수행한다.',
    'C': BASE + '복합 감사에서 독립된 분석은 두 서브에이전트에 병렬 위임하고 메인이 통합한다.',
}


def trials(root, repeats):
    """동일 과제의 선두 조건을 회차마다 바꾼다. 지시와 정답은 작업 폴더 밖에 둔다."""
    if repeats < 1:
        raise ValueError('반복 수는 양수여야 합니다')
    prompts = scenarios()
    for rep in range(repeats):
        for index, key in enumerate(CASES):
            for offset in range(len(ARMS)):
                arm = ARMS[(rep + index + offset) % len(ARMS)]
                work = Path(str(rep + 1), key, arm)
                digest = stage(root / work, key)
                yield dict(case=key, arm=arm, work=str(work), input=digest,
                           prompt=prompts[key], instruction=INSTRUCTIONS[arm])


def evidence(arm, key, workers, merged, review, finished):
    """분석자·검토자의 (스레드 ID, 시작, 종료)를 같은 시계로 기록한다. 메인 ID는 main으로 정규화한다."""
    if arm not in ARMS or key not in CASES:
        raise ValueError('알 수 없는 실험 조건')
    def timestamp(t):
        return type(t) in (int, float) and math.isfinite(t) and t >= 0

    def interval(row):
        return (isinstance(row, (tuple, list)) and len(row) == 3
                and isinstance(row[0], str) and row[0] == row[0].strip() and row[0] not in ('', 'main')
                and timestamp(row[1]) and timestamp(row[2]) and row[1] < row[2])

    if (not timestamp(merged) or not timestamp(finished) or finished < merged
            or not isinstance(workers, list) or not all(map(interval, workers))):
        return ['분석 구간 또는 통합 시각 누락·오류']
    errors = []
    ids = {w[0] for w in workers}
    if any(w[2] > merged for w in workers):
        errors.append('분석 종료 전 통합')
    if arm == 'B' and workers:
        errors.append('순차 조건에서 분석 위임')
    if key == 'T01' and arm != 'current' and (workers or review is not None):
        errors.append('오타 수정에 불필요한 위임')
    if key == 'T19' and arm == 'C':
        if len(workers) != 2 or len(ids) != 2 or max(w[1] for w in workers) >= min(w[2] for w in workers):
            errors.append('별개 분석자 두 명의 작업 구간이 겹치지 않음')
    if review is not None or (key == 'T19' and arm != 'current'):
        if not interval(review) or review[0] in ids or review[1] < merged or review[2] > finished:
            errors.append('통합 이후 독립 검토 증거 부족')
    return errors


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path, help='새로 만들 실험 폴더')
    parser.add_argument('--repeats', type=int, choices=(1, 3), default=1)
    args = parser.parse_args()
    args.root.mkdir(parents=True, exist_ok=False)
    rows = list(trials(args.root, args.repeats))
    (args.root / 'plan.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2) + '\n')
    print(f'준비 {len(rows)}건 · 모델 실행 0건')
