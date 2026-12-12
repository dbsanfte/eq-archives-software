"""Resumable, all-file CDX inventories for newly approved captures.

SQLite checkpoints each catalog page and each exact URL/date. No archive walk,
HTML-only spider, digest collapse, file-count ceiling or growing JSON rewrite.
Runtime limits pause acquisition; only an exhausted inventory reaches Indexing.
"""
from collections import defaultdict, deque
import json
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
from time import monotonic
from types import SimpleNamespace
from urllib.parse import urlsplit

from archive_layout import archive_path, ArchiveLayoutError
from capture_failures import FileRetries
from capture_progress import initialize_inventory_counts
from common import CAPTURE_WINDOW, CrawlError, Store, capture_exclusion, digest, in_capture_window, now, original_url, save, within_capture_scope
from indexer.capture_enrichment import policy_for_sites
from source_assets import PARKING_DEPENDENCY, asset_references
from state import CAPTURE_STREAMS

POLICY = 'complete-files-v1'
# Cumulative transport safeguards, deliberately large enough for thousands of
# files. Explicit resume can extend an exhausted allowance, retaining all usage.
ALLOWANCE = {'requests': 100000, 'bytes': 50 * 1024**3, 'seconds': 7 * 86400}
DISK_RESERVE = 256 * 1024**2
PROGRESS_INTERVAL = 3


def seed_retry(root, store, retained):
    """Copy only private catalog metadata; successful sources stay in place.

    The caller commits this together with the new plan. Repeated retries never
    alter an earlier review, reset transport usage, or re-download its files.
    """
    from state import valid_id
    directory = Path(root).resolve() / 'batches' / valid_id(retained.get('capture_batch_id', retained['batch_id'])) / 'complete'
    site = retained['sites'][0]['id']
    try:
        checkpoint = json.loads((directory / 'manifest.json').read_text())
        if digest(checkpoint) != retained.get('capture_manifest_sha256', digest(retained)):
            raise CrawlError('Completed capture checkpoint changed; failed files cannot be retried')
        source = sqlite3.connect((directory / 'crawl.sqlite3').as_uri() + '?mode=ro', uri=True)
        try:
            source.row_factory = sqlite3.Row
            captures = [json.loads(row[0]) for row in source.execute("SELECT capture FROM full_records WHERE site=? AND state='captured' ORDER BY rowid", (site,))]
            if captures != retained['captures']:
                raise CrawlError('Completed file inventory changed; failed files cannot be retried')
            for table in ('full_queries', 'full_records', 'full_dependencies', 'full_scanned', 'full_exclusions'):
                if table == 'full_exclusions' and not source.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone():
                    continue  # completed checkpoints from before host filtering
                restriction = "id IN (SELECT id FROM full_records WHERE site=?)" if table == 'full_scanned' else 'site=?'
                rows = source.execute('SELECT * FROM ' + table + ' WHERE ' + restriction, (site,))
                columns = [item[0] for item in rows.description]
                store.db.executemany(f"INSERT INTO {table}({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})", rows)
        finally:
            source.close()
    except (OSError, ValueError, sqlite3.Error) as error:
        raise CrawlError('Completed capture checkpoint is unavailable; saved files are retained') from error
    store.db.execute("UPDATE full_records SET state='pending',note=NULL WHERE state='unavailable'")
    store.db.execute("""UPDATE full_queries SET done=0,note=NULL WHERE note IS NOT NULL OR
        (found=0 AND EXISTS (SELECT 1 FROM full_dependencies d WHERE d.url=full_queries.url AND d.site=full_queries.site))""")


def board_limits(legacy):
    return {**legacy, 'max_captures': 1000000, 'max_catalog_rows': 10000000,
            'max_requests': ALLOWANCE['requests'], 'max_bytes': ALLOWANCE['bytes'],
            'max_seconds': ALLOWANCE['seconds'], 'max_page_bytes': 32 * 1024**2}


def configure_board(runner, fresh):
    """Opt only newly claimed portal work into complete captures, never old jobs."""
    if fresh:
        runner.config['complete_files'] = True
        runner.store.set(runner.name + '_config', runner.config)
    if runner.config.get('complete_files'):
        usage = runner.store.get('wayback_transport', {})
        stopped = runner.store.get(runner.name + '_status', {})
        exhausted = stopped.get('state') == 'bounded' and 'budget' in stopped.get('reason', '').lower()
        changes = {'max_' + key: max(usage.get(key, 0), runner.config['limits']['max_' + key]) + ALLOWANCE[key] for key in ALLOWANCE
                   if exhausted or usage.get(key, 0) >= runner.config['limits']['max_' + key]}
        for field, used in [('max_captures', sum(runner.status()['counts'].values())),
                            ('max_catalog_rows', runner.store.get(runner.name + '_catalog_rows', 0))]:
            if used >= runner.config['limits'][field]:
                changes[field] = used + board_limits(runner.config['limits'])[field]
        if changes:
            runner.extend(changes)


def allowed(url, site):
    if site['scope_mode'] in ('ezboard', 'sitepowerup'):
        return False  # these require the separate source-verified board engine
    value = original_url(url)
    if not value:
        return False
    if site['scope_mode'] == 'page':
        return value == original_url(site['url'])
    return within_capture_scope(value, site['scope'])


def verify_board_file(root, capture, site, retained):
    """A failed board replay must still prove ownership before joining a retry."""
    from captures import verified_source
    import ezboard
    import sitepowerup
    platform = ezboard if site['scope_mode'] == 'ezboard' else sitepowerup
    board = platform.board_name(site['scope'])
    page, _ = platform.source_page(verified_source(root, capture), capture['url'], capture.get('content_type') or '')
    forums = [row['token'] for row in retained.get('ezboard', {}).get('forums', [])]
    return not platform.source_problem(page) and platform.belongs(page, capture['url'], board, forums)


def record_key(site, url, stamp):
    return digest([site, original_url(url), stamp])


def asset_parent(capture):
    return {key: capture[key] for key in ('url', 'timestamp', 'sha256')}


def reconcile_parking_dependencies(root, store, dependencies):
    """Recheck old single-parent evidence before pruning any staged work."""
    db = store.db
    if store.get('parking_dependency_policy'):
        return
    try:
        blocked, reachable = legacy_parking_dependencies(root, db, dependencies)
    except (CrawlError, OSError, UnicodeError):
        # Keep legacy work when the saved evidence cannot prove an exclusion.
        return
    for url, site in blocked:
        db.execute('INSERT OR IGNORE INTO full_exclusions VALUES (?,?,?)', (site, url, PARKING_DEPENDENCY))
        db.execute("UPDATE full_queries SET done=1,note=NULL WHERE site=? AND url=? AND match='exact'", (site, url))
    for key, parent in reachable.items():
        if parent != dependencies[key]:
            db.execute('UPDATE full_dependencies SET parent=? WHERE url=? AND site=?', (json.dumps(parent), *key))
            dependencies[key] = parent
    if blocked:
        for row in db.execute("""SELECT id,site,url FROM full_records WHERE state IN ('pending','retry','unavailable')
                                 AND json_type(record,'$.supporting_source') IS NOT NULL"""):
            if (original_url(row['url']), row['site']) in blocked:
                db.execute("UPDATE full_records SET state='excluded',note=? WHERE id=?", (PARKING_DEPENDENCY, row['id']))
    store.set('parking_dependency_policy', True)


def legacy_parking_dependencies(root, db, dependencies):
    legacy_children, checked, parked = defaultdict(set), {}, set()
    for (_, site), parent in dependencies.items():
        identifier = record_key(site, parent['url'], parent['timestamp'])
        if identifier not in checked:
            row = db.execute("SELECT capture FROM full_records WHERE id=? AND state='captured'", (identifier,)).fetchone()
            capture = json.loads(row[0]) if row else None
            checked[identifier] = asset_parent(capture) if capture and asset_references(root, capture, classify=True)[1] else None
    for key, parent in dependencies.items():
        site = key[1]
        legacy_children[(original_url(parent['url']), site)].add(key)
        if checked[record_key(site, parent['url'], parent['timestamp'])] == parent:
            parked.add(key)
    if not parked:
        return set(), {}
    candidates = deque(parked)
    while candidates:
        children = legacy_children[candidates.popleft()] - parked
        parked.update(children)
        candidates.extend(children)

    # A legacy dependency remembers only its first parent. A real page may
    # also refer to it. Walk every saved primary source and the reachable
    # supporting files before marking a dependency as parking-only.
    assets, reachable, pending = defaultdict(list), {}, deque()
    def visit(capture):
        urls, parked = asset_references(root, capture, classify=True)
        if not parked:
            for url in sorted(urls):
                key = (url, capture['candidate_id'])
                if key in dependencies and key not in reachable:
                    reachable[key] = asset_parent(capture)
                    pending.append(key)

    for row in db.execute("SELECT id,capture FROM full_records WHERE state='captured'"):
        capture = json.loads(row['capture'])
        if capture.get('supporting_source'):
            assets[(original_url(capture['url']), capture['candidate_id'])].append(row['id'])
        else:
            visit(capture)
    while pending:
        for identifier in assets.get(pending.popleft(), ()):
            capture = db.execute('SELECT capture FROM full_records WHERE id=?', (identifier,)).fetchone()
            visit(json.loads(capture[0]))

    return parked - reachable.keys(), {key: reachable[key] for key in parked & reachable.keys()}


def capture(root, batch_id, sites, downloader_factory, progress=None, base_manifest=None):
    from captures import check_manifest, describe_source, verified_path
    retained = None
    if any(site.get('continued_from') for site in sites):
        from capture_continuation import retained_manifest
        if len(sites) != 1 or base_manifest:
            raise CrawlError('Continue each incomplete ordinary site independently')
        retained = retained_manifest(root, sites[0])
    root = Path(root)
    directory = root / 'batches' / batch_id / 'complete'
    store = Store(directory)
    db = store.db
    downloader = None
    retries = FileRetries(store)
    signature = digest(sites)
    last_progress = None
    try:
        db.executescript('''
          CREATE TABLE IF NOT EXISTS full_queries (
            id TEXT PRIMARY KEY, site TEXT NOT NULL, url TEXT NOT NULL, match TEXT NOT NULL,
            resume TEXT, done INTEGER NOT NULL DEFAULT 0, found INTEGER NOT NULL DEFAULT 0, note TEXT);
          CREATE TABLE IF NOT EXISTS full_records (
            id TEXT PRIMARY KEY, site TEXT NOT NULL, url TEXT NOT NULL, timestamp TEXT NOT NULL,
            record TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', capture TEXT,
            archive_path TEXT UNIQUE, note TEXT);
          CREATE INDEX IF NOT EXISTS full_pending ON full_records(state);
          CREATE TABLE IF NOT EXISTS full_dependencies (url TEXT, site TEXT, parent TEXT NOT NULL, PRIMARY KEY(url,site));
          CREATE TABLE IF NOT EXISTS full_scanned (id TEXT PRIMARY KEY);
          CREATE TABLE IF NOT EXISTS full_exclusions (site TEXT, url TEXT, reason TEXT NOT NULL, PRIMARY KEY(site,url));
        ''')
        if 'note' not in {row['name'] for row in db.execute('PRAGMA table_info(full_queries)')}:
            db.execute('ALTER TABLE full_queries ADD COLUMN note TEXT')
            db.commit()
        config = store.get('complete_config')
        if config and config['signature'] != signature:
            raise CrawlError('Approved capture scope or evidence changed after acquisition started')
        if not config:
            config = {'signature': signature, 'created_at': now(), 'limits': dict(ALLOWANCE)}
            retrying = retained and sites[0].get('continued_from', {}).get('mode') == 'retry_failed'
            if retrying:
                seed_retry(root, store, retained)
                config['limits'] = dict(retained['limits'])
            if base_manifest or retained:
                # Commit usage with the initial plan, without a separate commit
                # that could reset later usage following interrupted setup.
                db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',
                           ('wayback_transport', json.dumps((base_manifest or retained).get('transport', {}))))
            for site in ([] if base_manifest or retrying else sites):
                scope = urlsplit(site['scope'])
                match = 'exact' if site['scope_mode'] == 'page' or scope.query or not scope.path.endswith('/') else 'prefix'
                url = site['url'] if site['scope_mode'] == 'page' else site['scope']
                if not allowed(url.rstrip('/') + '/__capture_scope_probe__', site):
                    match = 'exact'  # unidentified shared-host roots cannot scan every account
                if match == 'prefix' and scope.path != '/':
                    url = url.rstrip('/')  # include the directory's extensionless index; filter /eq2 below
                db.execute('INSERT INTO full_queries(id,site,url,match) VALUES (?,?,?,?)',
                           (digest([site['id'], url]), site['id'], url, match))
            # Commit the plan and initial queries together. A crash must never
            # leave a configured run with no inventory query to resume.
            store.set('complete_config', config)
        result_path = directory / 'manifest.json'
        if result_path.exists():
            result = json.loads(result_path.read_text())
            check_manifest(root, result)
            return result
        initialize_inventory_counts(db)
        # A later worker turn retries deferred URLs, retaining attempts and all
        # successful sources. Never reopen a completed immutable manifest.
        db.execute("UPDATE full_records SET state='pending' WHERE state='retry'")
        db.execute('UPDATE full_queries SET done=0 WHERE done=-1')
        db.commit()
        used = store.get('wayback_transport', {})
        # An exhausted allowance needs explicit resume; scheduled transport
        # retries retain the original approval and cumulative usage.
        extended = [key for key in ALLOWANCE if store.get('extend_transport_on_resume') or used.get(key, 0) >= config['limits'][key]]
        if extended:
            for key in extended:
                config['limits'][key] = max(used.get(key, 0), config['limits'][key]) + ALLOWANCE[key]
            store.set('complete_config', config)
            store.set('extend_transport_on_resume', False)
        site_map = {site['id']: site for site in sites}
        dependencies = {(r['url'], r['site']): json.loads(r['parent']) for r in db.execute('SELECT * FROM full_dependencies')}
        def excluded(url, site):
            reason = capture_exclusion(url)
            if reason:
                db.execute('INSERT OR IGNORE INTO full_exclusions VALUES (?,?,?)', (site, url, reason))
            return reason
        # Old checkpoints can contain pending catalogs, failed lookups and
        # unavailable files on newly excluded hosts. Preserve saved sources and
        # completed manifests; exclusions must not become retryable failures.
        for query in db.execute('SELECT * FROM full_queries WHERE done=0 OR note IS NOT NULL OR found=0').fetchall():
            if excluded(query['url'], query['site']):
                db.execute('UPDATE full_queries SET done=1,note=NULL WHERE id=?', (query['id'],))
        for record in db.execute("SELECT id,site,url FROM full_records WHERE state='unavailable'").fetchall():
            if reason := excluded(record['url'], record['site']):
                db.execute("UPDATE full_records SET state='excluded',note=? WHERE id=?", (reason, record['id']))
        db.commit()
        def commit_capture(capture, record_id):
            verified_path(root, capture)
            kind = 'archive_path_unavailable'
            try:
                path = archive_path(capture)
                old = db.execute('SELECT capture FROM full_records WHERE archive_path=? AND id!=?', (path, record_id)).fetchone()
                parents = [str(p) for p in PurePosixPath(path).parents if str(p) != '.']
                if not old:
                    old = db.execute(f"SELECT capture FROM full_records WHERE archive_path IN ({','.join('?' for _ in parents)}) LIMIT 1", parents).fetchone()
                if not old:
                    old = db.execute('SELECT capture FROM full_records WHERE archive_path>=? AND archive_path<? LIMIT 1',
                                     (path + '/', path + '0')).fetchone()
                if old:
                    kind = 'archive_path_collision'
                    raise ArchiveLayoutError('Exact sources collide in the archive filename convention; conflicting source retained privately')
            except ArchiveLayoutError as error:
                # The downloaded bytes and exact URL/date receipt remain private.
                # Never overwrite the first source, invent a public filename or
                # let one unrepresentable asset strand the rest of its site.
                record = json.loads(db.execute('SELECT record FROM full_records WHERE id=?', (record_id,)).fetchone()[0])
                record['archive_gap'] = kind
                db.execute("UPDATE full_records SET state='unavailable',record=?,capture=?,note=? WHERE id=?",
                           (json.dumps(record), json.dumps(capture), str(error), record_id))
                db.commit()
                return
            capture = {**capture, 'archive_path': path, **describe_source(root, capture)}
            db.execute("UPDATE full_records SET state='captured',capture=?,archive_path=?,note=NULL WHERE id=?",
                       (json.dumps(capture), path, record_id))
            db.commit()
        for site in sites:
            seeds = base_manifest or retained
            sources = [c for c in seeds['captures'] if c['candidate_id'] == site['id']] if seeds else site['captures']
            for source in sources:
                if not in_capture_window(source['timestamp']) or not (base_manifest or retained and retained.get('capture_policy') == POLICY or allowed(source['url'], site)):
                    continue
                key = record_key(site['id'], source['url'], source['timestamp'])
                if not db.execute('SELECT 1 FROM full_records WHERE id=?', (key,)).fetchone():
                    db.execute('INSERT INTO full_records(id,site,url,timestamp,record) VALUES (?,?,?,?,?)',
                               (key, site['id'], source['url'], source['timestamp'], '{}'))
                    commit_capture({**source, 'candidate_id': site['id']}, key)
            if site['scope_mode'] in ('ezboard', 'sitepowerup'):
                for note in (base_manifest or retained or {}).get('notes', []):
                    if note.get('state') != 'unavailable' and not note.get('board_file'):
                        continue
                    stamp = note.get('stamp') or note.get('timestamp')
                    if not in_capture_window(stamp):
                        raise CrawlError('Saved board gap has an invalid capture date')
                    db.execute('''INSERT OR IGNORE INTO full_records(id,site,url,timestamp,record,state,note)
                        VALUES (?,?,?,?,?,?,?)''', (record_key(site['id'], note['url'], stamp), site['id'], note['url'], stamp,
                        json.dumps({'board_gap': True}), 'pending' if retained else 'unavailable', note.get('note') or note.get('reason')))
                db.commit()
        reconcile_parking_dependencies(root, store, dependencies)
        parked_dependencies = {(r['url'], r['site']) for r in db.execute(
            'SELECT url,site FROM full_exclusions WHERE reason=?', (PARKING_DEPENDENCY,))}
        scan_queue = deque(row['id'] for row in db.execute("""SELECT id FROM full_records WHERE state='captured'
                            AND id NOT IN (SELECT id FROM full_scanned) ORDER BY rowid"""))
        reported_phase, reported_at = None, 0

        def report(phase, url=None, *, force=False):
            nonlocal last_progress, reported_phase, reported_at
            last_progress = phase, url
            if progress:
                instant = monotonic()
                if not force and phase == reported_phase and instant - reported_at < PROGRESS_INTERVAL:
                    return
                summary = {row['state']: (row['files'], row['bytes']) for row in db.execute('SELECT * FROM full_record_counts')}
                counts = {state: value[0] for state, value in summary.items()}
                catalogs = db.execute('SELECT COUNT(*),COALESCE(SUM(done=1),0) FROM full_queries').fetchone()
                size = summary.get('captured', (0, 0))[1]
                last_progress = None
                progress({'phase': phase, 'files': counts.get('captured', 0), 'bytes': size,
                          'versions_found': sum(counts.values()), 'versions_pending': counts.get('pending', 0) + counts.get('retry', 0),
                          'retry_pending': counts.get('retry', 0),
                          'unavailable': counts.get('unavailable', 0),
                          'failed_lookups': db.execute('SELECT COUNT(*) FROM full_queries WHERE note IS NOT NULL').fetchone()[0],
                          'excluded_urls': db.execute('SELECT COUNT(*) FROM full_exclusions').fetchone()[0],
                          'catalogs_total': catalogs[0], 'catalogs_completed': catalogs[1],
                          'catalogs_pending': catalogs[0] - catalogs[1],
                          'urls_checked': counts.get('captured', 0) + counts.get('unavailable', 0) + counts.get('excluded', 0),
                          'sites_total': len(sites), 'sites_done': len(sites) if phase == 'ready_for_review' else 0,
                          'site_url': sites[0]['url'], 'current_url': url, 'capture_window': dict(CAPTURE_WINDOW),
                          'capture_policy': POLICY, 'transport': store.get('wayback_transport', {})})
                last_progress = phase, url
                reported_phase, reported_at = phase, instant
        def acquire(job):
            nonlocal downloader
            # Two streams can write at once. Bound each against its share of
            # current free space above the common reserve.
            headroom = (shutil.disk_usage(directory).free - DISK_RESERVE) // CAPTURE_STREAMS
            if headroom <= 0:
                raise CrawlError('Staging disk is nearly full; free space and resume. Completed files are retained.')
            if downloader is None:
                limits = config['limits']
                args = SimpleNamespace(delay=0, bytes_per_second=0, max_requests=limits['requests'],
                    max_bytes=limits['bytes'], max_seconds=limits['seconds'],
                    max_page_bytes=limits['bytes'])
                downloader = downloader_factory(store, args)
            if job['op'] == 'capture_file':
                job = {**job, 'max_file_bytes': headroom}
            return downloader.call(job)
        def discover_assets():
            while scan_queue:
                row = db.execute("""SELECT id,site,capture FROM full_records WHERE id=? AND state='captured'
                    AND id NOT IN (SELECT id FROM full_scanned)""", (scan_queue.popleft(),)).fetchone()
                if not row:
                    continue
                parent = json.loads(row['capture'])
                parent_key = (original_url(parent['url']), row['site'])
                urls, parked = (set(), False) if parent.get('supporting_source') and parent_key in parked_dependencies else asset_references(root, parent, classify=True)
                evidence = asset_parent(parent)
                for url in sorted(urls):
                    if excluded(url, row['site']):
                        continue
                    if allowed(url, site_map[row['site']]):
                        continue  # the whole-scope inventory already covers this file
                    key = (url, row['site'])
                    if parked:
                        if key not in dependencies:
                            db.execute('INSERT OR IGNORE INTO full_exclusions VALUES (?,?,?)', (row['site'], url, PARKING_DEPENDENCY))
                            parked_dependencies.add(key)
                        continue
                    if key in parked_dependencies:
                        # Later real evidence can restore staged URLs without
                        # discarding existing payloads or their source receipts.
                        db.execute('DELETE FROM full_exclusions WHERE url=? AND site=? AND reason=?', (*key, PARKING_DEPENDENCY))
                        db.execute("""UPDATE full_queries SET done=0 WHERE url=? AND site=? AND match='exact'
                            AND (found=0 OR resume IS NOT NULL)""", key)
                        for old in db.execute("""SELECT id,url,state FROM full_records WHERE site=?
                            AND (note=? OR state='captured' AND json_type(capture,'$.supporting_source') IS NOT NULL)""",
                                              (row['site'], PARKING_DEPENDENCY)).fetchall():
                            if original_url(old['url']) != url:
                                continue
                            if old['state'] == 'captured':
                                db.execute('DELETE FROM full_scanned WHERE id=?', (old['id'],))
                                scan_queue.append(old['id'])
                            else:
                                db.execute("UPDATE full_records SET state='pending',note=NULL WHERE id=?", (old['id'],))
                        db.execute('INSERT OR REPLACE INTO full_dependencies VALUES (?,?,?)', (*key, json.dumps(evidence)))
                        dependencies[key] = evidence
                        parked_dependencies.remove(key)
                    else:
                        db.execute('INSERT OR IGNORE INTO full_dependencies(url,site,parent) VALUES (?,?,?)', (*key, json.dumps(evidence)))
                        dependencies.setdefault(key, evidence)
                    db.execute('INSERT OR IGNORE INTO full_queries(id,site,url,match) VALUES (?,?,?,?)',
                               (digest([row['site'], url]), row['site'], url, 'exact'))
                db.execute('INSERT INTO full_scanned VALUES (?)', (row['id'],))
                db.commit()
        report('preparing')
        # Finish paginated catalogs before downloading. The durable inventory
        # provides an honest total even when acquisition later pauses.
        def catalogs():
            for query in db.execute('SELECT * FROM full_queries WHERE done=0 ORDER BY rowid').fetchall():
                if (query['match'] == 'exact' and (query['url'], query['site']) in parked_dependencies
                        or excluded(query['url'], query['site'])):
                    db.execute('UPDATE full_queries SET done=1,note=NULL WHERE id=?', (query['id'],))
                    db.commit()
                    continue
                resume = query['resume']
                while True:
                    report('checking_wayback', query['url'])
                    try:
                        listing = acquire({'op': 'scope_list', 'url': query['url'], 'match': query['match'],
                                           **CAPTURE_WINDOW, 'resume_key': resume})
                    except CrawlError as error:
                        # An excluded external counter/image is an individual
                        # supporting-file gap, never grounds to abandon the site.
                        # The primary scope inventory and service failures still
                        # pause: they cannot establish complete site coverage.
                        supporting = query['match'] == 'exact' and (query['url'], query['site']) in dependencies
                        state = ('unavailable' if supporting and str(error) == 'Invalid approved capture inventory scope'
                                 else retries.failed(query['id'], error) if supporting else None)
                        if not state:
                            raise
                        db.execute('UPDATE full_queries SET done=?,note=? WHERE id=?', (-1 if state == 'retry' else 1, str(error), query['id']))
                        db.commit()
                        if retries.streak >= 3 and state == 'retry':
                            raise
                        break
                    retries.succeeded()
                    continuation = listing.get('resume_key')
                    if continuation and continuation == resume:
                        raise CrawlError('Wayback repeated its catalog continuation; full coverage remains unresolved')
                    found = 0
                    for record in listing['captures']:
                        if not in_capture_window(record['timestamp']):
                            db.execute('''INSERT OR IGNORE INTO full_records(id,site,url,timestamp,record,state,note)
                                VALUES (?,?,?,?,?,'excluded','Outside the approved 1999–2006 capture window')''',
                                (record_key(query['site'], record['url'], record['timestamp']), query['site'], record['url'],
                                 record['timestamp'], json.dumps(record)))
                            continue
                        dependency = dependencies.get((original_url(record['url']), query['site']))
                        if not allowed(record['url'], site_map[query['site']]) and not (
                                dependency and original_url(record['url']) == query['url']):
                            continue
                        if excluded(record['url'], query['site']):
                            continue
                        if dependency:
                            record = {**record, 'supporting_source': dependency}
                        found += 1
                        db.execute('INSERT OR IGNORE INTO full_records(id,site,url,timestamp,record) VALUES (?,?,?,?,?)',
                                   (record_key(query['site'], record['url'], record['timestamp']), query['site'], record['url'],
                                    record['timestamp'], json.dumps(record)))
                    db.execute('UPDATE full_queries SET resume=?,done=?,found=found+?,note=NULL WHERE id=?', (continuation, not continuation, found, query['id']))
                    db.commit()
                    if not continuation:
                        break
                    resume = continuation
        folder = directory / 'files'
        folder.mkdir(exist_ok=True, mode=0o700)
        while True:
            discover_assets()
            catalogs()
            row = db.execute("SELECT * FROM full_records WHERE state='pending' ORDER BY rowid LIMIT 1").fetchone()
            if not row:
                break
            if reason := excluded(row['url'], row['site']):
                db.execute("UPDATE full_records SET state='excluded',note=? WHERE id=?", (reason, row['id']))
                db.commit()
                continue
            report('downloading', row['url'])
            record = json.loads(row['record'])
            destination = folder / row['id']
            receipt = destination.with_suffix('.json')
            try:
                if receipt.exists():
                    captured = json.loads(receipt.read_text())
                else:
                    captured = acquire({'op': 'capture_file', 'url': row['url'], 'timestamp': row['timestamp'],
                                        **CAPTURE_WINDOW, 'destination': str(destination)})
                    captured.update(path=str(destination.relative_to(root)), candidate_id=row['site'], source='wayback',
                                    cdx_digest=record.get('digest'), cdx_length=record.get('length'),
                                    mimetype=record.get('mimetype'), retrieved_at=now(), site_coverage=POLICY)
                    if record.get('supporting_source'):
                        captured['supporting_source'] = dependencies.get((original_url(row['url']), row['site']), record['supporting_source'])
                    save(receipt, captured)
                if captured['url'] != row['url'] or captured['timestamp'] != row['timestamp']:
                    raise CrawlError('Downloaded file did not retain its exact catalog URL and date')
                if record.get('board_gap') and not verify_board_file(root, captured, site_map[row['site']], retained):
                    db.execute("UPDATE full_records SET state='unavailable',note=? WHERE id=?",
                               ('Returned page does not verify the approved board; saved as a gap.', row['id']))
                    db.commit()
                    continue
                commit_capture(captured, row['id'])
                scan_queue.append(row['id'])
                retries.succeeded()
            except CrawlError as error:
                state = retries.failed(row['id'], error)
                if not state:
                    raise
                db.execute('UPDATE full_records SET state=?,note=? WHERE id=?', (state, str(error), row['id']))
                db.commit()
                if retries.streak >= 3 and state == 'retry':
                    raise
        waiting = db.execute("SELECT note FROM full_records WHERE state='retry' UNION ALL SELECT note FROM full_queries WHERE done=-1 LIMIT 1").fetchone()
        if waiting:
            report('retry_wait')
            raise CrawlError(waiting['note'])
        captures = [json.loads(row[0]) for row in db.execute("SELECT capture FROM full_records WHERE state='captured' ORDER BY rowid")]
        if not captures:
            raise CrawlError('No files could be recovered in the approved scope for 1999–2006. Sources and catalog progress are retained.')
        board_manifest = base_manifest or (retained if any(s['scope_mode'] in ('ezboard', 'sitepowerup') for s in sites) else None)
        notes = [note for note in (board_manifest or {}).get('notes', [])
                 if note.get('state') != 'unavailable' and not note.get('board_file') and 'candidate_id' not in note]
        notes += [{'candidate_id': row['site'], 'url': row['url'], 'timestamp': row['timestamp'], 'note': row['note'],
                   **({'kind': json.loads(row['record'])['archive_gap'], 'retained_source': json.loads(row['capture'])}
                      if json.loads(row['record']).get('archive_gap') and row['capture'] else {}),
                   **({'board_file': True} if json.loads(row['record']).get('board_gap') else {})}
                 for row in db.execute("SELECT site,url,timestamp,record,note,capture FROM full_records WHERE state='unavailable' ORDER BY rowid")]
        notes += [{'candidate_id': row['site'], 'url': row['url'], 'timestamp': row['timestamp'],
                   'kind': 'outside_date_window', 'note': row['note']}
                  for row in db.execute("SELECT site,url,timestamp,note FROM full_records WHERE state='excluded' AND note='Outside the approved 1999–2006 capture window'")]
        failed_queries = [dict(row) for row in db.execute('SELECT url,site,note FROM full_queries WHERE note IS NOT NULL')]
        notes += [{'candidate_id': row['site'], 'url': row['url'], 'note': 'Supporting-file lookup failed: ' + row['note']} for row in failed_queries]
        exclusions = [dict(row) for row in db.execute('SELECT * FROM full_exclusions ORDER BY site,url')]
        notes += [{'candidate_id': row['site'], 'url': row['url'], 'kind': 'excluded', 'note': row['reason']} for row in exclusions]
        missing = [dict(row) for row in db.execute('''SELECT url,site FROM full_queries q WHERE found=0 AND note IS NULL
                    AND NOT EXISTS (SELECT 1 FROM full_exclusions e WHERE e.site=q.site AND e.url=q.url)''')
                   if (row['url'], row['site']) in dependencies]
        notes += [{'candidate_id': row['site'], 'url': row['url'], 'note': 'Referenced supporting file has no successful archived version in 1999–2006.'} for row in missing]
        coverage = {}
        for site in sites:
            excluded_urls = sum(row['site'] == site['id'] for row in exclusions)
            gaps = sum(row['site'] == site['id'] for row in db.execute("SELECT site FROM full_records WHERE state='unavailable'"))
            retry = {'files': gaps, 'lookups': sum(row['site'] == site['id'] for row in missing + failed_queries)}
            gaps += retry['lookups']
            if board_manifest:
                board = board_manifest.get('ezboard') or board_manifest.get('sitepowerup') or {}
                counts = board.get('coverage', {}).get('counts', {})
                gaps += counts.get('excluded', 0)
            coverage[site['id']] = {'state': 'complete_with_gaps' if gaps else 'complete', 'unavailable': gaps, 'retry': retry,
                'excluded_urls': excluded_urls,
                'reason': 'The site inventory and listed versions were processed for 1999–2006. ' +
                          (f'{excluded_urls} URLs were intentionally excluded. ' if excluded_urls else '') +
                          (f'{gaps} file versions or supporting-file lookups remain unavailable; see the URLs, known dates and reasons below.' if gaps else 'Wayback may not have archived every original file.')}
        manifest = {**(board_manifest or {}), 'schema': 1, 'batch_id': batch_id, 'created_at': config['created_at'], 'capture_policy': POLICY,
                    'capture_window': dict(CAPTURE_WINDOW), 'sites': sites, 'captures': captures,
                    'capture_coverage': coverage, 'notes': notes, 'limits': config['limits'],
                    'capture_retry': {'files': db.execute("SELECT COUNT(*) FROM full_records WHERE state='unavailable'").fetchone()[0],
                                      'lookups': len(failed_queries) + len(missing)},
                    'transport': store.get('wayback_transport', {}),
                    'indexing': dict((retained or base_manifest or {}).get('indexing', policy_for_sites(sites))), 'visited': []}
        for platform in ('ezboard', 'sitepowerup'):
            if platform in manifest:
                board = json.loads(json.dumps(manifest[platform]))
                board['coverage']['counts']['unavailable'] = db.execute("SELECT COUNT(*) FROM full_records WHERE state='unavailable' AND json_extract(record,'$.board_gap')=1").fetchone()[0]
                board['coverage']['counts']['captured'] = sum(not c.get('supporting_source') for c in captures)
                manifest[platform] = board
        if retained and (sites[0].get('continued_from', {}).get('published') or retained.get('enrichment_budget_id')):
            manifest['enrichment_budget_id'] = retained.get('enrichment_budget_id', retained['batch_id'])
        check_manifest(root, manifest)
        save(result_path, manifest)
        report('ready_for_review')
        return manifest
    except CrawlError as error:
        if last_progress:
            report(*last_progress, force=True)
        if 'budget' in str(error).lower():
            store.set('extend_transport_on_resume', True)
        raise
    finally:
        if downloader:
            downloader.close()
        store.close()
