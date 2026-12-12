import json
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import threading

import pytest

from capture_flow import Action, transition
from captures import archive_path
from common import CrawlError
from conftest import add_candidate, manifest_for
from common import digest
from review import apply_decisions, record
from server import create_app
from state import connect
from test_server import call
from worker import Worker


def approve(app, row):
    return call(app,'POST','/api/decisions',[{'id':row['id'],'manifest_sha256':row['manifest_sha256'],'decision':'approve'}])


def make_due(root):
    with connect(root) as store:
        for row in store.db.execute("SELECT id,decision FROM candidates WHERE state='approved_waiting_batch'").fetchall():
            grant=json.loads(row['decision'])
            grant['capture_after']='2020-01-01T00:00:00+00:00'
            store.db.execute('UPDATE candidates SET decision=? WHERE id=?',(json.dumps(grant),row['id']))
        store.db.commit()


def test_approval_moves_views_and_undo_restores_the_suggestion_without_execution(candidate):
    root,row=candidate
    app=create_app(root,start_worker=False)
    assert approve(app,row).status_code==200
    assert call(app,'GET','/api/queue').json()['total']==0
    queued=call(app,'GET','/api/queue?filter=approved').json()
    assert queued['total']==1 and queued['operations']==[]
    assert queued['candidates'][0]['decision']['capture_after']>queued['candidates'][0]['decision']['reviewed_at']
    payload={'id':row['id'],'manifest_sha256':row['manifest_sha256']}
    assert call(app,'POST','/api/undo',{**payload,'manifest_sha256':'stale'}).status_code==409
    assert call(app,'POST','/api/undo',payload).status_code==200
    restored=call(create_app(root,start_worker=False),'GET','/api/queue').json()['candidates'][0]
    assert restored['state']=='approval_pending' and restored['decision'] is None
    assert restored['captures']==row['captures'] and restored['rating']==row['rating']
    assert call(app,'GET','/api/queue?filter=approved').json()['total']==0
    assert call(app,'POST','/api/undo',payload).status_code==409
    with connect(root) as store:
        assert store.db.execute("SELECT COUNT(*) FROM events WHERE action='approval_undone'").fetchone()[0]==1


def test_queue_exceeds_one_page_and_drains_in_bounded_batches(tmp_path,monkeypatch):
    root=tmp_path/'state'
    rows=[add_candidate(root,url=f'http://guild{index}.example/eq/news.html') for index in range(61)]
    with connect(root) as store:
        apply_decisions(store,[{'id':row['id'],'manifest_sha256':row['manifest_sha256'],'decision':'approve'} for row in rows],capture_delay=60)
    app=create_app(root,start_worker=False)
    first=call(app,'GET','/api/queue?filter=approved').json()
    second=call(app,'GET','/api/queue?filter=approved&offset=50').json()
    assert first['total']==61 and len(first['candidates'])==50 and len(second['candidates'])==11
    worker=Worker(root)
    try:
        worker.capture_queue()
        assert call(app,'GET','/api/queue?filter=approved').json()['approved']==61
        make_due(root)
        worker.capture_queue()
        current=call(app,'GET','/api/queue?filter=approved').json()
        assert current['approved']==60 and current['capturing']==1
        assert len(current['operations'])==1
        claimed=current['operations'][0]['payload']['sites']
        assert [row['id'] for row in claimed]==[rows[0]['id']]
        # Later sites remain undoable even after the grace period has expired.
        assert call(app,'POST','/api/undo',{'id':rows[1]['id'],'manifest_sha256':rows[1]['manifest_sha256']}).status_code==200
        worker.capture_queue()
        assert len(call(app,'GET','/api/queue?filter=all').json()['active_captures'])==2
        def complete(root,batch_id,sites,progress):
            return {'schema':1,'batch_id':batch_id,'sites':sites,'captures':[
                {**site['captures'][0],'candidate_id':site['id'],'archive_path':archive_path(site['captures'][0])} for site in sites]}
        monkeypatch.setattr('worker.capture_sites',complete)
        worker.operation()
        recent=call(app,'GET','/api/queue?filter=captured').json()
        assert recent['total']==1 and all(row['coverage']['capture']['batch_id'] for row in recent['candidates'])
        assert call(app,'POST','/api/undo',{'id':rows[0]['id'],'manifest_sha256':rows[0]['manifest_sha256']}).status_code==409
        worker.capture_queue()
        assert call(app,'GET','/api/queue?filter=approved').json()['approved']==57
    finally:worker.lease.close()


def test_undo_and_worker_claim_have_one_atomic_winner(candidate):
    root,row=candidate
    app=create_app(root,start_worker=False)
    approve(app,row)
    worker=Worker(root)
    barrier=threading.Barrier(2)
    try:
        make_due(root)
        def undo():
            barrier.wait()
            return call(app,'POST','/api/undo',{'id':row['id'],'manifest_sha256':row['manifest_sha256']}).status_code
        def claim():
            barrier.wait()
            worker.capture_queue()
        with ThreadPoolExecutor(max_workers=2) as pool:
            undone=pool.submit(undo)
            captured=pool.submit(claim)
            code=undone.result()
            captured.result()
        current=call(app,'GET','/api/queue?filter=all').json()
        state=current['candidates'][0]['state']
        assert (code,state,len(current['operations'])) in ((200,'approval_pending',0),(409,'capturing',1))
    finally:worker.lease.close()


def test_legacy_approval_grace_is_persistent_across_worker_restart(candidate):
    root,row=candidate
    with connect(root) as store:
        apply_decisions(store,[{'id':row['id'],'manifest_sha256':row['manifest_sha256'],'decision':'approve'}])
    worker=Worker(root)
    worker.lease.close()
    app=create_app(root,start_worker=False)
    original=call(app,'GET','/api/queue?filter=approved').json()['candidates'][0]['decision']['capture_after']
    restarted=Worker(root)
    try:
        assert call(app,'GET','/api/queue?filter=approved').json()['candidates'][0]['decision']['capture_after']==original
        restarted.capture_queue()
        assert call(app,'GET','/api/queue?filter=approved').json()['operations']==[]
    finally:restarted.lease.close()


def test_capture_reranks_approvals_after_active_site_finishes(candidate, monkeypatch):
    root, current = candidate
    app = create_app(root, start_worker=False)
    assert approve(app, current).status_code == 200
    make_due(root)
    worker = Worker(root)
    def complete(root, batch_id, sites, progress):
        return {'schema': 1, 'batch_id': batch_id, 'sites': sites, 'captures': [
            {**site['captures'][0], 'candidate_id':site['id'], 'archive_path':archive_path(site['captures'][0])}
            for site in sites]}
    monkeypatch.setattr('worker.capture_sites', complete)
    try:
        worker.capture_queue()
        expected = {}
        for kind, title, pages in [('guild', 'EQ guild', 12000), ('forum', 'EQ forums', 130),
                                    ('independent_information', 'Illia’s Bestiary', 1500),
                                    ('aggregator', 'EverQuest News', 5000)]:
            site = add_candidate(root, f'http://{kind}.example/')
            with connect(root) as store:
                captures = [{**site['captures'][0], 'title': title}]
                store.db.execute('UPDATE candidates SET captures=?,rating=? WHERE id=?',
                                 (json.dumps(captures),json.dumps({**site['rating'], 'category':kind}),site['id']))
                store.db.execute('INSERT INTO capture_size_estimates(candidate,scope,mode,pages) VALUES (?,?,?,?)',
                                 (site['id'],site['scope'],site['scope_mode'],pages))
                store.db.commit()
                site = record(store, store.db.execute('SELECT * FROM candidates WHERE id=?', (site['id'],)).fetchone())
            assert approve(app, site).status_code == 200
            expected[kind] = site['id']
        make_due(root)
        worker.capture_queue()
        listed = call(app, 'GET', '/api/queue?filter=queued&compact=1').json()
        assert listed['workers']['capture']['payload']['sites'][0]['id'] == current['id']
        order = [expected[kind] for kind in ('aggregator','independent_information','forum','guild')]
        assert [item['payload']['sites'][0]['id'] for item in listed['active_captures']] == [current['id'], order[0]]
        assert [row['id'] for row in listed['candidates']] == order[1:]
        assert listed['activity']['next_capture']['id'] == order[1]
        assert [row['id'] for row in call(app, 'GET', '/api/queue?filter=approved').json()['candidates']] == order[1:]
        for index, identifier in enumerate(order[1:], 1):
            assert call(app, 'GET', f'/api/candidate?id={identifier}').json()['queue_position'] == index
        worker.operation()
        worker.capture_queue()
        assert call(app, 'GET', '/api/queue?filter=queued&compact=1').json()['workers']['capture']['payload']['sites'][0]['id'] == order[0]
    finally:
        worker.close()


def test_two_active_captures_and_one_waiting_until_a_slot_opens(candidate, monkeypatch):
    root, first = candidate
    second = add_candidate(root, 'http://second.example/')
    third = add_candidate(root, 'http://third.example/')
    app = create_app(root, start_worker=False)
    for site in (first, second, third):
        assert approve(app, site).status_code == 200
    make_due(root)

    entered = {row['id']: threading.Event() for row in (first, second, third)}
    release = {row['id']: threading.Event() for row in (first, second, third)}

    def capture(root, batch_id, sites, progress):
        site, = sites
        progress({'phase': 'downloading', 'files': 1})
        entered[site['id']].set()
        assert release[site['id']].wait(20)
        return {'schema': 1, 'batch_id': batch_id, 'sites': sites, 'captures': [
            {**site['captures'][0], 'candidate_id': site['id'], 'archive_path': archive_path(site['captures'][0])}]}

    monkeypatch.setattr('worker.capture_sites', capture)
    worker = Worker(root)

    def run_capture():
        worker.capture_queue()
        worker.operation()

    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            try:
                running = [pool.submit(run_capture), pool.submit(run_capture)]
                assert entered[first['id']].wait(4)
                assert entered[second['id']].wait(4)
                pool.submit(run_capture).result(timeout=4)
                listing = call(app, 'GET', '/api/queue?compact=1&filter=capturing').json()
                assert listing['capture_slots'] == 2
                assert {op['payload']['sites'][0]['id'] for op in listing['active_captures']} == {first['id'], second['id']}
                assert [op['result']['progress']['files'] for op in listing['active_captures']] == [1, 1]
                detail = call(app, 'GET', f"/api/candidate?id={third['id']}").json()
                assert detail['queue_position'] == 1 and detail['queue_blocker']
                assert not entered[third['id']].is_set()
                release[first['id']].set()
                _, unfinished = wait(running, timeout=4, return_when=FIRST_COMPLETED)
                assert len(unfinished) == 1
                resumed = pool.submit(run_capture)
                assert entered[third['id']].wait(4)
                assert not release[second['id']].is_set()
                release[third['id']].set()
                resumed.result(timeout=4)
            finally:
                for event in release.values():
                    event.set()
        with connect(root) as store:
            assert store.db.execute("SELECT COUNT(*) FROM operations WHERE kind='capture' AND state='completed'").fetchone()[0] == 3
    finally:
        worker.close()


def test_capture_rank_respects_grace_holds_and_scope_changes(tmp_path):
    from capture_queue import next_entry, queue_order

    root = tmp_path / 'state'
    soon = json.dumps({'capture_after': '2020-01-01'})
    later = json.dumps({'capture_after': '2099-01-01'})
    with connect(root) as store:
        for identifier, grant, mode, category in [('held', soon, 'site', 'forum'), ('future', later, 'site', 'forum'),
                                                   ('fallback', soon, 'site', 'guild'), ('former', soon, 'site', 'forum'),
                                                   ('measured', soon, 'site', 'forum')]:
            scope = f'http://{identifier}.example/'
            store.db.execute('INSERT INTO candidates(id,url,scope,state,decision,coverage,rating) VALUES (?,?,?,?,?,?,?)',
                             (identifier,scope,scope,'approved_waiting_batch',grant,json.dumps({'scope_mode':mode}),
                              json.dumps({'category':category})))
            estimate_scope = scope + 'different/' if identifier == 'former' else scope
            store.db.execute('INSERT INTO capture_size_estimates(candidate,scope,mode,pages) VALUES (?,?,?,?)',
                             (identifier,estimate_scope,mode,50 if identifier == 'measured' else 10000))
        store.db.execute('INSERT INTO capture_queue_failures VALUES (?,?,?,?)', ('held',soon,'Needs correction','now'))
        assert queue_order(store, '2025') == ['measured','former','fallback','future','held']
        assert next_entry(store, '2025')['id'] == 'measured'
        assert next_entry(store, '2099-01-02')['id'] == 'future'


def test_existing_queue_is_backfilled_and_reranks_when_metadata_changes(tmp_path):
    from capture_queue import has_ready_entry, next_entry, queue_order
    from common import Store

    root = tmp_path / 'state'
    grant = json.dumps({'capture_after': '2020-01-01'})
    legacy = Store(root)
    try:
        legacy.db.executemany('INSERT INTO candidates(id,url,state,decision,rating) VALUES (?,?,?,?,?)', [
            ('guild','http://guild.example/','approved_waiting_batch',grant,'{"category":"guild"}'),
            ('new','http://new.example/','approved_waiting_batch',grant,'{"category":"guild"}')])
        legacy.db.commit()
        with connect(root) as store:
            assert queue_order(store, '2025') == ['guild','new']
            legacy.db.execute("UPDATE candidates SET rating=? WHERE id='new'", ('{"category":"forum"}',))
            legacy.db.commit()
            assert next_entry(store, '2025')['id'] == 'new'
            legacy.db.execute("INSERT OR REPLACE INTO candidates(id,url,state) VALUES ('new','http://new.example/','approval_pending')")
            legacy.db.commit()
            assert next_entry(store, '2025')['id'] == 'guild'
            legacy.db.execute("DELETE FROM candidates WHERE id='guild'")
            legacy.db.commit()
            assert not has_ready_entry(store, '2025')
    finally:
        legacy.close()


def test_publication_can_queue_during_capture_without_starting_another_download(candidate):
    from state import enqueue
    root,row=candidate
    manifest=manifest_for(row)
    with connect(root) as store:
        capture=enqueue(store,'capture',{'batch_id':'b'*32,'sites':[]})
        store.db.execute("UPDATE operations SET state='running' WHERE id=?",(capture,))
        store.db.execute("INSERT INTO batches VALUES (?,'awaiting_review',?,?,NULL,NULL,NULL,'now','now')",
                         (manifest['batch_id'],json.dumps(manifest),digest(manifest)))
        store.db.commit()
    app=create_app(root,start_worker=False)
    response=call(app,'POST','/api/publish',{'id':manifest['batch_id'],'manifest_sha256':digest(manifest)})
    assert response.status_code==202
    operations=call(app,'GET','/api/queue').json()['operations']
    assert [(row['kind'],row['state']) for row in operations]==[('capture','running'),('publish','queued')]


@pytest.mark.parametrize('state,action',[('capturing',Action.UNDO),('published',Action.APPROVE),('approval_pending',Action.COMPLETE),('captured_awaiting_review',Action.INDEX)])
def test_out_of_order_transitions_are_rejected(state,action):
    with pytest.raises(CrawlError): transition(state,action)


@pytest.mark.parametrize('listing', [True, False])
def test_large_mixed_queue_has_bounded_query_work_and_fifo_ties(tmp_path, listing):
    from capture_queue import next_entry, queue_order
    with connect(tmp_path/'state') as store:
        approvals = [f'{number:024x}' for number in range(300)]
        resumes = [f'{number:024x}' for number in range(300, 600)]
        grant = json.dumps({'capture_after': '2020-01-01'})
        store.db.executemany('INSERT INTO candidates(id,url,state,decision) VALUES (?,?,?,?)',
            [(identifier, f'http://{identifier}.example/', 'approved_waiting_batch', grant)
                for identifier in approvals] +
            [(identifier, f'http://{identifier}.example/', 'capture_resume_queued', grant)
                for identifier in resumes])
        store.db.executemany('INSERT INTO operations(id,kind,state,payload,updated) VALUES (?,?,?,?,?)',
            [(identifier, 'capture', 'resume_queued', json.dumps({'sites': [{'id': identifier}]}),
              '2021-01-01') for identifier in resumes])
        store.db.execute('INSERT INTO capture_queue_failures VALUES (?,?,?,?)',
                         (approvals[0], grant, 'Needs correction', 'now',))
        store.db.commit()
        # A deterministic SQLite work budget catches the quadratic join without
        # relying on CI wall-clock speed. Both portal reads and worker claims
        # must handle the whole queue without a page/count cap.
        calls = 0
        def bounded():
            nonlocal calls
            calls += 1
            return calls > 200
        store.db.set_progress_handler(bounded, 1000)
        try:
            if listing:
                assert queue_order(store) == approvals[1:] + resumes + approvals[:1]
            else:
                selected = next_entry(store, '2025-01-01')
                assert selected['id'] == approvals[1] and selected['operation'] is None
        finally:
            store.db.set_progress_handler(None, 0)
