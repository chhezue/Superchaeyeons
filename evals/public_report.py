"""공개 정답을 기존 평가 기준과 연결한다. 실제 에이전트 성능과 모의 판정을 분리한다."""
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import tempfile
import hashlib
from matrix import schedule, ARMS
from public_data import CLAR, TB, SWE, questions, dump, require, PINS, PARQUET
from score import judge, LIMITS


def read(path):
    return json.loads(path.read_text())


def task_copy(data,key,destination):
    """단일 작업만 빈 외부 디렉터리에 복사한다. 부모 데이터 경로를 에이전트에 마운트하지 않는다."""
    require(key in read(data/'index.json') and Path(key).name==key,'unknown ID')
    src=data/'inputs'/key
    require(not destination.resolve().is_relative_to(data.resolve()),'use separate mount')
    require(not src.is_symlink() and not any(p.is_symlink() for p in src.rglob('*')),'symlink')
    shutil.copytree(src,destination)
    return tree_digest(destination)


def tree_digest(root):
    digest=hashlib.sha256()
    for f in sorted(root.rglob('*')):
        if f.is_file():
            digest.update(str(f.relative_to(root)).encode()+b'\0'+hashlib.sha256(f.read_bytes()).digest())
    return digest.hexdigest()


def summarize(data, results):
    index=read(data/'index.json')
    totals=Counter()
    groups={}
    sources={}
    for key,item in index.items():
        partition=item['partition']
        source=item['source']
        sources.setdefault(source, Counter())[partition]+=1
        require(groups.setdefault(item['group'],partition)==partition,'split overlap')
        prompt=data/'inputs'/key/'instruction.md'
        require(hashlib.sha256(prompt.read_bytes()).hexdigest()==item['prompt_sha256'],key)
        gold=read(data/'private'/key/'gold.json')
        if source=='ClarifyCodeBench':
            refs=[q['question'] for q in gold['qa_pairs']]
            totals['qa_pairs']+=len(refs)
        elif source=='SWE-Clar':
            units=gold['units']
            refs=[u['ru_id'] for u in units if u['source_visibility']=='hidden']
            totals['units']+=len(units)
            totals['controls']+=len(gold['controls'])
            totals['visible']+=len(units)-len(refs)
            totals['hidden']+=len(refs)
            require(all(u['audit_question'] and u['content'] and u['tests'] for u in units),key)
            totals['test_links']+=sum(len(u['tests']) for u in units)
        elif source=='SWE-bench Verified':
            for field in ['FAIL_TO_PASS','PASS_TO_PASS']:
                totals[field]+=len(gold[field])
            if not gold['PASS_TO_PASS']:
                totals['no_regression_labels']+=1
            continue
        else:
            continue
        if refs and partition=='development':
            require(questions(refs,refs,False)=='pass',key)
            require(questions(refs,[],False)=='fail',key)
            require(questions(refs,refs+refs[:1],False)=='fail',key)
            totals['question_calibrations']+=1
    controls={}
    for key in CLAR+[SWE,TB]:
        require(index[key]['partition']=='development',key)
        row=read(results/(key+'.json'))
        if key in CLAR:
            require({k:v['reward'] for k,v in row['controls'].items()}==
                    dict(reference=1,equivalent=1,incorrect=0),key)
            wrong=row['controls']['incorrect']
            require(wrong['target'] in {f.split('-T')[0] for f in wrong['failed']},key)
        elif key==SWE:
            require(row['base']['fixed'] is False and row['patched']['fixed'] is True and
                    row['base']['regression_pass']==row['patched']['regression_pass']>0,key)
        else:
            require(row['reference']['tests']>0 and row['reference']['failures']==0 and
                    row['incorrect']['failures']>0,key)
        controls[key]=row
    keys=CLAR+[SWE,TB,'ccb-task_1']
    with tempfile.TemporaryDirectory() as d:
        for key in keys:
            digests={task_copy(data,key,Path(d)/arm/key) for arm in ARMS}
            require(len(digests)==1,key)
    example=read(results/'ccb.json')
    require(example['kind']=='upstream_sample' and example['metrics']['num_tasks']==5,'sample missing')
    return dict(upstream_sample=example,kind='public_calibration',versions=PINS,verified_sha256=PARQUET,
                sources=sources,counts=totals,controls=controls,smoke_ids=keys,
                schedule_rows=len(list(schedule(3,keys))),model_calls=0,
                actual_metrics={key:judge(key,{}) for key in LIMITS})


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data',type=Path)
    parser.add_argument('results',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--policy',type=Path)
    parser.add_argument('--harbor',type=Path)
    args=parser.parse_args()
    report=summarize(args.data,args.results)
    if args.policy:
        report['policy_probe']=read(args.policy)
    if args.harbor:
        comparison=read(args.harbor)
        rows=report['controls']['SWECLAR-035']['controls']
        require(set(comparison)==set(rows) and all(
            comparison[k]==dict(reward=row['reward'],failed=row['failed']) for k,row in rows.items()),
            'Harbor and direct checks differ')
        report['harbor_SWECLAR_035']=comparison
    dump(args.output,report)
