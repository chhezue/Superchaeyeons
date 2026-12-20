#!/usr/bin/env python3
"""Codex 이벤트를 공통 정책에 연결하고 현재 프로젝트의 사용자 메시지를 기록한다."""
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys


def component(name):
    # -I 실행에서도 프로젝트의 동명 모듈을 가져오지 않는다.
    return runpy.run_path(str(Path(__file__).resolve().parent / 'lib' / (name + '.py')))


def main():
    mode = sys.argv[1]
    data = json.load(sys.stdin)
    cwd = Path(data['cwd'])
    if not cwd.is_absolute() or not cwd.is_dir():
        raise ValueError('유효한 cwd가 필요합니다')
    result = subprocess.run(['git', '-C', str(cwd), 'rev-parse', '--show-toplevel'],
                            capture_output=True, text=True, timeout=5)
    root = Path(result.stdout.strip()).resolve() if not result.returncode else cwd.resolve()
    plugin = Path(os.environ.get('PLUGIN_ROOT')
                  or Path(__file__).resolve().parent.parent).resolve()
    def own_directory(path, scan=False):
        current = root
        for part in path.relative_to(root).parts:
            current /= part
            if current.is_symlink():
                raise ValueError('도구별 상태 경로가 심볼릭 링크입니다')
        if scan and path.is_dir():
            for folder, dirs, files in os.walk(path, followlinks=False):
                if any((Path(folder) / item).is_symlink() for item in dirs + files):
                    raise ValueError('도구별 상태에 심볼릭 링크가 있습니다')
        return path

    store = own_directory(root / '.codex/harness-state')
    if not store.resolve().is_relative_to(root):
        raise ValueError('상태 경로가 프로젝트 밖입니다')
    store.mkdir(parents=True, exist_ok=True)
    # 세션·agent 문자열을 파일 경로로 사용하지 않는다.
    sid = hashlib.sha256(str(data['session_id']).encode()).hexdigest()
    env = dict(os.environ, HARNESS_PROJECT_DIR=str(root), PLUGIN_ROOT=str(plugin),
               TMPDIR=str(store) + os.sep)
    normalized = dict(data, session_id=sid)
    if data.get('agent_id'):
        normalized['agent_id'] = hashlib.sha256(str(data['agent_id']).encode()).hexdigest()
    if normalized.get('agent_type') in ('researcher', 'test-writer', 'doc-reviewer'):
        normalized['agent_type'] = 'superchaeyeons:' + normalized['agent_type']

    def common(script, event, *args):
        response = subprocess.run(['/bin/bash', str(plugin / 'hooks' / script), *args],
                                  input=json.dumps(event), capture_output=True, text=True,
                                  cwd=root, env=env, timeout=600)
        if response.returncode:
            raise ValueError(script + ' 실행 실패')
        return json.loads(response.stdout) if response.stdout.strip() else {}

    def append_record(kind, text):
        corrections = own_directory(root / '.codex/corrections', scan=True)
        sessions = own_directory(corrections / 'sessions')
        sessions.mkdir(parents=True, exist_ok=True, mode=0o700)
        record = own_directory(sessions / (sid + '.jsonl'))
        descriptor = os.open(record, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'a') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            os.fchmod(stream.fileno(), 0o600)
            stream.write(json.dumps({'type': kind, 'text': text,
                'timestamp': datetime.datetime.now(datetime.timezone.utc).isoformat()},
                ensure_ascii=False) + '\n')

    if mode in ('prompt', 'rules', 'config', 'runtime', 'notice'):
        return component('session-context')['handle'](
            mode, data, normalized, plugin, root, env, sid, common, own_directory, append_record)
    if mode not in ('pre', 'post', 'stop'):
        raise ValueError('지원하지 않는 이벤트 연결')
    return component('execution-tracker')['track'](
        mode, data, normalized, plugin, root, cwd, env, store, sid, common, own_directory, append_record, component)


if __name__ == '__main__':
    try:
        output = main()
    except Exception as error:
        output = {'systemMessage': 'Codex 세션 연결 경고 — ' + str(error).replace('\n', ' ')}
    print(json.dumps(output, ensure_ascii=False))
