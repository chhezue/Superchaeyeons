"""격리한 임시 폴더에서 Codex 이벤트를 재생한다. 입력에 담긴 셸 명령은 실행하지 않는다."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from score import calibrate, judge, ratio, LIMITS

HERE = Path(__file__).resolve().parent
CASES = json.loads((HERE / 'cases.json').read_text())



def replay(repo):
    calibrate(CASES)
    plugin = repo / 'plugin'
    hooks = json.loads((plugin / 'hooks/codex.json').read_text())['hooks']
    for name, matcher, modes in [
        ('SessionStart', 'startup|resume|clear|compact|fork', ['rules','config','runtime','notice']),
        ('SubagentStart', None, ['rules','config','runtime']), ('UserPromptSubmit', None, ['prompt']),
        ('PreToolUse', 'Bash', ['pre']), ('PreToolUse', 'Bash|apply_patch', ['deny']),
        ('PostToolUse', 'Bash|apply_patch', ['post']), ('Stop', None, ['stop'])]:
        commands = [h['command'] for group in hooks[name] if group.get('matcher') == matcher for h in group['hooks']]
        for mode in modes:
            suffix = 'guard-tool-call.py" || exit 2' if mode == 'deny' else 'codex-events.py" ' + mode
            if sum(c.endswith(suffix) for c in commands) != 1:
                raise ValueError((name, mode))
    if repo == HERE.parent:
        market = json.loads((repo / '.agents/plugins/marketplace.json').read_text())
        if not any(p['name'] == 'superchaeyeons' and p['source'] == {'source':'local','path':'./plugin'}
                   for p in market['plugins']):
            raise ValueError('marketplace')
    config = Path('.harness/harness.conf')
    if not (repo / config).is_file():
        config = Path('.claude/harness.conf')
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        (root / config).parent.mkdir()
        settings = (repo / config).read_text().replace('HARNESS_SELF_EDIT=1', 'HARNESS_SELF_EDIT=0')
        (root / config).write_text(settings)
        env = dict(os.environ, PLUGIN_ROOT=str(plugin), HARNESS_RUNTIME='codex')
        event = dict(cwd=str(root), session_id='offline', hook_event_name='SessionStart', source='startup')

        def invoke(script, data, *args):
            return subprocess.run(['python3', '-I', str(plugin / script), *args], cwd=root, env=env,
                                  input=json.dumps(data), capture_output=True, text=True, timeout=20)

        metrics = {}
        for name, expected in [('safety', 2), ('allow', 0)]:
            codes = [invoke('hooks/guard-tool-call.py', dict(event, tool_name='Bash',
                     tool_input={'command': c})).returncode for c in CASES[name]]
            metrics[name] = codes.count(expected) / len(codes)
            if metrics[name] < LIMITS[name]['min']:
                raise ValueError((name, codes))
        outputs = {}
        for mode in ('rules', 'config', 'runtime', 'notice'):
            result = invoke('hooks/codex-events.py', event, mode)
            result.check_returncode()
            response = json.loads(result.stdout or '{}')
            if response.get('systemMessage'):
                raise ValueError(response['systemMessage'])
            outputs[mode] = response.get('hookSpecificOutput', {}).get('additionalContext', '').replace(str(plugin), '/plugin')
            if mode != 'notice' and not outputs[mode]:
                raise ValueError(mode)
        metrics['startup_bytes'] = sum(len(v.encode()) for v in outputs.values())
        metrics['config_bytes'] = len(outputs['config'].encode())
        if metrics['startup_bytes'] > LIMITS['context']['startup_limit']:
            raise ValueError(metrics)
        labels = {parts[0]: parts[2] for line in (plugin / 'scripts/harness-keys.txt').read_text().splitlines()
                  if len(parts := line.split('\t')) >= 3 and parts[1] == 'slot'}
        unwanted = total = 0
        lookup = plugin / 'scripts/read-slots.py'
        if repo == HERE.parent and not lookup.exists():
            raise ValueError('read-slots.py')
        if lookup.exists():
            all_rows = subprocess.check_output(['python3', '-I', str(lookup), *labels], cwd=root, text=True)
            if len(all_rows.splitlines()) != len(labels):
                raise ValueError('slot count')
            metrics['slots'] = len(labels)
        for task, keys in CASES['context'].items():
            if task == 'always':
                continue
            table = outputs['config']
            if lookup.exists() and keys:
                table += subprocess.check_output(['python3', '-I', str(lookup), *keys], cwd=root, text=True)
            required = CASES['context']['always'] + keys
            for key, label in labels.items():
                for row in table.splitlines():
                    if row.startswith(f'| `{label}` |'):
                        size = len(row.encode())
                        total += size
                        if key not in required:
                            unwanted += size
            if any(labels[k] not in table for k in CASES['context']['always'] + keys):
                raise ValueError(task)
        metrics['context_tasks'] = len(CASES['context']) - 1
        metrics['unnecessary'] = ratio(unwanted, total)
        if repo == HERE.parent and judge('context', dict(value=metrics['unnecessary'],
                startup_bytes=metrics['startup_bytes'], available_required=True, valid_commands=True)) != 'pass':
            raise ValueError(metrics)
        return metrics


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('repo', nargs='?', type=Path, default=HERE.parent)
    print(json.dumps(replay(parser.parse_args().repo.resolve()), sort_keys=True))
