"""Harbor와 분리한 Codex 실행 계층. CLI는 모델 요청 없이 설정과 등록 상태만 검사한다."""
import argparse
import json
import os
from pathlib import Path
from queue import Queue, Empty
import subprocess
import threading
from matrix import ARMS

POLICY = dict(approval_policy='on-request', approvals_reviewer='user', sandbox_mode='workspace-write')
REQUESTS = {'item/commandExecution/requestApproval','item/fileChange/requestApproval'}


def command(model=None):
    args = ['codex']
    for key,value in {**POLICY,**({'model':model} if model else {})}.items():
        args.extend(['-c',key+'='+json.dumps(value)])
    return args+['app-server','--listen','stdio://']


def approval(method, params, reviewer):
    return method in REQUESTS and callable(reviewer) and reviewer(method, params) is True


class Client:
    def __init__(self, home, cwd, model=None):
        self.events = []
        self.seq = 0
        self.inbox = Queue()
        self.proc = subprocess.Popen(command(model), cwd=cwd, text=True,
            env=dict(PATH=os.environ['PATH'], HOME=str(home), CODEX_HOME=str(home)),
            stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        def read():
            for line in self.proc.stdout:
                self.inbox.put(line)
            self.inbox.put(None)
        threading.Thread(target=read,daemon=True).start()

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()

    def send(self, message):
        print(json.dumps(message),file=self.proc.stdin,flush=True)

    def receive(self, reviewer=None):
        try:
            line = self.inbox.get(timeout=120)
        except Empty:
            raise TimeoutError('Codex event timeout')
        if not line:
            raise EOFError('app-server stopped')
        msg = json.loads(line)
        if 'method' in msg and 'id' in msg:
            method = msg['method']
            if method not in REQUESTS:
                raise RuntimeError('unsupported approval or request: '+method)
            decision = 'accept' if approval(method,msg['params'],reviewer) else 'decline'
            self.events.append(dict(method=method,decision=decision))
            self.send(dict(id=msg['id'],result=dict(decision=decision)))
        elif 'method' in msg:
            self.events.append(msg)
        return msg

    def call(self, method, params, reviewer=None):
        self.seq += 1
        self.send(dict(id=self.seq,method=method,params=params))
        while True:
            response = self.receive(reviewer)
            if 'method' not in response and response.get('id')==self.seq:
                if 'error' in response:
                    raise RuntimeError(response['error'])
                return response['result']


def inspect(client, root, arm):
    client.call('initialize',dict(clientInfo=dict(name='sc_eval',version='1'),capabilities={'experimentalApi':True}))
    client.send(dict(method='initialized',params={}))
    config=client.call('config/read',{'cwd':str(root)})['config']
    if any(config.get(k)!=v for k,v in POLICY.items()):
        raise ValueError('approval or sandbox policy changed')
    def items(kind):
        entry, = client.call(kind+'/list',dict(cwds=[str(root)]))['data']
        if entry.get('errors') or Path(entry['cwd']).resolve() != root.resolve():
            raise ValueError(kind)
        return [item for item in entry[kind] if item.get('enabled')]
    skills = [s for s in items('skills') if s.get('pluginId')]
    hooks = items('hooks')
    if any((item.get('pluginId') or '').split('@')[0]!=arm for item in skills+hooks):
        raise ValueError('unexpected plugin')
    if len(skills)!=dict(base=0,superchaeyeons=8,superpowers=15)[arm]:
        raise ValueError('skill mismatch')
    if len(hooks)!=(12 if arm=='superchaeyeons' else 0):
        raise ValueError('hook mismatch')
    blocked = [h['key'] for h in hooks if h['trustStatus'] not in ('trusted','managed')]
    return dict(policy=POLICY,skills=len(skills),hooks=len(hooks),untrusted=len(blocked),
                policy_ready=not blocked)


def run_trial(client, root, arm, model, prompt, reviewer):
    """외부 실행기가 지정한 독립 컨테이너에서만 사용한다. CLI 검사에서는 호출하지 않는다."""
    state=inspect(client, root, arm)
    if not state['policy_ready'] or not callable(reviewer):
        raise PermissionError('hook trust or human reviewer missing')
    thread=client.call('thread/start',dict(cwd=str(root),model=model,ephemeral=True,
        approvalPolicy='on-request',approvalsReviewer='user',sandbox='workspace-write'),reviewer)
    if (thread['approvalPolicy']!='on-request' or thread['approvalsReviewer']!='user'
            or thread['sandbox']['type']!='workspaceWrite' or thread['sandbox'].get('networkAccess') is not False
            or thread['model']!=model or Path(thread['cwd']).resolve()!=root.resolve()):
        raise PermissionError('thread policy changed')
    tid=thread['thread']['id']
    turn=client.call('turn/start',dict(threadId=tid,input=[dict(type='text',text=prompt)]),reviewer)['turn']
    while True:
        event=client.receive(reviewer)
        if event.get('method')=='turn/completed' and event['params']['threadId']==tid:
            finished=event['params']['turn']
            if finished['id']!=turn['id'] or finished['status']!='completed':
                raise RuntimeError('turn failed')
            return client.events


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('matrix',type=Path)
    base=parser.parse_args().matrix.resolve()
    report={}
    for arm in ARMS:
        root=base/'probes'/arm
        client=Client(base/'homes'/arm,root)
        try:
            report[arm]=inspect(client,root,arm)
        finally:
            client.close()
    print(json.dumps(report,indent=2))
