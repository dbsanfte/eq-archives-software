import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from common import CrawlError, Store, digest
from graph import staged_links
from review import checked_sources, record
from state import Lane, connect, enqueue
from worker import Worker, campaign
from conftest import add_candidate, manifest_for, mock_publication


def test_campaign_reuses_cached_graph_merges_artifacts_and_retains_paid_reservations(candidate,monkeypatch):
    root,known=candidate
    op={'id':'a'*32,'payload':{'max_candidates':50,'max_usd':2}}
    discovery=[]
    def discover(args,run):
        discovery.append(args.max_candidates)
        assert 'http://guild.example/' in run.get('excluded_scopes')
        add_candidate(run.root,url='http://new.example/eq/news.html',grade=None)
        run.set('discovery_result',{'candidates':1})
    monkeypatch.setattr('worker.discover',discover)
    monkeypatch.setattr('worker.sample',lambda args,run:run.set('sampling_result',{'staged':1}))
    response={'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':json.dumps({
        'relevance_grade':3,'quality_grade':3,'content_kind':'substantive','site_type':'unknown','scope_evidence':[],'grade':3,'category':'guild','confidence':'high','reason':'EQ guild history.','evidence':[{'slot':0,'excerpt':'EverQuest guild history.'}]})}]}],
        'usage':{'input_tokens':100,'output_tokens':100}}
    with patch('grading.Luna') as client:
        client.return_value.request.return_value=response
        result=campaign(root,op)
        assert result['candidates']==1
        assert client.return_value.request.call_count==1
        campaign(root,op)
        assert client.return_value.request.call_count==1
    assert discovery==[50]
    with connect(root) as store:
        rows=store.candidates()
        assert len(rows)==2
        new=next(record(store,row) for row in rows if 'new.example' in row['url'])
        assert new['captures'][0]['path'].startswith('runs/'+op['id']+'/')
        assert new['scope']=='http://new.example/eq/'
        assert checked_sources(store,new)[0]['complete_extracted_text']
    run=Store(root/'runs'/op['id'])
    try:
        assert run.db.execute('SELECT COUNT(*) FROM attempts').fetchone()[0]==1
        assert run.get('luna_budget_usd')==2
    finally:run.close()


def test_graded_staging_sources_spider_outward_once_with_provenance(candidate,tmp_path):
    root,row=candidate
    run=Store(tmp_path/'run')
    try:
        # The original fixture only has an internal link; add a source-bound
        # external link to a new verified high-grade candidate.
        add_candidate(root,url='http://links.example/eq/',body=b'<p>EverQuest guild history.</p><a href="http://other.example/eq/">Guild</a>')
        result=staged_links(root,run)
        assert result['staged_source_reads']==2
        evidence=json.loads(run.db.execute("SELECT evidence FROM links WHERE url='http://other.example/eq/'").fetchone()[0])
        assert evidence['source_judgment']=='model' and evidence['source_grade']==3
        assert 'source_staging_manifest' in evidence
        assert staged_links(root,run)['staged_source_reads']==0
    finally:run.close()


def test_capture_then_publication_operation_is_durable_without_any_index_write(candidate,monkeypatch):
    root,row=candidate
    manifest=manifest_for(row)
    with connect(root) as store:
        store.db.execute("INSERT INTO batches VALUES (?,'capturing',NULL,NULL,NULL,NULL,NULL,'now','now')",(manifest['batch_id'],))
        store.db.commit()
        enqueue(store,'capture',{'batch_id':manifest['batch_id'],'sites':manifest['sites']})
        store.db.execute("UPDATE candidates SET state='capturing'")
        store.db.commit()
    monkeypatch.setattr('worker.capture_sites',lambda *args,**kwargs:manifest)
    worker=Worker(root)
    try:
        worker.operation()
        with connect(root) as store:
            assert store.db.execute('SELECT state FROM batches').fetchone()[0]=='awaiting_review'
            assert store.db.execute('SELECT state FROM operations').fetchone()[0]=='completed'
            store.db.execute("UPDATE batches SET state='publication_requested'")
            store.db.commit()
            enqueue(store,'publish',{'batch_id':manifest['batch_id'],'manifest_sha256':digest(manifest)})
        mock_publication(monkeypatch, lambda *args:{'commit':'b'*40,'marker':'crawl-manifests/test.json'})
        worker.prepare_publication_turn(True)
        worker.operation(Lane.INDEXING)
        with connect(root) as store:
            assert store.db.execute('SELECT state FROM batches').fetchone()[0]=='published_waiting_index'
            assert store.db.execute('SELECT state FROM candidates').fetchone()[0]=='published'
        exported=json.loads((root/'batches'/manifest['batch_id']/'approved.json').read_text())
        assert exported['manifest_sha256']==digest(manifest)
        assert exported['publication']['commit']=='b'*40
    finally:worker.lease.close()


def test_capture_ranking_probes_less_often_during_downloads(candidate, monkeypatch):
    root, _ = candidate
    with connect(root) as store:
        operation = enqueue(store, 'capture', {})
        store.db.execute("UPDATE operations SET state='running' WHERE id=?", (operation,))
        store.db.commit()

    clock = 0
    probes = []

    def wait(seconds):
        nonlocal clock
        clock += seconds
        if clock == 120:
            with connect(root) as store:
                store.db.execute("UPDATE operations SET state='completed' WHERE id=?", (operation,))
                store.db.commit()
        return clock > 135

    def probe(root, transport, *, prefer_continuation):
        probes.append((clock, prefer_continuation))

    monkeypatch.setattr('worker.time', SimpleNamespace(monotonic=lambda: clock))
    monkeypatch.setattr('worker.measure_next', probe)
    worker = SimpleNamespace(root=root, transport=object(), stop=SimpleNamespace(wait=wait))
    Worker.run_capture_ranking(worker)

    assert probes == [(15, False), (105, True), (120, False), (135, True)]


def test_unknown_download_failure_stays_interrupted_and_sanitizes_upstream_details(candidate,monkeypatch):
    root,row=candidate
    with connect(root) as store:
        enqueue(store,'capture',{'batch_id':'a'*32,'sites':[]})
    def fail(*args,**kwargs):raise RuntimeError('secret-like upstream response must not appear in queue')
    monkeypatch.setattr('worker.capture_sites',fail)
    worker=Worker(root)
    try:
        worker.operation()
        with connect(root) as store:
            op=store.db.execute('SELECT state,error FROM operations').fetchone()
            assert op[0]=='interrupted'
            assert 'RuntimeError' in op[1]
            assert 'secret-like' not in op[1]
    finally:worker.lease.close()


def test_capture_progress_is_visible_during_work_and_survives_interruption(candidate,monkeypatch):
    from server import create_app
    from test_server import call
    root,row=candidate
    app=create_app(root,start_worker=False)
    batch_id='a'*32
    snapshot={'phase':'downloading','files':2,'bytes':1234,'urls_checked':3,
              'sites_done':0,'sites_total':1,'current_url':row['url'],'site_url':row['url']}
    with connect(root) as store:
        enqueue(store,'capture',{'batch_id':batch_id,'sites':manifest_for(row)['sites']})
    def capture(root,batch,sites,progress):
        progress(snapshot)
        current=call(app,'GET','/api/queue').json()['operations'][0]
        saved = current['result']['progress']
        assert current['state']=='running' and all(saved[k] == v for k,v in snapshot.items())
        assert saved['completion']['remaining'] is None
        raise CrawlError('Wayback HTTP 422; bounded retries exhausted')
    monkeypatch.setattr('worker.capture_sites',capture)
    worker=Worker(root)
    try:
        worker.operation()
        current=call(create_app(root,start_worker=False),'GET','/api/queue').json()['operations'][0]
        saved = current['result']['progress']
        assert current['state']=='interrupted' and all(saved[k] == v for k,v in snapshot.items())
        assert saved['completion']['remaining'] is None and saved['completion']['updated_at']
        assert current['result']['batch_id']==batch_id
    finally:worker.lease.close()
