"""Harbor 참조 풀이와 무수정 대조군의 쌍을 검증한다. 점수는 모델의 성능이 아니다."""
import json
from pathlib import Path
import sys
from matrix import CODE, ARMS


def collect(root, keys=CODE):
    expected = {f'{key.lower()}-{arm}' for arm in ARMS for key in keys}
    rows = {}
    checksums = {}
    for agent, expected_reward in [('oracle',1), ('nop',0)]:
        job = root/'jobs'/agent
        info = json.loads((job/'result.json').read_text())
        stats = info['stats']
        if (not info['finished_at'] or stats['n_completed_trials'] != len(expected)
                or stats['n_errored_trials'] or info['n_total_trials'] != len(expected)):
            raise ValueError(f'{agent} incomplete')
        results = {}
        for path in job.glob('*/result.json'):
            data = json.loads(path.read_text())
            name = data['task_name']
            if (name not in expected or name in results or data['agent_info']['name'] != agent
                    or data['exception_info'] or data['reward_valid'] is not True):
                raise ValueError(f'{agent} invalid trial {name}')
            if checksums.setdefault(name,data['task_checksum']) != data['task_checksum']:
                raise ValueError(f'{name} changed between trials')
            reward = data['verifier_result']['rewards']['reward']
            if reward != expected_reward:
                raise ValueError(f'{agent} {name} reward {reward}')
            if agent == 'nop':
                output = (path.parent/'verifier/test-stdout.txt').read_text()
                if not output.rstrip().endswith('AssertionError'):
                    raise ValueError(f'{name} verifier failure is not an assertion')
            if agent == 'oracle' and name.endswith('-superchaeyeons'):
                if 'context and deny/allow ok' not in (path.parent/'agent/oracle.txt').read_text():
                    raise ValueError(f'{name} no hook evidence')
            results[name] = reward
        if set(results) != expected:
            raise ValueError(f'{agent} missing trials')
        rows[agent] = results
    return dict(kind='grader_calibration', rewards=rows, task_checksums=checksums)


if __name__ == '__main__':
    print(json.dumps(collect(Path(sys.argv[1])), indent=2, sort_keys=True))
