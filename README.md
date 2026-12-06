# ShelterLink Twin Cities

A prototype resource finder for people experiencing homelessness in Minneapolis and Saint Paul. The SMS API and browser-directory logic are implemented for local testing; the bundled listings are samples. No public SMS number or live referral website is available.

> Early development: the API and SMS response flow work with clearly labeled sample data. Live
> provider ingestion and availability verification are next. Never rely on this service for an
> emergency; call 911 for immediate danger and 211 for current local help.

## Why SMS

SMS works on basic phones, uses little data, and avoids an app install. The system is designed to:

- return a short, readable list rather than a map-heavy interface;
- show source and freshness so stale information is not presented as current;
- support multiple resource categories and cities through one normalized schema;
- expire availability claims after 24 hours so stale bed data becomes `unknown`;
- never label a site `open` from stale or sample opening hours;
- let data providers be replaced without changing the search and SMS layers.

## Current MVP

- FastAPI resource search endpoint
- distance ranking with a Haversine calculation
- category and `open_now` filters
- Twilio-compatible SMS webhook returning TwiML
- ZIP/location parsing behind a replaceable geocoder interface
- sample Twin Cities data marked as non-live
- automated unit and API tests
- English, Spanish, and Somali SMS responses using `lang en`, `lang es`, or `lang so`
- Twilio `X-Twilio-Signature` validation on the SMS webhook
- STOP/START/HELP keyword handling with hashed opt-out records
- plain HTML prototype privacy and terms notices at `/privacy` and `/terms`

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open `http://localhost:8000/docs` for the API documentation.

## Test

```bash
pytest -q
node --test tests/test_web_*.mjs
```

GitHub Actions runs both suites on every push and pull request to `main`
(`.github/workflows/ci.yml`).

## API

```bash
curl 'http://localhost:8000/resources/search?lat=44.9778&lon=-93.2650&category=shelter'
curl 'http://localhost:8000/resources/search?location=55415&category=shelter'

Search takes exactly one coordinate source: an explicit `lat`/`lon` pair or a `location`
string. The string can be decimal `"latitude, longitude"` or a known place resolved
through the same geocoder as SMS. Passing both, half a pair, a blank value or an
unknown place is a 400 - the API never guesses a search point. A broken geocoder
answer (out-of-range or an exception) is a 503, not a search.

curl -X POST http://localhost:8000/sms \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  --data-urlencode 'Body=55415 shelter' \
  --data-urlencode 'From=+16125550100'
```

## SMS service vocabulary

The parser accepts the service terms advertised in each HELP reply: English
`shelter`/`bed`, `meal`/`food`, `warm`/`warming`, `shower`; Spanish `refugio`,
`comida`, `centro de calor`, `ducha`; Somali `hoy`, `cunto`, `meel diirran`, `qubays`.
These work with a ZIP or a supported named location, for example `55101 comida lang es`
or `Saint Paul cunto lang so`. Use an explicit language directive to choose the reply
language; service vocabulary alone does not select it.

Only whole words/phrases select a category, so a place like Bedford does not mean
`bed`. If a message includes multiple different service categories, the webhook returns
HELP instead of silently picking one. Send one service per search. Named locations still
use the development geocoder, not a live geocoding service. It resolves every covered
metro ZIP (Hennepin and Ramsey counties plus metro-adjacent ZIPs) to an approximate
centroid - never an exact address - from public 2013 government ZIP reference data,
plus the municipalities those ZIPs belong to. Lookups forgive the usual texting
variants - case, extra spaces, `St.` abbreviations and a trailing `MN` or `Minnesota`
all resolve to the same place, while anything still unknown is rejected rather than
guessed. A texted `"latitude, longitude"` pair also works, mirroring the browser
location input.

## Static directory page (local test)

`web/index.html` is a zero-cost static page that wires the tested browser modules
into a working local directory. It loads a fresh, verified export - generate one
with `python -m app.export_directory <verified-snapshot.json> web/directory.json`
- and refuses to show anything else: stale, sample or invalid snapshots fail
closed to an "unavailable" message with 211/911 guidance, and a refresh clears
previous results before fetching. Searches run entirely in the browser against
the same ZIP/place map as SMS; coordinates never leave the page. Serve it over
local HTTP (module scripts do not load from `file://`):

```bash
python -m http.server 8000
# open http://localhost:8000/web/
```

The page is local-test groundwork, not a launched referral website: it carries a
prototype banner, shows each listing's source and verification date, and never
displays hours, availability or open-now claims, which the export deliberately
omits. `web/directory.json` is generated output and is git-ignored.

Every export embeds `export_sha256`, a SHA-256 over the canonical form of the
reviewed envelope - schema version, generation time, the review anchor and
the exact record fields the page may show - and the page recomputes it before
trusting any field: a corrupted or inconsistently edited export, including one
whose `generated_at` was rolled forward to look fresh, fails closed instead of
rendering half-reviewed data.

The review anchor, `review_sha256`, is the change-history digest of the full
reviewed snapshot the export derives from (the same value
`python -m app.history verify` anchors against). Because it sits inside the
digested envelope, an export whose anchor was stripped or swapped for another
snapshot's fails the page's integrity check like any edited record, and an
operator can tie any served `directory.json` back to one recorded review in
the history log. Passing `--history data/verified_resources.history.jsonl` to
the exporter makes that tie a precondition: the export is refused, writing
nothing, unless the log is intact and its latest record anchors this exact
snapshot. The exporter loads the source once, then anchors and exports that
same in-memory snapshot, so a source edit during validation cannot slip new
contents into the export. Output paths matching the source or supplied history
(including relative, symbolic-link and hard-link aliases) are refused before
writes. These checks prevent accidental overwrite; they are not filesystem
locking or protection against a hostile process racing path changes. The flag
is opt-in; without it the anchor is still embedded and digested. It is a consistency check, not a signature - a host that
can replace the file can recompute the digest. The canonical form is shared
byte-for-byte between `app/export_directory.py` and `web/export-integrity.mjs`,
pinned by common test vectors in both test suites. Numbers use their exact
binary64 decimal expansion, not Python or JavaScript's different shortest
spellings; negative zero becomes zero. This affects only the digest input,
not displayed coordinates. Exports from the earlier shortest-number format
must be regenerated with this exporter; the reader does not fall back to a
weaker or incompatible digest.

## Webhook security

When `TWILIO_AUTH_TOKEN` is set, `/sms` only accepts requests carrying a valid
`X-Twilio-Signature` (HMAC-SHA1 over the public URL and sorted form parameters) and returns
`403` otherwise. This stops spoofed traffic from reaching the service or running up message
costs. Set `PUBLIC_BASE_URL` to the externally visible origin when running behind API Gateway
or another proxy, because Twilio signs the public URL. With `SHELTERLINK_ENV=production` and no
token configured, the webhook returns `503` instead of silently accepting unsigned requests.
Production also requires an explicit HTTPS `PUBLIC_BASE_URL` origin. Credentials, paths,
query strings, fragments, whitespace, and invalid ports are rejected as configuration
errors before consent storage is touched. The request Host header is never a substitute
for that configured production origin. Invalid/non-ASCII signatures return rejection,
not a server error.
Local development without a token accepts unsigned requests so the curl example works.

The SMS endpoint accepts only `application/x-www-form-urlencoded` requests. It reads
at most 16 KiB, including streamed requests without a Content-Length, and at most 64
form fields. Invalid UTF-8/percent escapes and duplicate Body/From/To/message/account
identity fields are rejected before signature and consent processing. Repeated
noncritical fields remain supported and all values participate in signature validation.
Limits apply to inbound metadata, not just the user's text. Multipart uploads and JSON
are not SMS webhook inputs. These limits bound application parsing work; they do not
replace gateway throttling or upstream traffic-cost controls.

Outbound cost gets its own bound: the webhook answers at most 5 non-keyword replies
per sender per hour (`SHELTERLINK_SMS_REPLY_LIMIT` and
`SHELTERLINK_SMS_REPLY_WINDOW_SECONDS` override the defaults). Past the budget the
sender gets an empty TwiML response - a 200, so Twilio does not retry - until the
sliding window frees a slot. Consent keywords (`STOP`, `START`, `HELP`) are never
throttled because carriers require them to work every time. Reply windows live in
the application process, like the development opt-out store: a multi-instance
deployment needs a shared store before launch, and the limit is per instance until
then. Inbound message cost is set by the carrier and cannot be bounded here.

Twilio delivers inbound-message webhooks at least once: it retries failed attempts
(by default once, on connection timeout; responses slower than its 15-second read
timeout also trigger a fresh attempt), and every attempt for the same inbound
message carries the same `MessageSid`. The webhook caches each successful reply by
`MessageSid` (four-hour TTL, oldest entries evicted past 10,000), bound to the
sender and body of the original request, and answers a redelivery with the
identical response. While an entry lives, each message is processed once per
process: one computation, one reply-throttle slot and one response body. Signature
verification always runs before the cache is consulted - message fields match a
request for replay but never authenticate it - and the lookup-to-store path is
synchronous, so redeliveries cannot interleave inside one process. Failed
deliveries (4xx/5xx) are never cached, so a retry after an outage is processed
fresh and the sender still gets help.

This is not exactly-once outbound SMS, which no application cache can provide:
Twilio sends a reply for every TwiML response it processes and does not dedupe
those sends by the inbound `MessageSid`, so if Twilio itself processes responses
from two attempts, or a redelivery arrives after the cache expired or the process
restarted, the sender can receive the reply twice. Carriers can also duplicate
deliveries on their own. Keep the provider window small by responding well inside
the read timeout. The cache is per process like the other development stores; a
multi-instance deployment needs a shared one before launch.

## Opt-out and help keywords

A message that is only an opt-out word (`STOP`, `STOPALL`, `UNSUBSCRIBE`, `CANCEL`, `END`,
`QUIT`, `REVOKE`, `OPTOUT`, `PARAR`, `JOOJI`) records the opt-out and gets an empty TwiML
response, and that number gets no further replies until it texts `START`, `UNSTOP`, or `YES`.
Twilio's standard opt-out handling sends the carrier confirmation. `HELP`/`INFO`, `AYUDA`, and
`CAAWIMO` return program info and opt-out instructions in English, Spanish, or Somali, and
they still work after an opt-out. Keywords match only when they are the whole message, so a
search like `55415 end` still runs.

Phone numbers are stored only as salted SHA-256 digests (`OPT_OUT_HASH_SALT`).
Development uses process-local memory. Production requires `OPT_OUT_TABLE` and a private,
unchanging `OPT_OUT_HASH_SALT` of at least 32 characters, and uses DynamoDB with strongly consistent reads. Only the
digest is saved, with no message body or automatic expiry. STOP survives separate Lambda
instances; START deletes the digest. A sender's deletion request is honored with
`OptOutStore.forget(phone)`, an operator-only action (never a webhook keyword, so an
unauthenticated text cannot erase consent records) that removes the digest and reports
whether a record existed. Missing configuration or a failed storage operation
returns 503 without a message, never an in-memory fallback or a false START confirmation.
An SMS without a sender is rejected. Changing the salt or table loses lookup continuity:
preserve both across deployments and treat any migration as a consent-data migration.
Local stubbed AWS API and shared-backend tests cover this contract; no AWS table exists yet.

## Public notices

`/privacy` and `/terms` are plain, accessible pre-launch pages. They explicitly say the
service is a prototype without a public SMS number, and that sample listings are not
current referrals. Before offering a public SMS number, review both notices against
the actual Twilio/AWS configuration, retention, provider data and support contact.
Publishing a prototype notice alone does not finish toll-free verification or make
the service safe to launch.

## AWS Lambda packaging (not deployed)

`template.yaml` defines an API Gateway HTTP API and Python Lambda handler using Mangum.
The explicit routes are `/health`, `/ready`, `/resources/search`, `/privacy`, `/terms`, and `/sms`.
`tests/test_lambda.py` runs HTTP API v2 events through the handler, including signed and
unsigned SMS. AWS SAM builds dependencies from `requirements.txt` at the `CodeUri`.
No AWS stack or public number has been created. In production mode, sample data makes
`/resources/search` return 503 and a valid SMS search returns a 211/911 guidance
message rather than a sample listing when consent storage is configured. STOP/START/HELP
use the durable store in production. Do not deploy for
public use yet: the
resource data and ZIP geocoder are development fixtures, durable opt-outs are not deployed,
and the privacy/terms notices lack final hosting and contact details. The template sets
`SHELTERLINK_ENV=production`, so `/sms` returns 503 without a Twilio auth token.
Before deployment, securely provide the token and `PUBLIC_BASE_URL` matching the
actual API URL, deploy and verify durable opt-outs, verified resource data, and cost approval.
The template prepares an encrypted DynamoDB table with 1 provisioned read/write capacity
unit and a retained-on-delete policy, plus only GetItem/PutItem/DeleteItem permissions.
It requires a private random salt of at least 32 characters. Never commit the salt or put
it in shell history. The retained table can continue to incur costs after stack deletion:
review account-specific pricing/free-tier eligibility and consent retention before deploy
or cleanup. This configuration is preparation, not a claim of a free or live deployment.

## Zero-cost directory preparation

The public SMS/AWS launch is on hold under a zero-cost requirement. A browser-based
static directory is an alternative under consideration, not an approved or published
replacement yet. The existing SMS code remains a prototype.

`python -m app.ingest raw-export.json field-mapping.json candidate.json` turns a
provider's raw export into a validated candidate snapshot. The source is a JSON array
of records or, by file extension, a `.csv` with a header row - the format county and
211 exports actually arrive in. CSV values are all text, so coordinates, hours and
booleans face the same per-record validation, `is_sample` can never be asserted from
a CSV row, and structural problems fail the whole file loudly instead of guessing:
duplicate or blank column names would silently drop a provider field, and a ragged
row means a broken export. The mapping file is an
explicit object of resource field to provider field; a typo like `addres` fails loudly
instead of silently dropping data. Each record validates on its own, so one dirty row
rejects itself with a reason instead of failing the batch, duplicate IDs reject the
later record, and `is_sample` stays on unless a record asserts it with a real boolean.
A mapped `hours` value may be structured intervals or provider free text such as
`Mon-Fri 9 AM-5 PM; Sat 10 AM-2 PM`; common unambiguous formats parse into structured
hours, and anything ambiguous (bare numbers, overnight spans, "call for hours")
rejects the record with a reason instead of guessing a schedule.
The candidate is review input only - audit, compare and export treat it like any other
snapshot, and ingestion is not provider verification.

`python -m app.history append reviewed-resources.json history.jsonl --note "..."` records
a reviewed snapshot in an append-only change history. Each record hashes the snapshot and
links to the previous record, so an edited or reordered earlier entry fails
`python -m app.history verify history.jsonl reviewed-resources.json` at a named line.
Appends refuse unexplained notes and no-change snapshots; a local chain cannot prove the
latest record alone, so verification also anchors it against the current snapshot. The
history records operator review events only - not provider verification or publication.
History reads reject unknown fields, malformed SHA-256 digests, non-integer or
negative counts, and blank or oversized review notes before any append or
re-check can write. When the snapshot digest matches the tail, verification
also checks its resource count; a hash link alone cannot establish that count.
Without the matching snapshot, the count is only recorded metadata.
The `verify` command prints its JSON report and exits 0 only when the requested
checks pass. A broken chain, incoherent timeline or supplied snapshot mismatch
exits 1, so shell and CI callers can rely on the exit status. A chain-only
check with no snapshot does not claim to verify a snapshot anchor.

`python -m app.audit_directory reviewed-resources.json --check` is an opt-in
shell gate: it prints the full JSON report and exits 1 for empty, sample, stale
or future-dated data, or 0 when export validation passes. Missing contact routes,
missing hours and out-of-area listings remain advisory warnings, as are records
within six hours of their freshness deadline: the report lists their IDs under
`warnings.expiring_soon_ids` (the window as `expiring_soon_window_seconds`) so an
operator can re-check sources before a blocker lands, without changing the exit
status. Without `--check`, the
audit keeps its report-only success exit even when blockers exist. Malformed
input fails rather than producing a success report. Neither mode writes files,
verifies a provider check or authorizes publication.

Passing `--history path/to/history.jsonl` also verifies the append-only change
history against the audited snapshot in the same read-only run: the report
gains a `history` section (record count, chain and anchor status, and any
problems by line), and with `--check` a broken chain, an incoherent timeline
or a snapshot that has drifted from its latest recorded review exits 1
alongside the export blockers. The top-level `check_passes` boolean reports
the combined result even without `--check`; `export_validation_passes` remains
the data-only result and can be true while history fails. Both sections use
the same loaded snapshot, so an intervening file edit cannot mix versions in
one report. Without `--history` the audit reports and gates
on snapshot data only, exactly as before.

For a prioritized, read-only operator worklist, run
`python -m app.reverify reviewed-resources.json --due --within-hours 6 --json`.
The report groups counts by reason/action and orders future-date problems first,
then oldest expired records, then soonest-expiring records, with IDs breaking ties.
Each row includes its source pointer, reason, action, UTC freshness deadline and
seconds remaining. Future dates have no valid deadline and require timestamp
correction, not backward re-verification; samples require replacement. The
default `--due` output lists the same reason as a fifth column after the action,
so advance notice (expiring) reads differently from a record already blocking
export (expired); it also uses `correct_timestamp` for future-dated
real records. These are review instructions, never evidence of provider checks,
live availability or permission to publish. The command does not write dates. Re-verification compares actual UTC instants, including the repeated hour when clocks fall back: an earlier instant is refused even if its local clock reads later, and a later check is allowed even if its local clock reads earlier. This records only the named checks, not proof that they happened.

The verified seed carries its own history at `data/verified_resources.history.jsonl`: every change to `data/verified_resources.json` must be recorded with an append in the same commit, and the test suite fails when the seed drifts from its latest recorded review. Record a source re-check with one command - `python -m app.seed_review data/verified_resources.json --history data/verified_resources.history.jsonl --checked <id> --note "what was re-checked"` - which validates everything before writing, re-dates only the named records, appends the anchoring record, and restores the original snapshot if the history write fails, so the tree never sits half-updated.

`python -m app.merge base.json candidate.json merged.json` applies a reviewed candidate
to a base snapshot. Duplicate IDs reject loudly by default so a provider re-export cannot
silently duplicate or overwrite entries; `--on-conflict replace` applies candidate records
and lists every replaced ID, and `--on-conflict keep` retains the base records and lists
every skip. The report also lists heuristic look-alikes the merge introduces - added
or replaced records sharing a normalized phone, punctuation-insensitive name or
building coordinates with another record - using the same deterministic rules as the
duplicates tool. These flags are review hints scoped to what changed: pre-existing
pairs stay out of the report, and the merge never blocks on a heuristic. Merging
changes no record - each keeps its own provenance and sample flag.

Merge reports include `verification_reviews` for applied material replacements
or sample promotions carrying an unchanged/older verification date, and
`regressions` for lost contact/hours fields, backward dates or returns to sample.
These reuse the standalone change-review rules and disclose IDs/field names,
not contact values. Kept and identical candidates create no phantom warnings.
Warnings are advisory: they do not rewrite provenance, block an approved
replacement, prove that a newer check happened, or approve publication. The
output remains review input for audit, history and export, not a verified or
published directory.

`python -m app.duplicates reviewed-resources.json` flags possible duplicate records
for human review. Exact-ID deduplication in merge.py cannot catch provider exports that
list the same site twice under different formatting; merge reports the look-alikes a
candidate introduces, and this audits a whole snapshot with the same rules, flagging
pairs sharing a normalized phone, a punctuation-insensitive name, or coordinates
inside one building.
Name matching preserves Unicode letters, numbers, accents and script marks,
normalizes equivalent composed/decomposed text and case, and ignores spacing
and punctuation. Empty or punctuation/mark-only keys never match. It does not
translate, transliterate or equate cross-script look-alikes.
The flags are deterministic review hints only - they never merge records, never pick a
winner, catch formatting drift rather than naming variants, and report record IDs and
rules only, so no contact details leave the snapshot.

## Verified directory seed

`data/verified_resources.json` holds the first non-sample records: four Twin
Cities shelters and meal sites whose name, address and phone were checked
against the provider's own website on the recorded `verified_at` date (the
`source_url` on each record is the exact page used). Availability stays
`unknown` and hours stay empty, so nothing in the seed can be shown as an
open-now or bed claim. Like any other snapshot it expires: 24 hours after
verification the audit flags the records as stale and the export refuses them
until they are checked again. This is provenance groundwork for the roadmap's
verified-import item, not a launch - the serving API, SMS replies and bundled
sample data are unchanged.

`python -m app.reverify data/verified_resources.json --due` lists the records
whose verification is stale or expiring, and `--checked <id>` (repeated per
record) moves `verified_at` forward only for records a person just re-checked
against the listed `source_url`. Re-verification is a recorded human act: the
tool refuses to run without named records, rejects unknown IDs and sample
records, never moves a date backward, rewrites the snapshot atomically, and
leaves every unchecked record's provenance untouched.

`python -m app.export_directory reviewed-resources.json directory.json` prepares a
static JSON snapshot without accounts, hosting, phone-number rental or paid services.
It rejects empty, sample, stale and future-dated input before touching the output.
Every exported listing retains its source and verification time; hours and availability
are deliberately excluded so the directory cannot be mistaken for a live bed feed.
The export is directory information only, with 211/911 guidance. Validation cannot
prove a provider was contacted: review input provenance separately. The bundled sample
file cannot be exported. No reviewed directory, site deployment or public number exists.
A later browser UI must recheck timestamps at view time; a successful export does not
keep a snapshot fresh forever.

`web/directory.mjs` is a dependency-free browser-side reader for exported snapshots.
It rechecks snapshot and listing ages at view time (24 hours), rejects future/naive dates and impossible calendar dates (rather than letting JavaScript
normalize February 30 or 24:00 into another day),
invalid coordinates, duplicates, sample records and unsafe source links, and returns only
directory fields. Injected bed/open/hours claims are excluded. Category filtering is local:
no requests, tracking or paid API. Run its tests with `node --test tests/test_web_*.mjs`
(Node 18+). This is data logic, not a published website or an approved replacement for SMS.
A browser's clock can be wrong; later UI work must explain refresh failures, preserve safety
help, and handle refresh failures in long-open tabs. Source review is still required.

`nearbyResources(directory, {latitude, longitude, category, radiusMiles, limit})`
ranks a validated directory by straight-line great-circle distance, entirely on the
client. Defaults are 25 miles and 10 results; optional category filtering happens before
ranking. Coordinates stay local, ties use resource IDs, and no open/bed claims are added.
Distances are not walking routes, travel times or evidence a provider can accept someone.
Both nearby search and category filtering now recheck snapshot/listing age on every call.
A long-open tab cannot keep searching expired data: the caller must load and validate
a fresh snapshot after a refresh error. Only objects returned by `readDirectory` are
accepted, and clock rollback before the validation time is rejected. Search uses
`Date.now()` by default; tests may inject `now` (nearby options) or the third filter argument. This is tested search logic, not a deployed UI.

`web/directory-session.mjs` provides a UI-independent session controller for a later
page. It distinguishes loading, unavailable, ready, no matches, invalid search and
refresh-required states. Starting or failing a refresh clears old results; invalid
replacement data never falls back to a previously successful directory. Every state
read rechecks expiry, so a view can update after a tab sits open. Fresh replacements
reapply local search preferences. All states retain 211/911 guidance. The controller
performs no fetches, browser-location requests, storage or tracking; no UI/site exists.

`web/directory-loader.mjs` coordinates an injected snapshot reader with the session.
Only the newest refresh may install data or report failure; superseded requests are
aborted, and late responses cannot revive old results. Cancel clears results; dispose
also prevents future reads. It adds no endpoint, credentials, retries or polling. A
future UI chooses the reader; abort is best-effort,
so generation checks still protect against readers that ignore cancellation.

`web/snapshot-reader.mjs` supplies a bounded same-origin JSON reader for later wiring.
It omits credentials, refuses redirects, bypasses cache, requires JSON content type,
strictly decodes UTF-8, and caps streamed bytes at 1 MiB (or a lower configured limit).
Its default 10-second timeout settles even when a fetch or stream ignores cancellation.
The loader turns failures into unavailable state with safety guidance. No endpoint is
wired, no request is made merely by creating the reader, and no polling/retries, provider
contact or website deployment is included. Reading JSON does not verify its provenance.

`web/location-input.mjs` turns typed text into search coordinates for a later page.
`parseCoordinates` accepts only explicit decimal latitude,longitude and rejects
ambiguous strings rather than guessing. `parseLocation` additionally resolves a known
Twin Cities metro ZIP or city name through `web/zip-lookup.mjs`, an offline map of the
same county-grounded public-data centroids as the Python development geocoder (a
parity test keeps the two identical). A ZIP resolves to its approximate centroid, never an
exact address; unknown places, partial addresses and unmapped ZIPs are rejected so the
page asks again instead of silently searching the wrong area. No network, GPS request
or storage is involved.

## Liveness versus configuration readiness

`GET /health` is a process liveness check, not evidence that the service can safely
send referrals. `GET /ready` returns 503 until offline configuration checks pass:
production mode, a nonempty nonsample/current resource snapshot, Twilio token, trusted
HTTPS origin, durable-consent table/salt configuration, and a nondevelopment geocoder.
It returns only boolean checks, not secret values, table names, phone numbers or addresses,
and uses `Cache-Control: no-store`.

A 200 response means `configuration_ready`, not public-launch approval. The response
always states `external_dependencies_verified: false`: it does not contact AWS/Twilio,
verify resource provenance, test the phone line, or confirm the final notices/support
route. Run those checks separately before launching. The current bundled prototype
returns 503 for readiness even while health returns 200.

## Validated resource snapshots

`load_resources()` reads the development fixture by default. Set `SHELTERLINK_DATA_PATH`
to a reviewed JSON snapshot or pass a path directly to the loader. A snapshot must be
an array of records with unique IDs. The whole snapshot is rejected if any record is
invalid; there is no silent partial import. Verification timestamps must include a
timezone, and identity/address/source fields cannot be blank.

Records without `is_sample` default to `true`. Only explicitly reviewed records should
set it to `false`; that field is an operator assertion, not automatic provider verification.
Production continues to reject empty snapshots or any snapshot containing sample records.
Sample availability is always `unknown`, even with a fresh timestamp.

Weekly hours use weekday keys 0 (Monday) through 6 (Sunday), and zero-padded `HH:MM`
intervals. Start must be before end; `24:00` is allowed only as an end time. Represent
an overnight schedule as two intervals on adjacent weekdays, for example Monday
`22:00` to `24:00` and Tuesday `00:00` to `02:00`. End times are exclusive.
An invalid snapshot stops startup rather than falling back to an old or sample directory.
This loader does not fetch or verify provider data; the bundled records remain samples.

## Safety and data quality

A directory can cause harm if it presents old hours or guessed bed availability as current. Every
resource record therefore carries its source, last verification time, and availability status.
Unknown availability stays unknown. The `open_now` filter excludes sample and stale hours,
and SMS uses `hours vary` instead of `open` when hours have not been freshly verified.
The first production release will add official/provider data,
expiration rules, and a human correction path before any public launch.

## Roadmap

- [x] Normalized resource model and proximity search
- [x] SMS webhook and compact replies
- [x] Tests for ranking, filters, parsing, and TwiML
- [ ] Import verified Minneapolis, Hennepin County, Saint Paul, Ramsey County, and 211 resources
- [x] Add a 24-hour freshness policy that downgrades stale availability to unknown
- [ ] Add provider-reported availability feeds
- [ ] Add scheduled ingestion, deduplication, and change history
- [x] Validate Twilio webhook signatures
- [x] Handle STOP/START/HELP keywords
- [x] Implement DynamoDB opt-outs with local contract and failure tests
- [ ] Deploy and verify durable opt-outs across real Lambda instances
- [x] Package API Gateway HTTP API and Lambda handler with local smoke tests
- [ ] Deploy API and SMS webhook on AWS
- [ ] Build an outreach-worker dashboard
- [x] Add Spanish and Somali response templates
- [ ] Add Hmong response templates and community language review

# Curated seed source review

Reviewed November 15, 2026. This is a local-test directory, not a launched
referral service. Source-page checks establish published service/contact facts,
not available beds, walk-in eligibility, intake acceptance or a live response.
The seed retains empty hours and unknown availability. Its 24-hour freshness
gate still applies. Coordinates were not newly geocoded in this review.

Displayed provider links now use the reviewed service/location page instead of
a generic homepage where one is known. People Serving People's record names
Possibility Place, the actual shelter at the recorded address.

| Record | Official source and contact scope |
| --- | --- |
| Higher Ground Minneapolis | [Provider page](https://cctwincities.org/services-and-locations/adult-emergency-shelters/higher-ground-minneapolis-shelter/): 165 Glenwood Avenue North; (612) 204-8200 is the Hennepin Shelter Hotline, not a direct bed-availability line. |
| Higher Ground Saint Paul | [Provider page](https://cctwincities.org/services-and-locations/adult-emergency-shelters/higher-ground-saint-paul-shelter/): 435 Dorothy Day Place; (651) 266-1050 is Ramsey County's Shelter Entry & Diversion Team. |
| Mary F. Frey Opportunity Center | [Provider page](https://cctwincities.org/services-and-locations/adult-emergency-shelters/mary-f-frey-minneapolis-opportunity-center/): 740 East 17th Street; (612) 204-8300; showers listed. Center opening hours are not asserted as shower service hours. |
| People Serving People - Possibility Place | [Locations page](https://www.peopleservingpeople.org/our-locations/): emergency shelter at 614 South 3rd Street; (612) 332-4500. Same street as the seed's normalized 614 3rd Street South. |
| Saint Paul Opportunity Center | [Provider page](https://cctwincities.org/services-and-locations/adult-emergency-shelters/richard-m-schulze-family-foundation-saint-paul-opportunity-center/): 422 Dorothy Day Place; (651) 404-6407; three hot meals per day, not meal-specific serving times. |
| Sharing & Caring Hands | [Provider homepage](https://sharingandcaringhands.org/): 525 N 7th Street; (612) 338-4640; meal service described. Homepage retained because it is the reviewed source. |
| Simpson Community Shelter & Apartments | [Shelter page](https://simpsonhousing.org/simpson-community-shelter-apartments/): current building on the original 2740 1st Avenue South site; 2026 opening narrative. (612) 874-8683 is the published general office contact, not verified intake. Occupancy narrative is not current bed availability. |
| Bethel Hotel Men's Shelter | [Food and shelter page](https://www.ugmtc.org/programs/food-shelter/): emergency shelter at 435 University Ave E; intake described as 24/7, not a guaranteed bed. [Contact page](https://www.ugmtc.org/who-we-are/contact/): (651) 292-1721 is Men's Programs. |

No fee, eligibility or intake promise is added. Higher Ground Minneapolis also
lists a paid Pay-for-Stay option alongside no-fee beds; the seed does not claim
that every option is free. Call the listed route for current conditions.
