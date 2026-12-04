from copy import deepcopy
from dataclasses import replace
import json
import time

import pytest

import ai_provider
from common import CrawlError,save
from indexer import gemma,passages
from jobs import blockers
from policy_maintenance import APP,identity
from policy_scheduler import job_for,receipt,schedule
from state import connect

IMAGE='dbsanfte/frontend@sha256:'+'1'*64


class Kube:
    def __init__(self,items=()):self.items=list(items);self.created=[]
    def jobs(self):return self.items.copy()
    def create(self,job):
        self.created.append(deepcopy(job));self.items.append(deepcopy(job))
        return deepcopy(job)


def background(root,kube):return schedule(root,kube,kube.items.copy(),IMAGE)


def complete(root,kube,*,phase='bounded',next_at=0,valid=True):
    with connect(root) as store:state=store.get('policy_maintenance')
    job=next(j for j in kube.items if j['metadata']['name']==state['name'])
    job['status']={'conditions':[{'type':'Complete','status':'True'}]}
    record=dict(job=state['name'],policy=state['policy'],model=gemma.MODEL,image=IMAGE,key=identity(),
                scanned=20,updated=2,reused=17,failed=1,skipped=0,unresolved=1,next_at=next_at,
                phase=phase,terminal=True,updated_at=time.time())
    if not valid:record['image']='wrong-image'
    (root/'indexing-state').mkdir(exist_ok=True)
    save(root/'indexing-state'/(state['name']+'.json'),record)
    return state


def test_import_slot_ignores_every_background_and_legacy_job_but_serializes_pending_imports():
    legacy={'metadata':{'name':'reindex-running'},'spec':{},'status':{'active':1}}
    policy=job_for('eqarchives-policy-'+identity()+'-1',IMAGE)
    peer={'metadata':{'name':'other-import','labels':{'app':'eqarchives-capture-import'}},'spec':{},'status':{'active':0}}
    original=deepcopy([legacy,policy,peer])
    assert blockers([legacy,policy],'own')==[]
    assert blockers([legacy,policy,peer],'own')==['other-import']
    assert [legacy,policy,peer]==original
    peer['spec']['suspend']=True;assert blockers([peer],'own')==[]


def test_policy_job_has_no_paid_publication_cluster_credentials_or_archive_write_mounts():
    job=job_for('eqarchives-policy-'+identity()+'-1',IMAGE);pod=job['spec']['template']['spec'];container=pod['containers'][0]
    assert job['spec']['activeDeadlineSeconds']==900 and job['spec']['ttlSecondsAfterFinished']==86400
    assert job['spec']['backoffLimit']==0 and pod['automountServiceAccountToken'] is False
    assert pod['securityContext']['runAsUser']==10001 and container['securityContext']['readOnlyRootFilesystem']
    secrets=[s['secret']['name'] for v in pod['volumes'] if v['name']=='credentials' for s in v['projected']['sources']]
    assert secrets==['eqarchives-policy-indexer-secrets','search-eqarchives-secrets']
    writable=[m for m in container['volumeMounts'] if not m.get('readOnly')]
    assert {m['mountPath'] for m in writable}=={'/indexing-state','/tmp'}
    assert not any(e['name'].startswith('LUNA_') for e in container['env'])
    assert next(e['value'] for e in container['env'] if e['name']=='EMBEDDING_URL').startswith('http://cuda-batch-inference.')
    env={e['name']:e.get('value') for e in container['env']}
    assert env['EMBEDDING_BATCH_SIZE']=='8' and env['EMBEDDING_BATCH_CONCURRENCY']=='4'
    assert env['POLICY_PREPARATION_WORKERS']=='2'
    assert container['resources']['limits']=={'cpu':'2','memory':'3Gi'}
    assert next(e for e in container['env'] if e['name']=='ELASTICSEARCH_INDEX')['valueFrom']['secretKeyRef']['key']=='es_index'
    for name,image in [('invalid',IMAGE),('eqarchives-policy-'+identity()+'-1','latest')]:
        with pytest.raises(CrawlError):job_for(name,image)


def test_legacy_jobs_delay_only_policy_sweeps_and_existing_jobs_are_never_modified(tmp_path):
    legacy={'metadata':{'name':'existing-full-reindex','uid':'original'},'spec':{},'status':{'active':0}}
    original=deepcopy(legacy);kube=Kube([legacy])
    result=background(tmp_path,kube)
    assert result['phase']=='waiting_jobs' and not kube.created and legacy==original
    legacy['status']={'conditions':[{'type':'Complete','status':'True'}]}
    result=background(tmp_path,kube)
    assert result['phase']=='running' and len(kube.created)==1
    assert background(tmp_path,kube)['phase']=='running' and len(kube.created)==1


def test_paid_policy_slice_mounts_only_the_luna_item_and_shared_account(tmp_path, monkeypatch):
    monkeypatch.setenv('PASSAGE_REENRICHMENT_ENABLED', '1')
    kube=Kube()
    body=background(tmp_path,kube)
    result=schedule(tmp_path,kube,kube.items.copy(),IMAGE,enrichment=True)
    assert result['enrichment_enabled']
    assert body['name']!=result['name'] and len(kube.created)==2
    pod=kube.created[1]['spec']['template']['spec']
    container=pod['containers'][0]
    secrets={s['secret']['name']:s['secret']['items']
             for v in pod['volumes'] if v['name']=='credentials' for s in v['projected']['sources']}
    assert secrets['eqarchives-curation-secrets']==[{'key':'luna_api_key','path':'luna_api_key'}]
    assert not pod['automountServiceAccountToken']
    assert container['resources'] == {'requests':{'cpu':'100m','memory':'512Mi'},
                                      'limits':{'cpu':'8','memory':'4Gi'}}
    assert {'name':'ENRICHMENT_MEMORY_LIMIT_MIB','valueFrom':{'resourceFieldRef':{
        'resource':'limits.memory','divisor':'1Mi'}}} in container['env']
    assert {'name':'LUNA_DAILY_BUDGET_ROOT','value':'/luna-budget'} in container['env']
    assert {'name':'LUNA_ENRICHMENT_WORKERS','valueFrom':{'configMapKeyRef':{
        'name':'eqarchives-enrichment-tuning','key':'luna_workers','optional':True}}} in container['env']
    assert {'name':'LUNA_PREPARATION_WORKERS','valueFrom':{'configMapKeyRef':{
        'name':'eqarchives-enrichment-tuning','key':'preparation_workers','optional':True}}} in container['env']
    assert {'name':'staging','mountPath':'/luna-budget','subPath':'luna-budget'} in container['volumeMounts']
    assert all(m['readOnly'] for m in container['volumeMounts']
               if m['mountPath'] in ('/data','/archive-sources','/archive'))
    assert container['command'][1].endswith('/enrichment_worker.py')
    assert not body['enrichment_enabled']


def test_dedicated_lane_waits_for_legacy_paid_job_and_allows_free_chunking(tmp_path):
    legacy=job_for('eqarchives-policy-'+identity()+'-88',IMAGE,enrichment=True)
    kube=Kube([legacy]);before=deepcopy(legacy)
    paid=lambda: schedule(tmp_path,kube,kube.items.copy(),IMAGE,enrichment=True)
    assert paid()['phase']=='waiting_jobs' and legacy==before and not kube.created
    legacy['status']={'conditions':[{'type':'Complete','status':'True'}]}
    assert paid()['phase']=='running' and len(kube.created)==1
    assert background(tmp_path,kube)['phase']=='running' and len(kube.created)==2


def test_dedicated_budget_receipt_persists_pause_without_blocking_body_jobs(tmp_path, monkeypatch):
    kube=Kube()
    state=schedule(tmp_path,kube,[],IMAGE,enrichment=True)
    job=kube.items[0]
    job['status']={'conditions':[{'type':'Complete','status':'True'}]}
    counts=dict(updated=73,reused=2,failed=1,skipped=0)
    next_at=time.time()+3600
    progress=dict(job=state['name'],policy=passages.VERSION,model=gemma.MODEL,image=IMAGE,key=identity(),
                  scanned=76,unresolved=0,terminal=True,phase='waiting_budget',updated_at=time.time(),next_at=next_at,
                  execution={'luna_workers':4,'embedding_waves':3,'examined':12,'preparation_workers':8,'luna_local_waits':2,
                             'scope_budget_retries':2,'scope_budget_exhausted':1},
                  enrichment={**counts,'last_reason':None,'phase':'waiting_budget','next_at':next_at},**counts)
    (tmp_path/'indexing-state').mkdir(exist_ok=True)
    save(tmp_path/'indexing-state'/(state['name']+'.json'),progress)
    paid=schedule(tmp_path,kube,kube.items.copy(),IMAGE,enrichment=True)
    assert paid['phase']=='waiting_budget' and paid['next_at']==next_at and len(kube.created)==1
    assert paid['progress']['execution'] == progress['execution']
    assert background(tmp_path,kube)['phase']=='running' and len(kube.created)==2
    previous=deepcopy(job)
    monkeypatch.setattr('policy_scheduler.current_provider', lambda: replace(ai_provider.DEFAULT_PROVIDER, revision=1))
    resumed=schedule(tmp_path,kube,kube.items.copy(),IMAGE,enrichment=True)
    assert resumed['phase']=='running' and resumed['provider_revision']==1 and resumed['name']!=state['name']
    assert job==previous


def test_waiting_imports_never_hold_the_reindex_slot(tmp_path):
    with connect(tmp_path) as store:
        store.db.execute("INSERT INTO batches VALUES ('site','published_waiting_index','{}','',NULL,NULL,NULL,'now','now')");store.db.commit()
    kube=Kube()
    assert background(tmp_path,kube)['phase']=='running'


def test_bounded_slices_continue_from_receipts_and_completed_sweeps_wait(tmp_path):
    kube=Kube();first=background(tmp_path,kube);name=first['name']
    complete(tmp_path,kube)
    second=background(tmp_path,kube)
    assert second['name']!=name and second['sequence']==2 and len(kube.created)==2
    assert second['progress']['reused']==17 and second['progress']['unresolved']==1
    complete(tmp_path,kube,phase='sweep_waiting',next_at=time.time()+3600)
    assert background(tmp_path,kube)['phase']=='sweep_waiting' and len(kube.created)==2


def test_execution_receipts_report_acknowledged_work_and_reject_unbounded_fields(tmp_path):
    kube=Kube();background(tmp_path,kube);state=complete(tmp_path,kube)
    path=tmp_path/'indexing-state'/(state['name']+'.json')
    data=json.loads(path.read_text());data['execution']={'preparation_workers':2,'documents':20,'stored_vectors_reused':90,'submitted_inputs':3}
    save(path,data)
    assert receipt(tmp_path,state)['execution']==data['execution']
    for bad in ({'preparation_workers':True},{'preparation_workers':5},{'submitted_inputs':-1},{'private_source':'unexpected'}):
        save(path,{**data,'execution':bad});assert receipt(tmp_path,state) is None


def test_invalid_completion_and_worker_failures_retry_without_claiming_completion(tmp_path):
    kube=Kube();background(tmp_path,kube);complete(tmp_path,kube,valid=False)
    state=background(tmp_path,kube)
    assert state['phase']=='retry_wait' and state['error'] and len(kube.created)==1
    with connect(tmp_path) as store:
        value=store.get('policy_maintenance');value['next_at']=0;store.set('policy_maintenance',value)
    second=background(tmp_path,kube);assert second['sequence']==2
    kube.items[-1]['status']={'conditions':[{'type':'Failed','status':'True'}]}
    assert background(tmp_path,kube)['phase']=='retry_wait'


def test_uncertain_create_reuses_identity_until_reconciled_and_cannot_duplicate_work(tmp_path):
    class Lost(Kube):
        def create(self,job):
            super().create(job)
            raise OSError('Lost response with private details')
    kube=Lost();state=background(tmp_path,kube)
    assert state['phase']=='checking_submission' and 'private' not in state['error']
    assert background(tmp_path,kube)['name']==state['name'] and len(kube.created)==1
    # An absent response/Job is retried with its exact original name. Once a
    # Job has been observed, disappearance needs verification instead.
    kube.items.clear();assert background(tmp_path,kube)['phase']=='retry_wait'
    class Missing(Kube):
        def create(self,job):
            self.created.append(deepcopy(job));raise OSError('request never arrived')
    missing=Missing();other=tmp_path/'other'
    background(other,missing);background(other,missing)
    assert len(missing.created)==2 and missing.created[0]['metadata']['name']==missing.created[1]['metadata']['name']


def test_changed_job_identity_and_missing_unverified_job_pause_only_background(tmp_path):
    kube=Kube();state=background(tmp_path,kube)
    kube.items[0]['spec']['template']['spec']['containers'][0]['image']='unexpected'
    assert background(tmp_path,kube)['phase']=='attention'
    kube.items.clear()
    assert background(tmp_path,kube)['phase']=='retry_wait'
    assert blockers(kube.items,'new-import')==[]


def test_ttl_retains_verified_receipts_and_policy_changes_start_a_fresh_cursor(tmp_path,monkeypatch):
    kube=Kube();background(tmp_path,kube);state=complete(tmp_path,kube,next_at=time.time()+3600)
    kube.items.clear()
    assert background(tmp_path,kube)['phase']=='sweep_waiting'
    assert receipt(tmp_path,state)['terminal'] is True
    monkeypatch.setattr(passages,'VERSION','eq-passages-480-v999')
    result=background(tmp_path,kube)
    assert result['policy']==passages.VERSION and result['sequence']==1 and result['key']!=state['key']
