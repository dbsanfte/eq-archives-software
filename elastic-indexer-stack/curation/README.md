# Intranet curation and targeted indexing

Production review: **http://192.168.68.53:8090/** on eqvm's existing k3s cluster.
No authentication is required. The service binds only the node's LAN address,
accepts actual TCP peers in `192.168.0.0/16`, ignores forwarded-IP headers and
checks literal Host/same-origin action headers. There is no Service, NodePort or
public Ingress. Do not put a proxy that hides peer addresses in front of it.

The standard [CI/CD workflow](../../.github/workflows/elastic-indexer-stack-cicd.yml)
tests and publishes `dbsanfte/frontend:curation-<full-sha>`, then deploys its
immutable digest with [deploy-curation.sh](../../scripts/deploy-curation.sh).
The same image contains [index_captures.py](../indexer/src/index_captures.py).
Legacy finder/worker/broad reindex Jobs retain their separate lifecycles.

**Pipeline status** is a compact, collapsed disclosure above every stage and site workspace.
Expand it to see workers and recent events. Opening another stage collapses it;
polling preserves an explicitly opened panel. The compact summary keeps worker,
queue and retry counts plus connection health visible, including on phones.
Discovery, Capture and Indexing each show their current phase or waiting reason;
the current stage opens its details by default. In Queue, this includes the active
capture's saved files, listing/download progress, ETA and waiting count. Automatic
discovery shows its qualifying/checked totals, spending, last result and an actual
countdown to the next frontier check or daily/monthly budget reset, outside the disabled
manual Discover pane. Indexing exposes the foreground import it is waiting for and bounded passage maintenance progress.
Recent outcomes come from bounded SQLite metadata reads, independent of paginated
sites and capped operation/batch lists. Polling every five seconds reports lost
updates explicitly, preserves open details and drafts, and never starts paid work.
Automatic polls wait for the previous refresh to finish, including slow responses;
explicit navigation can still supersede it. Coverage checks share one archive-host
snapshot across all Ezboards in a pass, including cached board results.
Portal lists (`compact=1`) read saved SQLite metadata without running archive
maintenance. Counts, filtering and capture order cover the entire backlog, but only
the visible 50 sites get full review records. Each response uses one database read
snapshot so concurrent worker claims cannot break queue sorting. Archive coverage
is still checked by workers, explicit rechecks and action preflights; the original
operator API retains its coverage refresh behavior.

## Continuous automatic mode

**Candidates → Automatic mode → Configure automatic mode** is an explicit opt-in.
It defaults **off**, with proposed **$2/day**, **$500/calendar month**, **Grade 2+** limits and optional
additional grading criteria. Edit the controls and press **Save automatic settings**;
sliders, unsaved drafts, polling and deployment never enable it. Settings persist on
the existing PVC, with revision checks against stale browser tabs. Drafts remain
local to the browser until saved.

Saved automatic mode greys out the entire manual **Discover more sites** pane,
including its minimum-grade slider and advanced controls. Use automatic settings
for that mode; turning it off re-enables the retained manual settings. An unsaved
toggle or daily-budget wait does not change this behavior. Manual URL submissions
remain available when the candidate worker is free.

When enabled, the candidate worker continually starts bounded discovery runs
(50 qualifying sites, one hour and $2 per run). Each graded result is checked for
current source evidence and archive coverage before promotion. Pristine ordinary
suggestions expand to the whole site or shared-host account; board identities keep
their custom scope. Explicit human scope edits are left for manual approval.
Qualifying sites receive a recorded **automatic-policy approval**, enter the
unlimited capture queue with the normal 60-second grace period and Undo, and
proceed through capture, publication and indexing without a second approval.
These are policy-driven approvals, not claims of human validation.

Lower grades move to **Saved for later**, preserving evidence, grading criteria,
score and URL/account identity. They remain excluded from future discovery.
Changing the threshold does not reactivate them. **Restore to Candidates** lets
an operator review and approve a saved site manually. Restore, Undo and manual
scope edits prevent subsequent automatic approval of that entry.

A private SQLite/WAL ledger at `luna-budget/budget.sqlite3` reserves conservative
request costs **before** Luna calls across all three workers and new import Jobs.
Both ceilings cover portal grading and enrichment, including manual requests;
standalone operator commands and the existing broad reindex are outside this mode.
Estimated usage releases excess reservation only when usage is valid. Uncertain
requests retain their reservation, rejected responses/corrections count, and paid
caches never count twice. Accounting uses the UTC day on which a request was
reserved; daily windows reset at **00:00 UTC**, and calendar months at **00:00 UTC
on the first day**. Existing current-month portal ledgers are included when settings
are first saved, and daily-only legacy settings receive the same month-wide migration.
After initialization, settings changes use the authoritative shared ledger instead
of reopening every historical campaign; existing charges and reservations remain.
Enabling or changing limits waits for older paid imports without shared
monthly accounting to finish; those Jobs are never changed. The operator-selected
production pacing is **$20/day, capped at $500/month**, with **$5 lifetime enrichment per site**; deployment preserves saved
settings and never enables automatic mode.

After shared accounting is configured, the header reads the same integer ledger
as budget enforcement in one bounded, read-only snapshot. It includes seeded
legacy costs, corrections and uncertain reservations, including requests whose
operation metadata was lost. It does not rescan every site's database on each
poll. Before configuration, the header retains cached legacy-ledger reporting;
unreadable accounting remains visibly incomplete.

At the cap, paid work saves its position. Discovery resumes under its original
operation limits and deadline when enough funds within both limits are available; an expired
run ends before a fresh bounded run starts, retaining pending source samples.
Captured files and already indexed documents remain available. An import that
needs more funds writes a manifest/Job-bound `waiting_budget` diagnostic
and exits successfully. The controller keeps the site in **Indexing**, waits for
funds, validates the original publication, then creates a **new numbered Job**.
Previous Jobs, manifests, source hashes and paid caches are retained; existing ES
IDs are skipped. Every approved import that outlasts the six-hour Kubernetes Job
deadline continues in a new numbered Job, including older manual approvals. The
original policy and cache identity remain unchanged. Retries do not renew a site
allowance; only an explicit saved per-site limit change authorizes more spending. A saved failure diagnostic
(including enrichment budget or source-validation failure) still requires
attention. Imports already marked failed can be requeued with **Retry indexing**;
subsequent execution timeouts continue automatically. A missing or mismatched
completion diagnostic cannot retire a site. Unfinished, unsuspended archive
reindex and maintenance Jobs take priority over new imports. One import runs
at a time, including any pending or retrying Job with active=0.
Raising the cap can resume work before midnight. If the next single reservation
exceeds the entire daily limit, the displayed required amount must be funded.

New manual and automatic approvals record a $5 cumulative enrichment cap per site,
in addition to both shared limits. The saved **Lifetime enrichment limit per site**
setting also governs older approvals without rewriting their immutable manifests.
Changing this setting requires older paid import Jobs without per-site accounting
to finish first; broad reindex Jobs remain untouched. Settled charges, uncertain
reservations and corrections count across every date, Job, retry and UTC reset.
Exhausting a site cap requires operator attention; calendar resets cannot renew it.
Failed-file retries retain the original site's policy and enrichment budget/cache.
Turning automatic mode off stops new automatic discovery and approvals; already
approved captures and imports continue under both configured limits. Turning
it back on resumes retained automatic work. Approved captures retry temporary
Wayback failures and worker interruptions independently of this discovery setting.
Retries join the same ranked queue after 5 minutes, then 15 minutes, then hourly for
continued site-wide failures. Saved files, approvals and cumulative usage remain.
Other sites run during each wait; no failed site holds a worker queue. Unknown/integrity failures require an explicit correction. Publication transport
failures recover automatically under the rules below.
Exhausted discovery links are rechecked after five minutes, without
regrading remembered sites or opening additional Wayback connections.

Production discovery scans beyond the initial seed list. A durable Git-tree cursor
for each archive host rotates through known sites, starting with the curated seeds
and preferring early captures and link/index pages within each host. Previously
scanned pages do not consume the next page allowance. Each slice limits directory
entries, metadata bytes/time, source bytes and probes; it reads local Git objects
without fetching or walking the checkout. The legacy 200,000-file inventory cap
does not truncate this frontier. Cursors live in the main SQLite database, so a new
campaign or an older resumed run cannot rewind them.

An empty slice continues at the next position under the run's original hour and
Luna budget. Pipeline activity shows cumulative pages read, hosts visited, the
current host and unavailable sources. Missing or oversized sources advance the
cursor while other sites continue. A completed pass containing gaps is retried
after 24 hours; changed host trees restart immediately and reuse verified scans.
If only unavailable local sources remain, the result says so instead of claiming
the archive has no more links. The five-minute scheduler can still pick up new
staged links. Source scanning itself does not call Luna.

The deployed partial archive checkout supplies HEAD and website identities. Its
missing contents can be read from the already populated reindex object cache,
mounted read-only at `/archive-source-objects` via `ARCHIVE_OBJECT_DIRECTORIES`.
Only Git's content-addressed objects are exposed: the reindex checkout/configuration
and Jobs are neither loaded nor modified. This optional setting accepts absolute,
colon-separated local object directories; absent objects never trigger a fetch.
Keep the configured host directory available (see `k8s/curation.yaml`), or configure
another local object cache before removing it after reindexing. Adding a cache
reopens source passes with gaps immediately, retaining successful scan evidence.

## Curation flow

Use the light/dark toggle in the header to change the entire portal, including
source readers and dialogs. It initially follows the device's appearance and
remembers an explicit choice in this browser across visits.

The header links to the software repository and the exact deployed commit on
GitHub. The shortened revision comes from the current service's queue metadata;
development/unknown revisions do not create a misleading commit link. These are
external navigation links, with no workflow action or paid work on refresh.

1. Review Luna's grade, reason, verbatim evidence and complete extracted source.
   Archived scripts, HTML and images never execute in this screen.
2. Choose scope and **Approve site for capture**. This authorizes capture, publication
   and AI-enriched indexing, with a $2 enrichment cap per manually approved site. It queues the site,
   removes it from **Candidates**, and moves it into **Capture queue**.
   The screen returns to the Candidates list with its search and position retained,
   without a capture approval popup. **Undo approval** lives directly on each
   **Capture queue** entry and in its workspace.
   The queue has no item-count cap; its 50-row pages are pagination, not a limit.
   New approvals have a 60-second grace period. **Undo approval** returns the
   site to Candidates and retains its sources and grade. Undo remains available
   until the worker atomically claims the site, even after the grace period.
   Deep links default to their containing
   directory and descendants; extensionless paths use that directory itself.
   **Linked page only** and **Whole site / shared account** are alternatives.
   **Custom folder and below** accepts an absolute URL folder path such as
   `/eq/research/`, with the host supplied by the candidate. Save the path before
   approving. It may select a different folder from the sampled page; reviewed
   links seed the traversal, and only in-scope pages enter the downloaded batch.
   Shared hosts retain their account boundaries. A scope change clears an
   earlier approval and changes its manifest hash.
   Unidentified shared-host accounts remain exact-page scopes, including roots.
3. The worker ranks eligible approvals each time it claims a site. Forums, news and
   aggregators, item databases and bestiaries come first. Archived sample titles
   identify item databases and bestiaries that have a broader saved grade category.
   Within each tier, larger estimated page counts come first, then sites sampled
   in 1999–2001, then earlier approvals. While a download runs, new approvals and
   updated estimates can change which site is next. Only one site is claimed at a time, keeping later
   sites in Queue and available to Undo. The explicit operator batch API still
   accepts up to five sites; existing claimed batches keep their saved work.
   Background Wayback checks count distinct readable URLs in the approved scope
   during 1999–2006. Each turn requests up to 1,000 collapsed catalog rows. Fresh
   scopes alternate with saved catalog continuations within each priority tier.
   Counts are estimates, especially for partial catalogs and
   boards with known forums on one server. The dispatcher uses available evidence
   immediately and keeps unmeasured sites eligible. Checks use no Luna calls.
   Existing approvals receive a one-time grace period on migration;
   restarting does not reset it. Temporary capture failures remain in **Capturing**,
   showing their error, saved progress and the next automatic retry time. The next
   queued site can start immediately. **Retry now** rejoins the ranked queue immediately;
   **Pause retries** and cancelling a queued resume prevent automatic restart until
   you explicitly resume. Approval, scope, integrity and unknown failures still
   require correction, rather than silently changing the approved capture. A preflight failure stays
   in Queue with **Capture needs attention** and Undo; other entries pass it. Undo
   the failed approval to review and approve it again. Items move into **Capturing** when claimed.
   **Resume capture** moves a paused capture back to **Capture queue**, including
   while another capture is running or automatic mode is enabled. It joins the
   same ranked queue as fresh approvals without a new grace period, and retains the original
   operation, batch, files, scope and cumulative budgets. **Cancel queued resume**
   returns it to its paused state until the worker claims it; it does not revoke the
   original capture approval. Legacy multi-site batches resume together. Queueing,
   cancellation and worker claims share an atomic lock and survive restarts.
   The worker inventories the entire approved scope through paginated Wayback
   CDX listings, then downloads every listed successful file version. It includes
   orphan pages, images, CSS, scripts and downloads, using the pinned downloader
   with a serial persistent client. Supporting files referenced by HTML/CSS are
   checked at their exact URLs, including on external asset hosts.
   Unrecoverable file responses (including HTTP 403/404/410) become visible
   coverage gaps while the rest continues, including on Ezboard and SitePowerUp.
   Temporary replay failures and exact supporting-file lookup failures are deferred
   while other URLs run, with at most three durable attempts across worker turns.
   Each attempt retains the downloader’s bounded connection/status retries. After
   the third failed attempt the URL becomes a gap; saved files proceed to indexing
   automatically. Three consecutive temporary failures yield the worker to other
   sites. Rate limits and primary scope inventory failures retry periodically
   without treating an incomplete inventory as complete. Transport/storage limits
   and source/approval problems retain their safeguards.
4. Completed captures move directly into **Indexing**. There is no second approval.
   The indexing worker verifies the saved manifest, complete file set, archive
   coverage and original capture approval before queuing publication once.
   **Preparing automatic indexing** shows this preflight. Failures stay visible
   on the site as **Indexing preparation paused**, with an explicit retry after
   the underlying issue is corrected; polling never retries failed preparation.
   Browse all captured pages, dated Wayback links and supporting files from this
   workspace, including complete extracted source and multiple dated versions.
   Publication and indexing have an independent worker. They continue during a
   long capture, and a slow archive commit or waiting import cannot hold up
   downloads. Each worker processes its own durable queue serially; capture,
   discovery and evidence checks still share one persistent Wayback client at a time.
   Publication makes one fast-forward archive commit per site, including
   `crawl-manifests/<batch-id>.json`. Import waits only for another unfinished,
   unsuspended foreground capture import in `eqarchives-es`, including pending or
   retrying Jobs with `active=0`. The controller cannot patch, suspend or delete Jobs.
   AI enrichment uses Luna by default, within both shared limits and the saved
   cumulative per-site ceiling (new approvals record $5).
   Indexed sites retire to **History** automatically.

Completed ordinary sites and boards with gaps offer **Retry failed files** in Indexing or
History after publication (also on a first capture's failed preparation). This
queues only missing versions/lookups, retains successful files, and supports
**Undo file retry** until acquisition starts. Retries copy private SQLite catalog
metadata and retain cumulative transport usage. Board retries request only missing
exact URL/date versions and revalidate board ownership before saving them. The resulting manifest publishes
and indexes automatically; prior manifests, publications and Jobs stay immutable.
A retry of published files inherits its original site's enrichment ledger and
cached responses, so it cannot renew the cumulative site allowance or change the original policy. Existing document IDs are skipped
without paid calls. Pending imports remain serial behind existing Jobs. An older
import finishing cannot retire a site with newer acquisition still in progress.

Confirmation and error messages have a **×** close button. Closing a message
only hides it; it does not undo the decision or submit another request. Undo
remains a separate action, and polling does not reopen a closed message.

The portal has four active stages: **Candidates**, **Capture queue**, **Capturing**,
and **Indexing**. Each candidate belongs to exactly one stage,
using its durable review status where available. Indexed sites retire automatically
to **History** and leave every active count; declined, dismissed, already archived,
and duplicate sites also stay in History. Deferred candidates are in **Saved for
later**. These two secondary lists are available from More. Restoring a deferred
or dismissed candidate returns it to Candidates without approving or starting work.
The minimum-grade slider under Discover more sites defaults to **2** and remembers
your choice in this browser. Grades sort highest first before pagination; lower
grades remain available by lowering the slider. **Needs grading** opens sites
without readable samples or a validated grade. Stage searches, grade filters and
50-row pagination do not cap the approval queue. Stage counts include hidden rows.
The operator API remains unfiltered unless `min_grade=0..3` or `needs_grade=1` is
supplied to `GET /api/queue?filter=candidates`.

Legacy Review bookmarks open Indexing. Previously declined sites remain in
History; **Resume automatic indexing** explicitly returns one to preparation.
Existing operator site-decision and bulk-review APIs remain compatible, but the
portal has no Review tab or second approval controls.

**Dismiss all candidates** confirms the full remaining count, including sites hidden
by grade/search filters and other pages, then moves those sites to History. It
does not affect any other stage or start work. The confirmation offers **Undo
dismiss all**. Both actions are atomic and reject a changed review snapshot;
individual History restores remain available if a later decision prevents bulk Undo.

On phones, bottom navigation opens compact stage lists. A site opens a focused
workspace showing its evidence/scope, queue position, capture progress, captured
subset, or publication/indexing status as appropriate. Capture approval returns to
Candidates; completed captures advance to Indexing automatically. Undo
remains available until the atomic worker claim. A failed action cannot advance
the site or return to the list. Background updates refresh counts
without navigating away from another selected site. Next site and the stage list
support reviewing multiple sites. Scope edits require Save before approval.

Candidates also support decisions directly in the list: swipe right on a phone to
approve the saved capture scope, or left to dismiss to History. The direction and
release threshold are shown while dragging. Vertical scrolling, short/reversed
swipes and cancelled touches make no decision. Each card shows its saved scope and
has equivalent Approve capture/Dismiss buttons for keyboard and pointer use.
Coverage, grading, source identity and unsaved-scope checks still apply. Confirmed
decisions remove the card while keeping Candidates open. Capture approval has no
popup; Undo stays on the Queue entry until capture starts, even beyond 60 seconds.
Dismissal retains its Undo confirmation. Tapping the card still opens its
evidence and scope workspace. Polling cancels an outdated gesture before it can
submit a stale decision.

**Advanced · Luna grading criteria** under Discover more sites adds an optional
content focus, such as “Cleric class sites and healing guides” or “guild communities.”
It applies to new discovery runs and **Add & grade site**, and is retained in this
browser. Blank uses the original general EQ grading. Scores remain 0–3; a high
score requires both EQ relevance and a match to the requested focus, using only
the supplied source evidence. The minimum-grade filter applies to that score.
Criteria do not alter crawling scope, dates, discovery limits or indexing enrichment.

Each run saves its criteria; paused runs resume with those criteria and their
original deadline and budget, regardless of later edits to Advanced. Repeated
manual submissions reuse the existing site/check without changing its criteria
or decision. A candidate workspace shows **Graded for** and its own Advanced
control to explicitly **Regrade with these criteria**. One-site regrades reuse the
same operation and original total budget (at most $2, including all earlier
attempts); they never replenish it. Criteria are limited to 1,000 characters and
become part of the prompt/source signature. Paid responses, including invalid
responses, and earlier valid assessments are cached by that signature. Switching
back to cached criteria reuses the assessment without another API request.
Approval waits while the site's grading check runs. Source changes and concurrent
human decisions still reject stale results. Editing criteria or polling starts
no paid work; custom criteria affect only an explicitly requested grade.

The upper-right Luna counter shows estimated USD spend today and this month using
UTC calendar boundaries. Expand it for the scope of accounting and unresolved
request reservations. Totals include the seeded pilot, every initialized discovery
or manual grading run, and all site enrichment attempts, including rejected and
corrected responses. Received usage counts once; cached responses and Job retries
add no cost unless they make a new paid request. Requests with no recorded usage
retain their conservative reservation separately, rather than being reported as
known spend. These are this portal's usage estimates, not an account billing total.
The display refreshes with status polling, with up to ten seconds of accounting
cache. Only shallow staging ledger directories and read-only SQLite metadata are
read; archive Git and source files are untouched. An unreadable ledger or a bounded
read timeout displays incomplete totals instead of a misleading zero.

The captured-page browser and complete document reader are separate mobile screens
with normal vertical scrolling. The searchable page list preserves its position
when returning from a document. The reader has dated Wayback links, capture-version
selection and thumb-reachable Previous/Pages/Next controls. On desktop, labeled
page/document panels appear side by side with independent scroll controls. Whole-site
approval appears on the site's decision screen, outside the reader. URL navigation
retains the stage, site, selected page and version across reloads; browser Back,
status polling and manual refresh preserve page filters, scope drafts and reading
positions. Sources are plain extracted text; archived HTML/scripts/images never run.

Capture cards and workspaces refresh every five seconds with the current phase,
saved files, current URL and time since the last worker update. Archive searches
show checked/remaining listings, including Ezboard board/forum and date-range
context. While listing, the bar measures listings, not completion of the site;
two saved files cannot misleadingly show the entire capture as 100% complete.
Downloads show remaining captures, processed/known totals and a running ETA;
byte and record counts are available in the workspace. Totals can grow as catalogs
and supporting files are discovered; unknown totals stay indeterminate. Finish
time remains unknown during listing. Download estimates are explicitly labeled
**ETA for listed captures**, since undiscovered files and remaining catalogs can
extend the site's finish time. ETA uses up to 30 recent progress samples from
the current attempt, excluding reused sources and paused time. A slow replay cannot
make the countdown claim completion. Counts persist across reloads and pauses;
resume recalculates the estimate. A minute without an update is visible, without
mistaking a pending or retrying Wayback request for a failed capture. The active
worker's progress stays visible independently of the recent-operations list cap.
Multi-site operations are labeled as batch
progress with the current site named. Capture errors stay in Capturing
with an explicit Resume; queued sites explain why they wait. Indexing separates
publication, waiting for existing Jobs, and AI enrichment/import, with no invented
percentage. Publication and indexing failures remain in Indexing with a contextual
Retry action. Technical Job details expand separately and remain open across polls.
Discover & grade is a primary action at the top of Candidates, with the explicit
50-site target, one-hour deadline and $2 total run limit beside it. A visible
explanation names any discovery or evidence check occupying the candidate worker;
capture, publication and indexing do not block it. Polling makes the button available
when that work finishes, without starting a run. Paused discovery can be resumed
there within its original limits, deadline and budget. Candidates polls every five
seconds while visible: completed site checks appear immediately, with a progress
bar, qualified/checked counts, current phase, remaining time, estimated usage and
reserved spending. Changing the grade slider filters the view; it does not change
the saved grade target of an active run. More contains recent operations,
capture limits and secondary history views. Paid scheduling requires explicit automatic-mode opt-in.

Add a site, also in Candidates, accepts an original HTTP(S) URL or a Wayback
replay/calendar link. Bare addresses use HTTP; original protocol, path case,
escaping and query order are preserved. Wayback links identify the original page,
with the submitted link retained as provenance; sampling still prefers 1999–2001,
then 2002–2006. Submitting explicitly permits checking **one site, up to $2**.
The candidate worker checks archive/account coverage, takes the usual bounded samples
and runs the normal Luna grader. It does not spider out to other sites. Results
join Candidates with the ordinary evidence, sources, grade and capture-scope
review. Missing sources or invalid grades remain unapproved.

An existing ungraded candidate has **Find samples & grade** or **Grade source
evidence** on its card and workspace. This explicitly checks one site with a
maximum $2 Luna budget, rechecks coverage before spending, and uses existing
hash-verified source files when present. Otherwise it requests exact Wayback
samples through the same serial, persistent downloader and date tiers. Sampling
failures and unresolved URL identity are shown directly, instead of the generic
"graded source evidence required" message. The card shows queued/coverage/sampling/
grading progress. **Retry evidence & grading** resumes that operation's original
Luna and Wayback budgets and reuses a saved valid grade. In manual mode it never auto-approves
capture. Concurrent human decisions or changed source manifests prevent a stale
result from replacing the current candidate.

`POST /api/check-candidate` requires `id`, `manifest_sha256` and an explicit
`max_usd` up to 2. It returns the new or reused operation ID and original cap.
Private run ledgers retain evidence and spending across interruption; saved sources
are hardlinked rather than copied. Completed grades appear in Graded sites when
they meet the selected minimum. No paid check starts from a filter change or poll.

`POST /api/submit-site` requires `{"url":"https://example.org/eq/","max_usd":2}`.
It returns an operation ID, or the existing candidate ID for that website/account.
Repeated pending submissions reuse the same operation and its original budget;
existing decisions and captured sources are preserved. Already archived sites
retire to History without sampling or paid grading. Unverified coverage pauses
the operation before acquisition or spending, with explicit Resume site check in
Candidates. The form preserves edits while polling or submitting; completed checks
link to their site. The action never approves capture, publication or indexing.

Typed candidate transitions remain centralized in
`scripts/archive-crawler/capture_flow.py`; queue claiming and Undo use the same
SQLite write lock. `portal.py` projects those states and site review status into
exclusive presentation stages without replaying approved work or moving sources.
The stage API reads all review status metadata, independently of the recent-batch
list limit. `GET /api/candidate?id=…` returns the selected site's review, capture
operation and queue context, even when it is outside the current list page.
Legacy queue filters remain available to existing operator clients.

Capture batches are acquisition records. Each completed site receives an
independent site manifest referencing the existing staged files, so each site or
shared-host account has its own publication, indexing progress and enrichment budget. Existing
unapproved mixed batches are split idempotently on startup, without copying or
downloading files. Original capture manifests and hashes remain as provenance.
Previously approved publication/import records retain their original identities.
The legacy file-subset API remains available for single-site operator requests;
automatic publication always includes the complete captured site.

Newly claimed captures use [complete-files-v1](full_capture.py). Ordinary site,
account and directory scopes use 200-row, uncollapsed CDX **prefix** inventories;
exact-page scopes use exact listings. Every successful (HTTP 200) file type is
eligible, including files with no surviving HTML link. HTTP/HTTPS and www/bare
aliases retain their exact source identities while sharing the approved path or
account boundary. External supporting files require verified HTML/CSS references;
their exact URLs are inventoried without crawling the surrounding external site.
The custom board engines verify discussion ownership before collecting linked
supporting files. Hostnames starting with `ad.` or `ads.` are intentionally
excluded before supporting-file lookups or downloads, case-insensitively and
independently of scheme/port. The filter also applies to pending/failed work when
an existing capture resumes. Exclusions appear in progress and coverage notes,
separately from retryable failures. Saved files and completed review manifests
are preserved. Names such as `adventure.example` and paths such as `/ads/` remain
eligible; discovery and manual submissions also skip advertising subdomains.
Captured domain-parking pages remain in the archive. Their external assets are
skipped when the saved markup proves a parking template and no other verified
source requires the file. In-scope inventories and assets shared with historical
site pages remain eligible. File checkpoints are saved individually, with progress
updates at phase changes and up to once every three seconds within a phase.
Malformed embedded URLs are ignored individually. Binary downloads with a
misleading text content type use a file view and keep the original bytes.
All available dated versions in inclusive UTC **1999-01-01
through 2006-12-31** are requested, including identical-content versions and
previously sampled URLs. Actual replays must match the requested URL and date;
a nearest-date replacement is reported as a coverage gap, never relabelled.

The new ordinary capture path has no page/file-count cutoff. SQLite checkpoints
each catalog page and file, and binary downloads and publication hashes stream
from disk. Its cumulative transport allowance is 100,000 requests, 50 GiB and
seven days of active acquisition, with no fixed request delay or bandwidth cap
and bounded 422/429/server backoff. A 256 MiB free-space reserve and
per-request disk-space checks protect staging. Limits or transport failures keep
the site paused in **Capturing**, never move an unfinished inventory into Indexing.
Explicit **Resume** extends an exhausted transport allowance while retaining
all consumed requests/bytes/time and completed checkpoints. It cannot renew a
Luna/discovery budget. Board catalog/file safety ceilings are 10 million/1 million
records for new portal work and can extend on explicit resume; board source
ownership parsing is bounded to 32 MiB per HTML page.

Automatic indexing preparation begins only after every catalog and pending version
has been checked.
Missing or substituted replays and supporting URLs with no captures remain
visible as dated coverage gaps. This describes what Wayback makes available,
not proof that it archived every original file. Images, CSS, scripts, archives
and other assets have a separate **Supporting files** browser and an original
file download; nothing from the archived site executes in the portal. File lists
paginate at 100 URLs. Polling uses compact batch metadata and reuses the selected
manifest by hash. Publication preserves the complete file set in one site commit;
HTML/plain-text pages (up to 32 MiB with nonempty text) receive default AI enrichment
and indexing, while supporting/binary files remain preserved without Luna calls.

Existing claimed captures and publication/indexing manifests retain their saved
policy. Incomplete ordinary-site legacy captures in Indexing offer **Regenerate full capture**:
they return to the unlimited capture queue with the same approved scope and a
60-second grace period. **Undo regeneration** restores the original capture status until
the worker actually claims it. Each site gets an independent `complete-files-v1`
acquisition, reusing source-verified files and carrying the original cumulative
transport usage. The original manifest remains immutable; no sources are copied,
and a fresh full-scope CDX inventory is required even when the legacy traversal
claimed completion. This also repairs two-sample sites from older mixed batches,
whose earlier sites could consume the shared 100-file allowance. Individual,
bulk and legacy-API indexing approvals reject these incomplete legacy captures.
Automatic indexing preparation resumes after full acquisition completes.
`POST /api/prepare-indexing` retries a failed preparation with the exact site
`id` and `manifest_sha256`; it cannot retry a running/published or changed site.
The source/hash-bound `POST /api/continue-capture` takes the review `id` and
`manifest_sha256`; polling and deployment never queue regeneration automatically.

Compact portal reads use covering SQLite indexes for candidate and batch metadata,
keeping discovery evidence and capture manifests outside list polls. A bounded
65,536-entry cache reuses unchanged row decoding and manifest hashes; its key
contains every saved metadata field from the request's read snapshot. Stage and
worker decoration is recomputed in that snapshot, and visible source workspaces
use fresh records. Discovery duplicate checks read URLs instead of full candidate
rows and compute the incoming site identity once. Approval and publication still
perform their normal scope, source and archive-coverage checks.

Already claimed legacy HTML traversal keeps its old 20-URL,
100-file, 1-MiB response, 64-MiB/500-request/30-minute bounds and explicit subset
notes. Discovery sampling is still small and prefers 1999–2001 evidence; this
preference never truncates a newly approved site's date range.

If an entry URL has no successful HTML records, sampling inspects a bounded
redirect/error catalog. An archived redirect can provide evidence only after
its same-scope/account destination and redirect chain are verified. The destination
is independently listed and sampled, retaining its actual URL/date and the
entry-point provenance. For example, `www.solusekro.com/` redirects to `/eq/`;
its 2000/2001 destination captures are valid evidence. A Wayback calendar containing
redirects or HTTP errors is no longer described as having no captures. A redirect
outside the saved scope has a visible scope-edit/retry action. Retry uses the
current scope with the original operation, source caches and budgets.

## Archive convention and source fidelity

Files match the existing Linux downloader's all-timestamps convention:

```text
websites/guild.example/20000101000000/index.html
websites/guild.example/20000201000000/eq/news.html
websites/guild.example/20000301000000/forum.php?board=1&start=2
websites/guild.example/20000401000000/eq/index.html
```

The last path represents an extensionless/directory `/eq` capture. Filenames
use upstream CGI decoding, including `+` and percent decoding. The manifest
preserves the exact original URL, actual timestamp, raw SHA-256 and staging
location. Repeated path separators collapse exactly as they do on Linux, including
`http://` inside decoded query filenames. Older approved manifests retain their
original spelling and hash; publication and document IDs use the canonical Linux
path. Canonically equal destinations and file/directory collisions are rejected
before publication. Spidered filename collisions are excluded with review notes. Unsafe
names, conflicting initial samples and existing different archive bytes pause
publication. Do not rename files to
hashes or silently overwrite a legacy capture. Indexed URLs come from the
manifest instead of guessing protocol/path/query identity from filenames.

The initial pilot seeds 50 candidates, 35 judgments and 64 listed captures once,
preserving raw bytes and grading signatures. No decisions are automatically
approved. **Discover & grade** explicitly starts another run, targeting 50 **new
sites at or above the selected minimum grade** (default 2). Low grades, unavailable
samples and duplicates do not consume target slots. The worker replenishes its
shortlist from cached links and newly graded sources until it reaches the target,
one hour from its first claim, or the **$2 total run cap**. Reservations can stop
the next request before actual estimated charges reach $2. Exhausted links are a
visible completion reason; transport/authentication failures pause explicitly.
Original deadlines survive restarts and resume, including downtime. Sites already
found count toward the target even if reviewed while discovery continues. Old
operations without the fill policy keep their fixed original shortlist.
Wayback keeps one serial persistent downloader, no fixed request delay or
bandwidth cap, 1 MiB responses, and cumulative ceilings of 1,200 requests/128 MiB within the
remaining hour. Seed/staging source reads retain their existing 66-read/16 MiB
limits, with cached local inventories and links reused across runs.
Each requested run owns its own durable cap. Automatic mode can schedule these
runs only after explicit opt-in; deployment does not enable it. Reservations precede calls and survive ambiguous
failures. Valid unchanged judgments are reused on resume; unverifiable or
oversized sources remain unjudged. Model judgments are not human validation.

Discovery reuses cached local Git trees/link evidence, scans bounded verified
staging sources with grades 2–3 for outward links, and excludes known site/account
scopes. It probes selected local blobs through a remote-free reader without
implicit fetches. It never clones, pulls, enumerates a disk checkout or commits
either archive checkout.

Website/account duplicate checks use the Git host list and targeted tree
metadata independently of the capped page inventory. Known ordinary hosts are
excluded even when their linked page is absent or unenumerated. Shared hosts
are checked by account, preserving unrelated accounts. Discovery treats `www`,
protocol and default-port variants as site aliases, including archive folders
ending in `:80`, `:443`, `_80` or `_443`. Nondefault ports remain distinct. Source
URLs, capture identity and published paths remain exact. No page blobs or checkout walks are needed.

The queue rechecks old candidates, retains their sources/judgments/decision
history and moves confirmed duplicates to **already archived**. They remain
visible under **History** but cannot be approved, captured or published.
Unverified account coverage also blocks approval. **Recheck archive coverage**
continues from the saved metadata position with fresh bounded probes. Checks use
at most 4,096 new trees per candidate, 16,384 cached trees and 32 MiB/15 seconds per
audit; unavailable partial-clone metadata is never fetched automatically. Approval,
capture execution and publication all enforce these checks.
Large shared-host timestamp trees use that same cumulative byte budget; there is
no smaller per-tree limit that can permanently stall a recheck. Partial results
report why the check stopped and how many snapshots were checked on the current
host. **Continue coverage check** resumes a bounded scan; missing local metadata
or a tree larger than the total budget is shown as requiring operator attention.
The API returns the resulting state and coverage evidence, and the UI explicitly
keeps approval blocked for incomplete checks. A completed site/account check takes
precedence over the original capped page inventory. Confirmed duplicates move to
History with a link to the existing archive path.

## Publication, indexing and secrets

`ARCHIVE_PUBLISH_SSH_KEY` is an Actions secret containing a dedicated write deploy
key scoped to `dbsanfte/eq-archives`. [github-known-hosts](github-known-hosts) pins
GitHub's Ed25519 host key. The publisher owns a separate bare treeless repository
on the PVC, explicitly fetches only needed ancestor objects through a remote-free
reader, disables automatic maintenance and never creates a worktree/index or
forces a push. Tests inspect its packs to ensure unrelated blobs and subtrees
are not downloaded. Retries verify the remote
marker and source blob IDs. A recovered commit denotes a verified snapshot
containing the batch and may be newer than its original publication commit.

`ARCHIVE_CRAWLER_OPENAI_API_KEY` is the separate paid Actions key. Both are
projected into `eqarchives-curation-secrets`; neither reaches the browser or
image. Import receives only the paid `luna_api_key` item, never the publication
key. Indexing and summary embeddings use the CUDA service
`cuda-batch-inference:8080`; Vulkan serves live search and MCP query embeddings. Imports use
the existing Nomic key and a separate ES
user/role `eqarchives-capture-import`, restricted to `read` and `create_doc` on
`eq-archive`, from `eqarchives-capture-indexer-secrets`. The trusted deployment
runner reads the existing elastic password through stdin to provision this
account and four additive provenance keyword mappings. It does not change
existing accounts or Jobs. Secret apply uses a private pipe/server-side apply,
with no secret-bearing files or last-applied annotations.

Imports and policy maintenance send eight embedding inputs per HTTP request with
four requests in flight (`EMBEDDING_BATCH_SIZE=8`, `EMBEDDING_BATCH_CONCURRENCY=4`).
The bounds are 1–32 inputs and 1–4 requests. Body and summary inputs are batched
together, using base64 vectors with exact index/model/finite-value validation.
Only inference runs concurrently: paid enrichment, SQLite state, checkpoint
ownership and ES writes retain their existing ordering. A failed request drains
its siblings before the document can fail; incomplete vectors never reach ES.
The runtime image pin is part of the shared cache identity. Active old Jobs keep
their original endpoint; only newly created Jobs use the additive CUDA batch route.

The controller disables automatic service-account mounting and explicitly
projects its rotating token, CA and namespace into `/run/kubernetes`. This stays
beside the read-only `/run/secrets` credential volume: `/var/run` aliases `/run`,
so mounting a token beneath `/var/run/secrets` would prevent container startup.
Import Jobs have no Kubernetes service-account token. CI checks the configured
token location and starts the built container with both read-only volumes.

Import verifies the entire manifest/file set before any ES requests. It reuses
the website Markdown extractor and checksum-pinned Gemma tokenizer, embeds
complete source with Gemma's title/context document prefix, at most 480 tokens including
prefix/special tokens and roughly 48 tokens overlap, and requires finite,
nonzero 768-dimensional vectors. IDs are exact `websites/...` paths. Existing
IDs/concurrent create conflicts are skipped, preserving enrichment, OCR and
provenance. By default, each new document also receives source-bound Luna
summary, content flavour, tags and supported date estimates using the existing
archive text prompts/schema enums. It stores the actual model and enrichment
signature, and embeds its short summary with Gemma. The complete original body
is retained separately; model estimates never replace capture dates. Date
extraction receives no synthetic capture header and requires source evidence.
New Luna requests also receive up to 24,000 UTF-8 bytes from the existing search
passage view. The model uses those passages to distinguish authored articles,
discussions, rosters and reference pages from directories and navigation. It
returns up to six free-form topics and twelve typed entities. Each indexed label
requires the label and its quoted excerpt to occur in the supplied passages.
Common zone aliases such as ToV resolve to the same canonical facet value.
Directories, navigation and off-topic pages contribute no topics or entities.
Evidence excerpts and the passage-view digest stay in the private enrichment
receipt. The browser and MCP expose the resulting labels as exact filters.
Existing records and already-paid responses are reused, and search keeps its
existing ranking policy. Unsupported labels are dropped individually.
Evidence matching allows only whitespace changes (wrapped lines and NBSPs),
then retains the original verbatim excerpt. Serialized enrichment requests up to
2,000,000 bytes can use the complete source. Above 900,000 bytes, count the full
model input (including prompt and schema) and require it to fit within Luna's
1,050,000-token context alongside the requested output. Use the measured count
to reserve spend at the long-context rate. Sources that exceed either bound or
cannot be counted stay pending with their original text intact.
Date prompts require one contiguous excerpt: a table's date cell must not be
joined to its column heading. A summary up to 16 characters over its applicable
limit can be shortened at a sentence boundary if at least three quarters of
the limit remains. Retries can recover such summaries from the original cached
response. A received response that fails field, completeness
or source validation gets at most two correction requests with the complete
source and specific validation failure. Overlong summaries that require a
correction get a shorter target with room below the enforced limit. Corrections
pass the same strict validator. Evidence validation still requires a source excerpt.
An explicit model refusal remains pending without correction requests.
Enrichment requests and corrections allow 32,768 output tokens, including
reasoning; discovery grading retains its separate limit. Reservations include
the full configured allowance before sending, with verified actual usage settling
the charge afterward. Valid cached 4,096-token results and their corrections are
reused with their original source/request identities.

Every new manual or automatic approval records a cumulative $5 enrichment cap.
The saved shared per-site ceiling takes precedence for legacy approvals too,
while retaining their original manifests and cumulative accounting.
Reservations use conservative long-context rates and precede calls. Once usage
is verified, its actual cost replaces that request's reservation for admission;
received responses without usage and ambiguous failures retain their full
reservations. Rejected responses and corrections count too. Discovery uses the
same settled-cost-plus-unresolved-reservations rule for its original run cap,
and displays those two amounts separately rather than double-counting them.
Paid responses, including rejected evidence, are
cached by source/prompt/model signature in a writable `enrichment/` subdirectory
on the PVC. Existing results from the previous prompt remain reusable. Corrections
have separate numbered cache entries linked to their original response, retaining
all rejected evidence and the final matched verbatim excerpts. Extracted dates
are stable unique ISO calendar days; multiple posts or news items on one day may
retain different supporting excerpts. Duplicate days/identical quotes normalize
without discarding distinct proof, and every day still requires a matched source
excerpt. Unsupported or invalid optional date claims and unmatched evidence are
omitted; an unsupported guessed date becomes null, never a capture timestamp.
The summary, classification, tags and complete source remain intact. A versioned
private validation receipt records omissions and evidence rejection counts, while
the original paid response remains immutable. Already-paid corrections with more
supported dates are preferred over a poorer original response without another
API call. Malformed schema, invalid non-date metadata, refusals and incomplete
responses still follow the bounded failure/correction rules.
Date and evidence arrays each have a 1,024-entry validation bound, so
long news indexes with more than 100 supported dates can be accepted. The original paid
response is never overwritten. Each correction slot can spend only once, including
an ambiguous/lost response, and the two-slot limit survives pod and Job retries.
An initial request with no received response has at most two reserved attempts.
The 32K allowance upgrade permits one additional durable recovery request only
when an exhausted old 4K chain ends with the API's `max_output_tokens` reason.
It retains the old response chain and costs, has a stable single-use slot even
after a lost response, and cannot replenish correction slots. Other failures or
responses already using 32K receive no extra recovery allowance. Ambiguous initial
attempts remain jointly bounded across old/new prompt and output-limit signatures.
Every reservation counts against the site ceiling and both shared calendar limits; retries neither reset
the original policy nor silently create an unenriched document. Exhausted corrections require
operator attention rather than another paid loop.
The approved
sources/manifests remain read-only in import Jobs. Completed results are reused
on retry without paying again for a received response, while existing document
IDs incur no model calls. Failed enrichment or an exhausted budget leaves that
document pending instead of silently creating an unenriched entry. There is no
index/mapping creation, RabbitMQ or broad scan.
New import Jobs run up to 12 paid requests concurrently within one approved
site import. The worker prepares up to 8 MiB of text source per batch and handles
larger individual files alone. Equal URL and source hashes use the same paid
cache in order. Embedding validation and create-only writes remain in manifest
order. The worker lets outstanding requests settle before rechecking a site,
daily or monthly budget denial. Provider cooldowns keep their normal wake-up.
Mislabeled binary downloads (for example DWF maps served as `text/plain`) remain
preserved source files, without paid text enrichment or blocking later pages.
Classification uses known binary signatures or dense control-byte evidence,
preserving Unicode BOMs, Japanese encodings and uncertain text layouts.
GitHub limits individual Git blobs to 100 MiB. Oversized downloads remain in
private staging, with exact URL, date, size, and hash in the publication receipt.
The remaining files publish and index under the original approval. The portal
lists retained downloads alongside the published archive commit.
Kubernetes retries twice. A terminal failure shows **Retry indexing** on the
affected site's review. It verifies the saved publication approval and all source
hashes, then queues a new numbered import Job under the original site budget.
Duplicate/stale retry requests are rejected. The controller retains the failed
Job and queues the retry behind archive maintenance and any active import.
Retries use the original publication and create missing entries only. The
selected source page stays open during retries and status updates.
New import Jobs write small diagnostic files beside their enrichment cache. These
bind to the exact Job name and approved manifest hash; the controller displays the
matching failure on the site's Indexing screen. Only predefined error messages
reach the portal/logs, never model output, source excerpts or upstream credentials.
Diagnostics do not grant the controller any additional Kubernetes permissions or
allow an older attempt's failure to replace a newer attempt's status.

## Storage, deployment and checks

The `eqarchives-curation` local-path PVC stores SQLite/WAL state, captures,
bounded campaign caches, manifests, publisher objects and the shared daily Luna ledger.
Import Jobs mount only `enrichment/` and `luna-budget/` writable; approved sources
and manifests stay read-only. Back up the daily ledger and its settings alongside
operation/enrichment ledgers to preserve reservations and automatic approval policy. Its request is 25 GiB;
local-path requests are not filesystem quotas. Back it up separately from the
public archive using SQLite's backup API plus manifest-listed captures. Preserve
publication/indexing state on restore and keep private state/keys outside Git.

New discovery campaigns use `shared-graph-v1` storage: the main database owns the
link graph and scan cache, while each run retains its candidates, exact evidence,
paid responses/reservations and resume checkpoints. Initialization copies only
the small host/board identity inventories and their coverage cursors, never the
entire portal database. Link selection streams shared and run-local evidence,
deduplicating exact URL/source pairs without copying the graph. Staged sources
are scanned once across new runs. Existing initialized campaigns keep their
original databases, deadlines, budgets and paid caches when resumed.

On eqvm, curation state now lives at `/mnt/samsung/eqarchives-curation`. A persistent
bind mount preserves its existing local-path PV directory under
`/var/lib/rancher/k3s/storage`; neither the PVC nor container `/data` paths change.
`/etc/fstab` orders the bind after `/mnt/samsung`, and the k3s systemd drop-in
`curation-storage.conf` requires that mount before startup. A missing Samsung disk
must fail startup rather than silently write into the root filesystem.
Monitor **actual filesystem free space**, including the root disk shared by
other services; the PVC request is not a storage limit.

For an offline relocation, stop only the curation Deployment, verify no unfinished
import is using its PVC, and hold the worker lease while copying with ownership,
permissions, hardlinks and extended attributes preserved (`rsync -aHAX
--numeric-ids`). Verify all files using a checksum dry-run before switching the
mount. Retain the original directory until the destination/mount and SQLite
integrity checks pass, then remove only that verified original to reclaim space.
Preserve all ledgers, run directories, sources, Jobs and archive checkouts.
Restore the previous replica count and check LAN health, public search and pending
Jobs. Disk-pressure image garbage collection may remove locally built reindex
images: restore the **same** image from Docker into k3s/containerd after dependent
services are healthy, letting the existing pending Job resume itself.

One replica uses `Recreate` and an exclusive process lease covering three operation
threads: candidate gathering (discovery, manual sites and evidence grading), capture,
and publication. A separate import reconciler under the same lease observes
completion and submits approved imports every ten seconds, with an immediate
wake after publication. Long Git work cannot hold that loop. It retains one
foreground import slot and never restarts legacy reindex Jobs. Health and graceful
shutdown include all four threads. Atomic SQLite claims prevent two operations from using the same worker; API actions and retries check only
their own worker. `/api/queue` includes uncapped `workers.candidates`,
`workers.capture` and `workers.indexing` activity independently of its recent-operations
list. Capture and candidate gathering take fair turns on one persistent Wayback
connection, one bounded downloader command at a time. Following upstream
[PR #280](https://github.com/hartator/wayback-machine-downloader/pull/280), the
Net::HTTP session stays open with no fixed request delay or bandwidth cap;
rate-limit backoff remains shared. This connection policy also applies to resumed
legacy capture plans, without rewriting saved manifests or changing cumulative
limits. Each operation keeps its own
cumulative request/byte/time budget; waiting counts toward its original deadline.
A large file may delay the next sample, but an entire site cannot monopolize the
connection. Closing a downloader session leaves the shared connection available.

Temporary SQLite BUSY/LOCKED contention retries on the next worker turn, retaining
queued work and live worker threads. Progress and completion writes after a
download/publication retry their metadata transaction only; they never replay
external work. Preflight and import reconciliation locks remain retryable rather
than becoming content failures. Retries respect shutdown and retain checkpoints
and the process lease. Other database errors remain visible; warnings identify
storage waits without including SQL, credentials or upstream responses.
Discovery continues partial archive-coverage checks from their saved Git-tree
cursor, including cached checks on large shared hosts such as GeoCities. Each
pass keeps the existing metadata bounds and the campaign's original hour/spend
limit. A check that cannot advance is skipped without a paid call; Pipeline
activity reports continuation and unresolved-site counts and the latest reason.
The shared graph retains these URLs for later campaigns rather than marking
them as archived or exhausting the frontier.

When saved automatic mode is enabled, a stale automatic approval returns to
Candidates for fresh source-bound grading, one site per recovery turn. Its old
approval and judgment remain in history. Current extraction must verify the
original staged bytes before regrading; changed or missing files remain visible
integrity failures. Manual approvals, explicit pauses and capture continuations
are not reapproved by this recovery. Existing evidence-check retries retain
their original operation, paid cache and allowance; daily/monthly caps and
enrichment priority still apply. A failed refreshed check waits for review while
other sites continue. Capture approval is possible only after the new source
judgment passes validation and the saved automatic selection policy accepts it.

Health requires all three threads and the shared transport; shutdown retains the
lease while any worker has an in-flight request. Restart retains payloads,
approvals and progress. Interrupted manual operations require explicit resume; enabled
automatic mode can resume only its own operations under retained limits. Lost transport responses
conservatively retain the outstanding HTTP allowance, rather than resetting usage.
A one-time init copies only the pilot database and listed captures from a read-only mount, excluding
its tree reader, screenshots and orphan downloads. Both archive checkouts,
existing ingestion Jobs and the model service stay untouched. Rollback applies
the preceding compatible immutable curation digest and retains the PVC. After
site decisions have been recorded, use a worker that supports the site-review
states; finish pending publications before downgrading to the earlier batch-review
worker. Unchanged deployment
inputs preserve the Deployment generation/pod UID.

```bash
docker build -f elastic-indexer-stack/curation/Dockerfile \
  --build-arg GIT_SHA="$(git rev-parse HEAD)" -t eqarchives-curation:local .
BROWSER_TEST_PYTHON=/path/to/playwright-venv/bin/python \
  bash scripts/smoke-curation.sh eqarchives-curation:local
kubectl kustomize elastic-indexer-stack/curation/k8s >/dev/null
```

The image build runs Python 3.13 API/state/scope/source/campaign/publication/import
pytest, including simultaneous capture/publication, indexing reconciliation during
capture and candidate gathering, three-worker health/recovery, shared-connection
fairness and budget isolation, an over-50-item queue and Undo/worker claim races.
The runtime
defines a Unix account for UID/GID 10001: OpenSSH requires the passwd entry even
when the private key and destination are supplied explicitly. The container
smoke check exercises SSH configuration offline as that non-root user. CI also uses
real Chromium at 320/390/430/768/1280 px, with touch emulation on phones, long
page lists and complete document screens, desktop keyboard/button scrolling,
Back navigation and source position across status polling, delayed source/search
responses, scope drafts, exclusive stage transitions, Undo during delayed refreshes
and worker claims, draining pagination, durable whole-site decisions, exact dated
versions, publication/indexing retry, deferred/dismissed restoration and automatic
retirement from active views
in isolated fixtures with no
paid calls or real archive writes. Real TCP tests reject non-LAN peers and
forwarded-header spoofs. Deployment checks the live queue/build and hashes
existing unfinished Job specs before/after; it never saves their credential-
bearing JSON to disk.

## Candidate failures and exclusions

Candidate failures remain visible on both the list card and a highlighted panel
above recovery controls in the site workspace. Missing captures, mismatched
original URLs, oversized grading sources, request throttling and saved-budget
limits explain what happened and what action can help. Missing-source panels show
the exact original URL (including its query), link to Wayback's capture history,
and distinguish retrying that URL from submitting an actual EQ site. Safe original
diagnostics remain available under **Technical detail**. Polling updates failures
even if the candidate hash is unchanged, clears old warnings during a new check,
and never starts work automatically.

The FreeServers `cgi-bin/redirect?id=ezboard-r1` link found in Ezboard footers is a
hosting signup advertisement. Discovery and manual/evidence checks exclude this
specific campaign; genuine hosted accounts and other redirect targets remain
eligible. Unapproved legacy suggestions move to History with the reason and keep
their evidence. Active checks and approved records are preserved. No human
dismissal is fabricated and no Luna request is made to classify this known advert.

## Imported search content

**More → Chunking audit** opens the read-only LAN dashboard for the fifty largest
site/platform groups, with each policy decision, sample counts, source links and
before/after evidence. It does not start work or read the archive during a page
request. See the [audit guide](../../scripts/chunk-audit/README.md) for sampling and
validation limits. Historical captures and indexed records change only through
normal import/maintenance, independently of this report.

Imported text uses the shared `eq-passages-480-v13` search policy: real titles,
section/table context and attributed forum/mail quotations, with full reader
content retained separately. Verified raster assets also receive local Gemma
visual vectors through `gemma-image-embeddings`. This does not call Luna or change
approved text-enrichment budgets. Existing IDs remain create-only; unusable
rasters have a typed `image_embedding_status` and do not block the remaining
site. Supporting-file browsing remains available. See the
[image and passage runbook](../../scripts/embedding-service/README.md#content-aware-passages-and-images).

Forum composers retain their draft quote and reviewed messages separately.
Legacy/archived/printer forum layouts and Everlore comments receive attributed
message boundaries. Exact duplicate title/context/text requests reuse local
inference within the capture while retaining all source offsets and vectors;
this does not change Luna enrichment or approval policies. Recognized generated
error pages are preserved without calling enrichment or embedding services.

EQ Traders recipes and vendor lists carry tradeskill, city and column context;
Magelo profiles bind separate table headers to captured values and keep character
identity with their stats, skills, spells and biography. Only recognized site
layouts receive those projections. Empty UI panels, inert calendars/login
widgets and proven hosting/parking templates do not create semantic noise;
authored events, directories, code and populated source textareas remain content.
The complete archival reader remains unchanged. This policy applies to new
imports; deployment does not restart or upgrade an existing broad reindex Job.

Discovery, source browsing and imports share the dependency-free source decoder.
Validated Japanese byte/script evidence selects Shift-JIS/CP932, EUC-JP or
ISO-2022-JP despite incorrect archive wrapper declarations. Limited damaged byte
sequences remain U+FFFD markers, with source hashes and counts in imported decoding
provenance. Original captures/manifests stay unchanged; excessive damage is a
visible failure. Existing documents are repaired only by the separate authorized
backfill, preserving the create-only import contract.

## Ezboard capture

Ezboard candidates represent a complete board across historical servers.
Forum/message submissions resolve their parent before sampling/grading creates
a candidate; existing boards are reused. New board candidates default to
**Whole Ezboard**, which uses paginated board/forum capture catalogs and the
serial downloader. Newly claimed work uses the complete-file policy above,
including source-linked images, stylesheets and downloads. Legacy claimed work
keeps its 2,000-capture/256-MiB/one-hour budget. Existing approved scopes
and indexing Jobs are preserved. See the [Ezboard guide](../../scripts/archive-crawler/EZBOARD.md)
for the verified URL forms, operator commands, limits, migration and source
validation.

## SitePowerUp capture

SitePowerUp candidates represent one numeric `BoardID`, including links to
individual `Action=Reply` messages. Discovery and manual submissions reuse that
board identity across `www`/bare hosts and parameter order/case, while preserving
the exact source URL and submitted provenance. Coverage recognizes both current
query filenames and the archive's older `_and_` filenames using bounded, shared
Git metadata. Unapproved legacy message suggestions consolidate without copying
sources; indexed/approved boards and active checks retain their records.

The **Whole SitePowerUp board** scope captures available dated indexes, messages
and pagination from 1999–2006 through serial, paginated CDX requests. It retains
query strings in `websites/<host>/<timestamp>/<decoded path>` destinations and
verifies the BoardID against each discussion source. Other boards and posting/admin
actions are excluded. Newly claimed work adds verified supporting-file references
and uses the complete-file policy above; existing claimed work retains its
2,000-capture/256-MiB/one-hour policy. Each board has its own review. Existing exact-page
approvals do not widen. Completed approved boards publish and index automatically, with default
AI enrichment under the original capture approval. See the
[SitePowerUp guide](../../scripts/archive-crawler/SITEPOWERUP.md) for format
evidence, operator commands, supported views and limitations.

Text imports share a bounded local embedding cache at
`/indexing-state/embeddings.sqlite`, backed by the existing PVC's private
`indexing-state` subdirectory. It reuses exact model/title/context/text requests
across captures. Frequently hit entries retain decaying heat; entries expire
after seven idle days. Defaults are a 512 MiB database and up to 100,000 vectors,
with a one-day heat half-life. Source occurrences, readers, date identity,
manifest verification and enrichment budgets remain independent of reuse.
Invalid model responses cannot populate the cache, and unavailable cache storage
falls back to inference. See the [cache and diagnostic runbook](../../scripts/embedding-service/README.md#bounded-shared-text-embedding-cache-and-rejection-ledger).

### Verified forum discussion metadata

New imports save source-verified discussion metadata for recognized Lithium,
phpBB, vBulletin, Snitz and Ezboard pages. `DISCUSSION_CATALOG_PATH` points to
`/indexing-state/discussions.sqlite` in the existing shared persistent directory.
Before indexing a manifest, imports learn its verified Lithium RSS memberships,
so a print view can precede its supporting RSS source. RSS assets remain preserved
under the existing asset/indexability policy; this step makes no paid calls.
Unavailable optional catalog storage leaves uncertain views separate and logs a
warning. Unknown layouts never acquire a discussion identity based on title.

The public portal groups only verified discussions. Exact source records, dated
history and comparisons retain their original identity. For existing records,
use the separate [metadata-only operator](../../scripts/embedding-service/README.md#verified-discussion-metadata);
ordinary curation rollout does not restart any active reindex Job.


## Rolling passage maintenance

Regular curation deployments apply the current passage policy to new imports and
schedule bounded repairs of older, same-model records. A full corpus reindex is
no longer needed for each chunking update. Model migrations, missing-source
recovery and image backfills retain their separate operator workflows.

Archive reindexing has priority at Job boundaries. An already-admitted import
finishes first. The controller then schedules due chunking and historical
re-enrichment before admitting another import. Completed and suspended Jobs,
sweep waits, budget pauses and retry backoffs release their slots. The portal
shows which reindex Jobs an approved import is waiting for. Wayback capture
and Git publication continue independently.

Historical re-enrichment has first use of the shared Luna allowance, followed by
approved-site enrichment and discovery grading. Discovery resumes its original
operation automatically when enrichment demand clears. Per-Job claims expire
after five minutes without a heartbeat. A failed site moves to attention and
releases its claim.

`PASSAGE_MAINTENANCE_ENABLED=1` admits one `eqarchives-policy-*` Job at a time,
using the deployed immutable curation image and RTX 3080 CUDA service. Each slice
handles at most 2,000 records or ten minutes and checks the controller's
admission hints between embedding batches. A 15-minute Kubernetes deadline
bounds hard failures. Maintenance waits for existing broad Jobs to finish
naturally. Rollout preserves their specs, pods, prepared sources and checkpoints.
Subsequent slices upgrade stale policies and preserve newer checkpoints.

Durable cursors, rejection history and an exclusive process lease live in
`indexing-state/policy-maintenance.sqlite` and its lock file. Identity includes the
physical Elasticsearch index, embedding model, passage and extraction versions.
Body repair preserves enrichment, dates, source identity and unrelated vectors.
Source-bound reader repairs and body-vector replacements use optimistic atomic
updates. Exact source/view/request matches reuse vectors; otherwise all vectors
are validated before saving. The dedicated
`eqarchives-policy-indexer-secrets` account has read/index privileges only on the
resolved physical index, with no delete, cluster, mapping or security privilege.

### AI provider settings

Open **More → AI provider** to change the endpoint, API protocol, model, key,
output format, token and request limits, and USD rates used by discovery, imports and
historical re-enrichment. **Use built-in Luna** restores the original OpenAI
connection and tariff. A blank key retains the saved key for the same origin.
Only the portal writes the `eqarchives-curation-provider` Kubernetes Secret.
The portal never returns the credential. Paid Jobs receive its projected file
without Kubernetes API access. CI creates the empty Secret once and leaves its
contents operator-owned on deployment.
Enter credentials from a trusted LAN connection. The intranet portal uses HTTP.

Settings take effect at the next record boundary after Kubernetes projects the
change into each pod. Requests already submitted finish with their original
provider, key and tariff. Jobs predating this feature finish on their original
profile. The shared budget, paid receipts and completed enrichments carry over.
Different endpoint/model combinations have distinct paid cache identities. Key
rotation on the same profile keeps valid cached responses. Generic providers
settle from their reported token usage and configured rates. An unavailable
usage receipt keeps its reservation. The shared daily and monthly caps still
apply.

Chat Completions profiles can override the provider's reasoning effort. Choose
an effort supported by that endpoint, or leave **Provider default** to omit the
parameter. Changing the effort gives new requests their own cache identity.

For a hosted Gemma trial, Google documents `gemma-4-26b-a4b-it` and
`gemma-4-31b-it` on the native Gemini API. Set the base URL to
`https://generativelanguage.googleapis.com/v1beta`, choose **Gemini GenerateContent**
and **JSON in the prompt**, then enter the model and your own API key. Use your
provider's published token limits and USD rates. For Google's OpenAI-compatible
endpoint, choose **Chat Completions** and use the base URL
`https://generativelanguage.googleapis.com/v1beta/openai` with a Chat Completions
model available to your account. [Gemma API models](https://gemma.ai/deployment/gemini-api/) · [Google's OpenAI compatibility](https://aistudio.google.com/docs/openai)

Public API origins use HTTPS. For a self-hosted service, a cluster operator can
set `private_origins` in the optional `eqarchives-curation-provider` ConfigMap to
a space-separated list of exact scheme, host and port origins. Workers connect
directly to validated addresses and ignore HTTP redirects. Only use an HTTP
allowlisted origin for a trusted local service.

### Historical re-enrichment

`PASSAGE_REENRICHMENT_ENABLED=1` admits a separate `eqarchives-enrichment-*`
Job alongside the chunk updater. It rotates verified current passages across
websites, mailing lists and newsgroups. Each Job runs for up to twelve minutes.
The record allowance is 1,200 through 32 workers and scales up to 7,200. The
default is eight concurrent Luna requests. Finished
requests free their slots immediately while the coordinator collects small
summary embedding batches. A bounded durable queue protects each collection's
cursor across budget waits and restarts. The Job drains outstanding requests
before releasing its shared Luna priority claim.
Validated summaries and reused checkpoints are written in batches of up to
16 optimistic partial updates. Each acknowledgment is bound to its exact
document in the physical index. Conflicting or unacknowledged rows stay eligible
for retry when their failure is transient, using the saved paid responses.
Foreground priority is checked before
each write batch.
Each collection keeps up to 384 pending IDs. A refill fetches ordered IDs
without a total hit count and requires a complete shard response before
advancing its cursor. Ready reads fetch just enough IDs for the free slots
while preserving rotation across collections.
Operators can set `luna_workers` to 1–192 and `preparation_workers` to 1–8
in the optional `eqarchives-enrichment-tuning` ConfigMap in `eqarchives-es`.
Preparation defaults to two processes. `auto` uses the available logical CPUs
with one reserved for coordination, within the same bounds. Both numeric and
automatic settings are capped by the Job's memory limit at startup. The budget
reserves 1 GiB for the coordinator and 640 MiB per preparation process to cover
separate Gemma tokenizers and loading peaks. The 4 GiB Job can use up to four
preparation processes and all eight EQVM CPUs at reduced Linux scheduling
priority. Graders share the verified TLS context for that Job and maintain
independent connections.
Ramp traffic in measured steps and watch Luna latency, request rate, token usage
and node health. The shared ledger paces admission at 8,000 requests/minute
and 8 million tokens/minute. It uses settled token counts for the minute and
reports an estimate for UTC-day usage. The configured dollar budgets govern
daily/monthly spend. The provider's Batch/Background queued-token allowance
applies to asynchronous workloads. [Luna model limits](https://developers.openai.com/api/docs/models/gpt-6-luna)
All paid lanes share a cooldown when provider request, token or project
token headers report 20% remaining or less, or when Luna asks clients to retry
later. Cached responses and verified progress stay available across cooldowns.
At the local rolling minute limit, historical workers wait within their current
slice with their prepared records. They still release work for a foreground yield
or the slice deadline. The execution receipt counts these local waits.
Already-current enrichment is skipped. If the same bounded evidence is still
valid after a passage upgrade, only the enrichment checkpoint advances.
Otherwise Luna regenerates summaries, content flavour, tags and source-backed
labels from the bounded search passages. The maintenance prompt contains no
date extraction. Each summary and its validated Gemma vector are committed
together using the original read revision. Existing publication date evidence,
readers, capture/index timestamps and body/OCR vectors retain their provenance.
Each scope's cache is initialized once per Job. Its spend projection backfills
from the original attempts and folds only changed rows during admission. SQLite
triggers let older writers participate, and the same per-row integer rounding
continues to count settled usage and unresolved reservations.
If a reservation fills a scope's allowance during concurrent grading, the
worker retains the affected IDs, waits for that scope's outstanding grades to
settle, and retries with fewer requests in flight. Other scopes keep using free
slots. A denial with the scope running one grade at a time marks that scope
exhausted for the slice. Execution receipts distinguish retried IDs from scopes
that reached this limit. Earlier unresolved reservations still count against
the allowance.
Grounding can reuse a current selected view reconstructed from its stored
passage offsets. The complete view and reader must match their recorded hashes.
Textual websites also require verified archive bytes and a matching decoded
HTML hash. The existing preparation path checks missing or inconsistent
evidence. The Job reports checkpoint and rebuilt view counts. It preserves the
full source used to locate earlier paid responses.
Two spawned processes verify sources and build grounding while Luna requests run.
Ready records can grade while an earlier source is still preparing. The coordinator
keeps ownership of the fetched revision, paid budget and index updates. A timed-out
or stopped process defers its exact record with a bounded retry count. The Job
reports these retries and cancels unfinished preparation when it yields.
Within each site, mailing list or newsgroup, a byte-identical date-free request can
reuse a validated paid response. Each capture retains a source-bound validation
receipt. Fresh requests stop before the slice deadline with time to drain. Model
access and quota errors preserve the pending frontier and retry after a cooldown.

Summaries default to 500 characters. New imports and maintenance requests may
use up to 1,200 for articles, discussions and reference pages when the selected
search passages contain at least 3,000 Unicode letters and the extra space
preserves useful source facts. The model leads with the main takeaway and
distinguishes advice or disputed claims from reported outcomes. Current
enrichment checkpoints, paid responses and in-flight attempts are retained.

The paid pass uses the configured UTC
daily/monthly Luna ledger and a $200 lifetime maintenance cap per canonical
website host, mailing list or newsgroup. Settled usage and unresolved
reservations count against that cap. Import approvals use their own per-site
allowance and ledgers. The maintenance cache under
`indexing-state/policy-enrichment/` preserves prior paid responses, including
responses from combined slices and responses awaiting a successful vector write.
The dedicated queue at `indexing-state/enrichment-maintenance.sqlite` adopts
the legacy paid totals and matching collection cursor once the old paid Job
finishes. Budget waits and paid service failures leave the free body pass
eligible to run. The paid profile projects only the Luna item and mounts the
shared budget directory. Both profiles run without the publisher key or
Kubernetes token.
The daily ledger maintains integer day totals in the same transaction as each
reservation or settlement. The original reservation rows remain the audit record
and also update the totals when a Job launched before the migration writes them.

Historical graders share in-flight date-free requests with identical payloads
within a scope. Each capture still checks its own paid history, validated evidence
and index revision. A waiting capture can make its own request if the first
grader has no validated result. Job receipts track concurrent reuse, saved
evidence hits and catalog prefix requests.

Historical requests for EQ Loot and Allakhazam's bestiary place a 30-minute
cache breakpoint after the stable instructions. Their page passages are passed
separately. Logical request signatures continue to locate existing paid
responses and correction chains. New settlements account for Luna cache
reads and writes using the response usage details.

Source reads are exact, bounded and remote-free, from the preserved source cache,
archive checkout or local Git objects. No checkout walk, clone, fetch or source
preparation runs. Missing/corrupt sources advance into durable diagnostics; retries
run after a day, or five minutes for concurrent updates. Three consecutive hard
worker deaths on one record quarantine it so later records can proceed. Verified
external repairs resolve diagnostics only after source/view checks. Infrastructure
pauses retry without consuming that interruption allowance.

The controller writes small atomic control hints rather than exposing portal
SQLite to background readers. Missing/stale hints yield safely. Bounded progress
receipts show upgrades, vector reuse and recent issues in the existing collapsed
Pipeline status panel. Only these new disposable maintenance Jobs have a one-day
TTL; all prior full reindex and import Jobs are retained. Back up maintenance
state and the Luna ledger with the existing PVC.

Maintenance preparation uses two spawned CPU processes (`POLICY_PREPARATION_WORKERS=2`)
with a two-record queue, a two-CPU/3-GiB Job limit, 128 tasks per process and a
120-second per-record preparation bound. The parent alone owns HTTP clients,
embedding/cache access, optimistic writes and cursor acknowledgements. A child
crash retains the exact inflight ID for the existing three-attempt quarantine;
timeouts become visible per-record failures while later records continue. A yield
terminates and reaps speculative preparation promptly. Setting the worker count
to zero keeps serial preparation for diagnosis.

Exact passage requests can reuse vectors from the original document independently
of its other passages. Reuse verifies the old selected view, overlaps, offsets,
source hashes, model and request-compiler fingerprint. An additional bounded
vector read must have the same Elasticsearch sequence number and primary term;
every reused/inferred vector is finite, nonzero and 768-dimensional. Unknown
proofs or invalid optional vectors fall back to inference. Concurrent edits and
authentication/transport errors remain explicit, and no partial repair is saved.

Reader reuse separately binds raw bytes, decoded HTML, reader and renderer/dependency
fingerprints. The narrow legacy migration covers verified compatible extraction
checkpoints only; new renderer or decoder evidence falls back to full extraction.
Routine decoding does not parse a title DOM unless the decoder can prove a title
repair. These are execution optimizations: passage version `eq-passages-480-v13`,
selection semantics and maintenance cursor identity remain unchanged. Slice receipts
include `execution` counters for workers, inputs and stored-vector reuse after
acknowledged writes; cache logs separately report attempted inference/cache work.


## Publication resilience

Coverage refresh commits each candidate's conditional update and event before
checking the next site, so a large cached pass cannot monopolize SQLite's writer.
Indexing retry performs source verification in a worker thread without holding a
write transaction, then rechecks the current Job, manifest, publication and state
before a short atomic update. A busy writer returns HTTP 503 with `Retry-After: 1`;
the original approval and sources remain intact. Health and polling can continue
while verification runs, and a concurrent decline or replacement wins.

The private bare publisher has an exclusive OS lease for every Git operation.
Verified files are hashed in 512-path batches through Git's `--stdin-paths`, with
Git C quoting, disabled content filters and exact output count/object-ID checks.
Git streams source bytes directly; Python retains only paths/object IDs. This
avoids tens of thousands of Git startups for large sites without adding commits
or walking the archive. Each site retains source verification, its own commit
and a recovery marker.
The publisher checks every blob ID against the bytes accepted by source
verification. Two independent preparation workers handle small and large
sites. They verify sources, pack blobs and build the new subtrees in private
scratch repositories before taking the publisher lease. A small site has at
most 2,048 files and 128 MiB of raw data. The sender can combine up to four
ready small sites into one fast-forward push. Each site has its own commit,
manifest marker and import receipt. A ready large site gets a solo turn.

Preparation writes canonical tree packs in groups of up to 4,096 objects or
approximately 16 MiB, with large individual trees handled as single objects.
The publisher installs the ready packs under its exclusive lease and merges
affected paths against the fetched archive head. It reuses whole subtrees when
their destination is new or identical. Existing paths still get collision
checks and final merged ancestors use the same bounded pack writer. A retry
after a lost push response verifies the exact marker and the affected trees
without replaying a confirmed commit. The portal reports publication phases
and file counts, and records phase timings per operation. Disposable prep
files are released after use or recovered on controller restart.
An existing regular file with identical bytes is retained even if its historic
mode is executable; mode alone is not a data collision. Different content,
symlinks and file/directory conflicts still require attention.
Before work starts, fixed Git lock paths are checked against live Git processes.
Abandoned locks move atomically into private `publisher-recovery/` evidence;
active, symlinked or unexpectedly owned locks are retained. Recovery never walks
an archive checkout, removes arbitrary lock files, clones a repository or force
pushes. Git/SSH/pack descendants run in one process group; deadlines terminate and
reap the whole group before ownership is released. Remote commands have a bounded
ten-minute allowance; local commands remain bounded at three minutes. Head and
individual-object fetches use treeless filters and no-op negotiation. Head fetches
also use `--refetch`: a previously authored local commit must arrive in a small
promisor pack, avoiding Git's slow connectivity walk over the archive. The
regression traces real Git after an uncertain successful push and rejects an
`--exclude-promisor-objects` traversal. See [Git's connectivity implementation](https://github.com/git/git/blob/v2.39.5/connected.c#L52)
and [`--refetch`](https://git-scm.com/docs/git-fetch#Documentation/git-fetch.txt---refetch).

Recognized transport, busy-lock, storage and worker-interruption failures keep the
original operation, scope, manifest hash and approvals. A durable retry ledger
uses five-minute, fifteen-minute and hourly delays, with shared transport backoff
so a backlog cannot hammer GitHub. Only the latest still-current approved
publication can retry; declined, changed or explicitly paused entries are excluded.
Legacy approved fetch/timeout failures are recovered once into the same ledger.
Credentials, host identity and unknown integrity failures need attention and stay
visible while other sites advance. Remote marker/source verification recovers an
uncertain push before attempting another commit.

Indexing workspaces show the next publication retry and a Pause automatic
publication retries control. An explicit retry clears the saved pause. The collapsed
Pipeline status summary exposes the publication backlog; expanded Indexing shows
retry/attention counts, the latest error and the last completed import, so process
health cannot hide a stopped ingestion pipeline. Existing imports, capture,
discovery, source caches and full reindex Jobs retain their independent lifecycles.


Import Jobs request 512 MiB and have a 2 GiB memory limit. Pinned Gemma tokenizer
startup alone exceeds the old 512 MiB limit; CI runs real tokenizer/planner startup
inside the exact 2 GiB container budget. The controller reads only owned import
pod termination statuses (list permission, no logs/exec/mutations). OOM failures
are explicit in the workspace. A failed old 512 MiB Job can continue once as a new
numbered Job under the current profile, original manifest, paid cache and budget;
OOM under the current profile requires attention while other sites proceed.


### Source quality and EQ site selection

New candidate judgments use `eq-site-selection-v2`. Luna reports separate EQ
relevance and archival-substance grades; the displayed selection grade is their
minimum, further capped by any saved operator focus. Automatic approval also
requires high confidence. A guild title, redirect, frames notice or empty template
cannot earn a top selection grade. Useful small guild records, character data,
curated resource directories and concise guides can; there is no minimum length,
traffic or presentation requirement. Lower grades and uncertain judgments stay in
Saved for later with an explicit reason and remain available for manual approval.

Production sampling can recover up to two same-scope frame/entry pages, then
inspect a source-linked ancestor homepage and the site/account homepage. It uses
the existing persistent Wayback session, date tiers and cumulative limits, with
up to two versions per homepage and at most 120,000 complete extracted characters
for grading. Missing/oversized context keeps the candidate's useful evidence and
a conservative boundary. The grader's scope evidence must quote a captured landing
page; a good `/eq/` or `/crimson/` page cannot authorize unrelated parent-host pages.
A proven EQ section can expand to its own homepage, including siblings beneath
that EQ boundary. Parent context remains grading evidence and is excluded from
capture output when it lies outside the final approved scope.

Once an EQ site or section is established, capture remains deliberately generous:
all child pages, images, files and dated versions from 1999–2006, including member
biographies, fiction, jokes, galleries and off-topic community discussion. There
is no individual-page EQ classifier or keyword filter. Explicit custom scopes and
whole-board Ezboard/SitePowerUp identities retain their existing controls.

Old paid judgments, responses and approvals remain source-verifiable under their
original known signature. An unapproved legacy judgment cannot trigger automatic
capture until rechecked with the new policy; that recheck retains the original
operation and cumulative spend cap, shared daily/monthly ledger and enrichment
priority. The UI offers **Update quality assessment** and shows the two grades on
current judgments. Existing approvals, published captures, index records and
running Jobs are preserved; this policy does not retroactively delete content.

New imports conservatively record `site_first_indexed_at` for previously empty
website host/www/default-port scopes. A resumed import reuses an established date;
legacy or partially known history remains unknown. Optional provenance failures
are logged without blocking capture imports. This metadata is exposed by the MCP
`list_sites` tool and is distinct from Wayback capture dates and Git publication.


## Recovery of capture and discovery failures

Discovery retries metadata-only SQLite contention with a fresh transaction. If a
lock remains busy, the same operation rejoins the worker queue with bounded
backoff, retaining its original campaign deadline, evidence, reservations and paid
results. Storage-full, read-only, I/O and database-integrity failures show specific
messages and a safe SQLite diagnostic code; they are not blindly retried.

Older capture interruptions whose database codes were suppressed receive one
recovery attempt under their original approval. Corrected filename and supporting
URL defects use the same recovery path. Explicitly cancelled resumes stay paused;
newer operations and changed approvals cannot be replaced by an older retry.

A file whose name cannot fit the archive convention, or collides with another
file/directory, is retained in private staging with its exact URL/date/hash and a
source-linked gap note. Compatible files continue through publication and indexing.
No public filename is invented and no earlier bytes are overwritten. History's
failed-file retry retains these gaps and the original paid-budget lineage.
Exact supporting URLs can contain literal brackets or asterisks; the downloader
retains their exact spelling without permitting wildcard prefix scans or identity
substitution. Malformed external supporting-file inventories become explicit gaps; a failed
primary site inventory still requires successful listing before completion.
An individual site's Wayback HTTP 403 is recorded while discovery continues.

### Recovery and bounded portal reads

Compact queue requests select and order the visible 50 records in SQL. Global
counts use scalar projections; retired sites do not decode full review manifests.
The response gives a dismissal count with a null token; the portal requests
`action_tokens=1` when preparing the bulk confirmation. Legacy operator reads and
explicit action snapshots retain complete tokens, with fresh transactional
validation before changes. Search, stage counts, grade filters and capture ordering
share one SQLite read transaction.
SQLite maintains the compact capture ranking rows transactionally as candidates
change. A one-time backfill covers existing approvals and resumes. Dispatch
checks readiness without sorting, then ranks once under its claim lock. Queue
reads sort the compact projection and load original candidates for the visible page.

Capture retry eligibility is checked by the independent reconciliation loop, so
a large active download cannot hold its timer. Eligible retries move into Queue
and retain their actual queue position, original files and cancellation controls.

Candidate grading requires one or two excerpts in the API schema. Known grades
from the earlier equivalent validator remain source-verifiable. Old responses
with extra excerpts can derive bounded metadata only after every citation passes
verbatim validation. Paid responses, including rejected ones, retain immutable
request/attempt/content identities. A judgment can receive at most two automatic
responses; explicit retries consume a saved retry generation (maximum eight),
retaining the original operation allowance, shared caps and uncertain charges.
A lost response never becomes a free automatic retry.

Passage policy `eq-passages-480-v13` repairs a contained-overlap packing edge case
and removes structurally proven image toolbars from auxiliary forum pages.
Maintenance continues the unfinished older-policy frontier, retries scoped gaps
and then sweeps the earlier prefix, reusing vectors only with exact proof.
Existing broad Jobs and old checkpoints remain retained.

When a historical enrichment request is denied after its newsgroup has drained
to one grade, that slice stops refilling exact numbered messages from the same
group. Other groups and collections can keep using the remaining record
allowance. The filtered search uses a temporary cursor, and the next slice can
recheck eligibility from the saved unfiltered cursor. Status receipts count
known queued rows bypassed in `scope_budget_bypassed`.

### Optional Wayback relay

The operator-owned `eqarchives-wayback-relay` ConfigMap in `eqarchives-es`
enables the relay when its `port` key is set to `18442`. The curation pod uses
its host network to reach the `eqarchives-wayback-tunnel.service` listener on
`eqvm` loopback. Ruby retains Wayback's HTTPS hostname, certificate checks and
request budgets. The shared transport keeps one connection open at a time and
renews it after 32 successful responses. Retry cooldowns continue across renewals.
Background queue size probes use the same connection. They run at least 90
seconds apart while a capture is running, and return to the normal 15-second
poll when the capture worker is idle. Claims use the latest saved estimates.

The Azure VM and static addresses are in `eqarchives-wayback-relay-rg`. Its
HAProxy listener is bound to VM loopback and distributes new TCP connections to
eight Azure NIC IP configurations. The relay only connects to `web.archive.org:443`.
The SSH tunnel account can open only the relay listener. Azure allows SSH to
the primary address from `eqvm`'s public IPv4 address. If that public source
changes, update `relay-nsg` rule `eqvm-ssh` and verify the tunnel has reconnected.
The host service loads its dedicated SSH key, pinned host key and endpoint from
`/etc/eqarchives-wayback-relay`. Keep those files outside source control.

Relay configuration templates are in
[`scripts/archive-crawler/wayback-relay`](../../scripts/archive-crawler/wayback-relay).
Check `journalctl -u eqarchives-wayback-tunnel` on `eqvm` and
`journalctl -u haproxy` on Azure. Verify a bounded CDX lookup and dated replay
through local TCP port 18442 while retaining `web.archive.org` as the TLS name.
To return to direct access, remove the relay ConfigMap and restart only the
curation Deployment. The ConfigMap and host tunnel are independent of CI.
