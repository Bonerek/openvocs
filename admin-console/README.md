# OPENVOCS administration

Standalone FastAPI REST API, local English browser UI and MariaDB configuration
workspace. The management application currently runs on Windows. It can later be
packaged separately from the voice server. All runtime UI assets are local; there
is no internet dependency, recording or transcription.

## Run on Windows

1. Install Python dependencies from `requirements.lock` into `.admin-venv`.
2. MariaDB is reached **directly** at `10.80.128.252:3306`. No database tunnel is
   needed. The database account must permit the management computer as its source.
3. The current development setup uses SSH transport for WebSocket and host-agent
   traffic. Keep this command running:

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18443:10.33.64.40:443 -L 127.0.0.1:11080:127.0.0.1:10080 root@silo1.ref.ops.esa.int
```

4. Keep secrets in ignored `admin-console/.local.json`, using this structure:

```json
{
  "database_url": "mysql+pymysql://USER:PASSWORD@10.80.128.252:3306/openvocs?charset=utf8mb4",
  "admin_token": "GENERATE_A_LONG_RANDOM_BOOTSTRAP_KEY",
  "bootstrap_enabled": true,
  "initial_admin": {"username": "admin", "password": "GENERATE_A_RANDOM_PASSWORD_AT_LEAST_12_CHARACTERS"},
  "voice_node": "silo1",
  "profiles_enabled": true,
  "openvocs": {
    "protocol": "rc",
    "url": "wss://silo1.dev.esoc.esa.int/api",
    "user": "VOICE_ADMIN",
    "password": "VOICE_PASSWORD",
    "control_role": "PERMITTED_VOICE_ROLE_ID",
    "connect_host": "127.0.0.1",
    "connect_port": 18443,
    "allow_self_signed": false
  },
  "agents": {
    "silo1": {"url": "http://127.0.0.1:11080", "token": "MATCH_THE_HOST_AGENT_TOKEN"}
  }
}
```

Select `protocol: "rc"` for OPENVOCS 3.0.1. The console translates logical
operations into `db_*`, `monitor_*` and `sip_*` events and normalizes database
responses; its REST API is unchanged. Omitted protocol means `legacy` for 2.6.3.
Unknown protocol names fail explicitly. See [RC migration](../RC-MIGRATION.md).

Use `ca_file` for a private CA. `allow_self_signed: true` is an explicit development
exception for the existing certificate. The deployed voice WebSocket endpoint is
`/api`; `/app/vocs/` is the operator webpage.

5. With the administration stopped, run the migrations once:
   `.admin-venv/Scripts/python.exe admin-console/migrate.py upgrade`.
6. Run `./admin-console/start.ps1` and open http://127.0.0.1:8090. This workspace
   already has an independent console account; its initial credentials are recorded
   under `initial_admin` in the ignored local file. On a fresh database, use the
   bootstrap access key to create the first individual administrator account.
   Migration scripts do not create or reset accounts or passwords.

The application binds loopback only. The bootstrap key remains available for
initial recovery; disable `bootstrap_enabled` after verifying individual admin
accounts. `#key=...` is removed immediately and retained only in session storage.
Do not expose the development HTTP listener publicly.

## Implemented capabilities

1. Native configuration export handles domain/project creation, deletion and scope
   changes; users, roles, memberships, loop permissions, native role/domain layouts
   and SIP gateway/line sets. Unknown imported JSON fields and original password
   hashes are preserved. Unsupported changes block export rather than silently
   producing partial configuration.
2. Frozen deployment plans show redacted differences, file lists, service restarts
   and service stops. The reviewed digest is required to apply or roll back.
   Both staging and activation detect drift. Backups, atomic file replacement,
   digest verification, auth readback and service health checks support automatic
   rollback on failure. A successful apply updates the imported baseline without
   overwriting newer database drafts.
3. A Linux host agent reports CPU, memory, disk, uptime, interface byte/error
   counters and per-service PID/CPU/memory/state/restart counters. Allowlisted
   service start/stop/restart, the last 100 journal lines and mixer process counts
   can be controlled from the UI. Process CPU may exceed 100% on multiple cores.
4. Thirty-second monitoring samples are kept for seven days. CPU, memory, disk,
   mixer capacity and availability alarm rules have active/cleared transitions,
   acknowledgements and history. Missing or stale data is not shown as zero.
5. Mission profiles have loop assignments, user/role availability and a visual
   paginated layout editor. The operator client offers a profile selector. It
   intersects the profile with the backend role permissions, never grants access,
   stops active loop connections before switching and cancels on failure. Profile
   page/listening state/volume are local browser preferences; restored transmit
   selections are downgraded to listening. Backend `state.json` stays unmanaged.
6. Independent console accounts provide admin, operator and viewer roles. Opaque
   sessions expire after eight hours; only their hashes are stored. Passwords use
   PBKDF2-HMAC-SHA256 with random salts. Audit records identify the administrator;
   login throttling and protection of the last enabled admin are included.

The sidebar is fixed with collapsible logical groups. Native identifiers remain
unchanged; long IDs are abbreviated and available in tooltips. New loop forms
suggest unused multicast addresses from `239.2.0.1` through `.100`, with port 3000.
Existing addresses outside that pool remain valid. Duplicate multicast addresses
are rejected by the API.

## Host agent installation

`agent.py` uses only the Python 3.6+ standard library. On silo1 it is installed at
`/home/openvocs/admin-agent/agent.py` and runs as `openvocs-admin-agent.service`.
Its private directory and token configuration are root-only. The agent binds
`127.0.0.1:10080`; Windows reaches it through the SSH forward above. Example config:

```json
{
  "host": "127.0.0.1", "port": 10080, "token": "GENERATE_A_RANDOM_TOKEN",
  "runtime": "/home/openvocs/runtime",
  "webroot": "/home/openvocs/openvocs/src/HTML",
  "storage": "/home/openvocs/admin-agent/jobs",
  "mixer_limit": 128
}
```

It needs root for the fixed systemd operations and ownership-preserving writes.
Its endpoints require its bearer token and reject paths outside the allowlist.
Allowed targets are the five runtime JSON files, auth `config.json` documents,
`gateways/ID/sip.json`, and the presentation manifest `mission_profiles.json`.
`state.json` is never a target. Job backups contain credential hashes: protect
and retain them as configuration backups.

`openvocs-sip@.service` is the installed template for additional gateway processes.
It reads `/home/openvocs/runtime/gateways/INSTANCE/sip.json`. Adapt the paths when
installing on another host. Service activation is part of an explicit deployment;
installing the template does not start an additional gateway. Gateways sharing a
host must use nonconflicting SIP bind endpoints and media/RTP ports. Multiple
lines should normally share one gateway and its SIP listener.

Mixer process resizing is a **runtime** operation and does not change boot-time
enablement. Registered logical mixer slots come from the voice backend and are
not the same as the number of systemd mixer processes. Stopping processes can
interrupt sessions and requires the confirmation shown in the UI.

## Import, export and deployment

`import_native.py ARCHIVE.zip` imports a protected capture containing five service
JSON files and auth domain/project configurations. It retains complete native
source documents and bindings. It rejects unmanaged state and conflicting
baselines. Legacy `bootstrap.py` is a read-only entity import; prefer native import
for round-trip export. Never commit import archives or credentials.

Saving a form updates MariaDB only. Native JSON preview validates the entire
export; downloaded bundles include native credential hashes. Configuration
snapshots preserve all workspace entities and native sources internally. The
mission presentation manifest has its own `/api/v1/profiles/manifest` endpoint and
is included automatically in deployment plans when `profiles_enabled` is true.

Prepare a plan in Deployments, inspect its file differences and service effects,
then apply that frozen plan explicitly. Auth-only changes use WebSocket `load`;
service JSON changes restart the affected service. Plans are node-specific;
remote SIP node configs are exported under `nodes/NODE/gateways/ID/sip.json` and
sent only to the matching agent. A full source baseline is required for the voice
node. Scope and service changes are not interchangeable with user state.

Rollback restores the preceding files and their previous service activity, checks
for external changes and reloads auth if necessary. Restore the most recent
applied plan first. Interrupted jobs are marked `recovery_required` on startup;
inspect their events and use explicit rollback. Jobs are not automatically resumed
after an administration process crash. Keep the administration app running until
an operation finishes. The current single-process development server does not
provide a separate durable job worker or high availability.

On this installation the 36 loop ports were already unified to 3000 by an earlier
applied plan. The example `ESOC Operations` profile preserves the existing User
layout and contains all 36 loops. Its presentation manifest is activated without
restarting voice services. Existing operator pages need a reload to load the new
profile module; the default remains All permitted loops.

## Data and API

`adm_` tables store configuration, native sources, snapshots, audit, accounts,
sessions, deployments, monitoring samples and alarms. Alembic manages the schema
through versioned migration files. Application startup only checks the database;
it never creates tables or alters columns. See the migration procedure below.
Node/interface/spacecraft inventory remains management metadata unless a native
mapping exists; no host network configuration is applied.

The REST OpenAPI reference is at `/docs`. Requests use `X-Admin-Token` with a login
session token. `/api/v1/auth/login` is the unauthenticated login endpoint. GET is
available to viewer; operator additionally acknowledges alarms and operates SIP;
admin manages configuration, accounts, deployment and host control. Console users
are separate from OPENVOCS operator users. OPENVOCS user passwords are write-only
PBKDF2-HMAC-SHA3-512 hashes with workfactor 60000, checked against the actual C
library on silo1. Plaintext passwords and native hashes/salts are not exposed in
ordinary responses, previews or audit. Runtime JSON downloads and private backups
necessarily retain native credential hashes.

## Verification

```powershell
.admin-venv/Scripts/python.exe -m pytest admin-console -q
```

Tests use isolated SQLite and temporary filesystem fixtures. They cover optimistic
concurrency, references, native round trips and scope changes, password handling,
RBAC/audit, mission layouts, alarm transitions, drift, frozen activation, runtime
readback, failure rollback and preservation of newer drafts. Browser checks cover
individual login, all new screens, profile permission intersection and safe
fallback. Live monitoring and presentation-only activation were checked separately;
simulated failures do not alter live voice services.


## Database migrations and future updates

The frozen initial schema is in `migrations/schema_0001.py`. Revision
`0001_initial` creates missing tables or adopts a validated legacy installation;
`0002_user_project` adds `adm_users.project_id` and its foreign key if absent.
Already existing columns, rows, IDs and credential hashes are retained. The
current deployed database is at `0004_sip_rtcp_mux`.

Two tracking tables are managed separately from application configuration:

- `adm_schema_version`: the revision reached by Alembic.
- `adm_schema_revisions`: applied revisions, source checksums and UTC timestamps.

Run these commands from the repository root; paths do not depend on the working
directory when invoking `migrate.py` by its full path:

```powershell
.admin-venv/Scripts/python.exe admin-console/migrate.py status
.admin-venv/Scripts/python.exe admin-console/migrate.py history
.admin-venv/Scripts/python.exe admin-console/migrate.py check
```

`status` shows the revision and recorded checksums. `check` also validates the
actual tables, column types/nullability, primary keys, foreign keys, unique
constraints and required indexes against the current application model. The same
check runs during application startup. `/api/v1/database/schema` exposes version
status to authenticated administrators and viewers.

### Updating an installation

1. Stop the **administration backend** and any other process writing its database.
   The OPENVOCS voice services do not need to stop for these administration-only
   schema migrations. Preserve the previous application release for recovery.
2. Install the new release and its pinned `requirements.lock` dependencies.
3. Run the explicit upgrade command:

```powershell
.admin-venv/Scripts/python.exe admin-console/migrate.py upgrade
```

4. Run `migrate.py check`, then start `./admin-console/start.ps1`.

On an existing MariaDB installation, upgrade first creates a compressed SQL backup
in ignored `admin-console/.backups/migrations/`. `--backup-dir PATH` selects another
private backup location. The runner restricts backup-directory access to the
current Windows account (or mode 0700 on Linux), takes a consistent data snapshot,
and includes every existing `adm_` table's DDL and rows. JSON and quoted text are
escaped by the database driver. Native credential hashes are present in this
private backup. Migration is aborted if backup creation fails. A fresh, empty
database has no previous data and needs no backup. An already-current database
is checked without creating another backup or changing its migration history.

MariaDB upgrades serialize using a database-scoped advisory lock. Unknown schemas,
unknown/newer revisions, orphaned legacy user-project references and edited applied
migration sources are rejected. The first transition of the actual installation
was verified by comparing counts and content hashes of all 32 existing tables;
all 1,358 existing rows were unchanged. That verification report is next to its
SQL backup. Subsequent normal monitoring and user operations continue changing
application data as usual.

### Adding the next migration

Create an explicit revision skeleton, then edit its `upgrade()` operation and the
application model together:

```powershell
.admin-venv/Scripts/python.exe admin-console/migrate.py revision --message "describe schema change"
```

Use Alembic `op.add_column`, `op.create_table`, `op.create_index`, and the appropriate
constraints; include explicit data backfill when needed. Test both an empty database
and an existing installation with representative rows. Do not import the mutable
application metadata into an old revision. Do not edit already released revision
files or the frozen baseline: their stored checksums are verified before any
further upgrade. Add a new revision for corrections. `start.ps1` deliberately runs
only `check`; a restart must not silently apply new schema changes.

### Failure and recovery

MariaDB DDL can commit implicitly, so an entire multi-revision upgrade is not one
atomic transaction. Completed revisions and their checksums are retained. The
initial revisions tolerate their known partially completed DDL so an explicit retry
can finish after the cause of failure is resolved; future revisions should have the
same restartable behavior where practical. The test suite simulates an exception
after MariaDB DDL, verifies that the incomplete revision is not marked applied, and
then verifies a successful retry. SQLite migration transactions are tested too.
An unrecognized partial legacy adoption requires inspection rather than automatic
stamping. The application stays stopped if a migration/check fails.

Automatic downgrade is intentionally unavailable because removing columns can lose
configuration. To return to an older release, decompress the pre-upgrade `.sql.gz`
and restore it into an **empty** MariaDB database with a database client, while the
administration is stopped. Preserve the failed database and backup for diagnosis.
Point the matching previous application release at the restored database, verify
its schema and then restart it. A backup from before initial version adoption
belongs to the previous unversioned application. Do not import a pre-upgrade dump
over a running installation or assume that dropping a newly added column restores
its previous data.

The default test run uses isolated SQLite databases and skips the optional real
MariaDB test. To run that test, explicitly provision two empty disposable schemas:
`openvocs_migration_check_SUFFIX` and `openvocs_migration_restore_SUFFIX`, grant a
test account access, and set `OPENVOCS_TEST_MARIADB_URL` to the first database URL.
`test_mariadb_migrations.py` refuses application database names and clears the two
disposable schemas on completion. It covers fresh creation, populated legacy
upgrade, actual SQL backup restoration, JSON/FK reflection and recovery from
partially committed MariaDB DDL. These paths were also run against MariaDB on
silo1 independently of the live `openvocs` database.


## Voice-server network access on silo1

The operator client is available at both:

- https://silo1.ref.ops.esa.int/app/vocs/ (`10.80.128.252`)
- https://silo1.dev.esoc.esa.int/app/vocs/ (`10.33.64.40`)

Direct https://10.80.128.252/app/vocs/ also works. Directory GET/HEAD requests
without the final slash now return an HTTP 301 redirect, preserving the query
string. This fixes the old connection-close behavior for `/app/vocs` and other
static application directories.

`vocs.json` binds HTTPS to `0.0.0.0:443`; all three names have runtime webroot/TLS
domain entries. The existing certificate already contains the two FQDNs and
`10.80.128.252`. The client derives `wss://<current-host>/api` from its page origin,
so neither operator nor legacy administration clients require a fixed-host change.

`ice.json` binds the multiplexed media socket to `0.0.0.0:50000/UDP`. The patched
ICE library advertises active concrete IPv4 addresses and recognizes each local
address in STUN responses; advertising `0.0.0.0` as a candidate does not work in
browsers. See `src/service/ov_mc_ice_proxy/README` for the behavior. The internal
mixer address, SIP configuration and multicast settings were left unchanged.

Configuration, source and previous shared-library backups for this change are in
`/home/openvocs/runtime/backup-dual-network-20261130-121035` on silo1. Builds were
staged in separate library directories and installed by atomic replacement.
The two changed service configurations were synchronized into the administration
workspace and native export baseline without overwriting independent draft edits.
Browser verification covered all three URLs, test-user authorization, 36 rendered
loops, connected ICE/DTLS and increasing inbound/outbound RTP counters. It verifies
media transport, not a subjective live microphone listening test.


## SIP transmit packetization

Migration `0003_sip_ptime` adds `adm_sip_gateways.ptime_ms` with the existing
20 ms default. It preserves all other gateway values and rows. The new field is
available under **SIP gateways → SIP TX packetization (ms)**, accepts 10–120 ms in
steps of 10, and is exported as gateway-level `"ptime_ms": 20` in `sip.json`.
All lines in one gateway share that setting. A missing native field still means
20 ms, and an imported legacy document without it round-trips without adding an
unrequested field. Clearing the stored override removes it from native JSON and
returns to the 20 ms module default.

The deployed gateway now sets its G.711 codec packetization and advertises it in
audio SDP `a=ptime`. Internal OPENVOCS Opus remains mono/48 kHz in 20 ms blocks.
Saving a form is a draft edit; applying the reviewed deployment restarts the SIP
gateway and interrupts its active calls. Addresses, ports and retries are separate
settings. The current silo1 gateway is deployed at 20 ms.

`src/service/ov_sip_gateway/README.md` contains the full fixed-value inventory,
including jitter buffering, Opus bitrate, multicast TTL, resource bounds and
implementation/PJSIP limits. The isolated transport test verified PCMU and PCMA
at 10, 20, 30, 60 and 120 ms, including the actual G.711 payload sizes and RTP
timestamp steps. It uses loopback and does not call the external Asterisk.


## SIP media diagnostics and fixed RTP pairs

**SIP → SIP media diagnostics** reads current gateway status through the existing
OPENVOCS WebSocket bridge. Refresh shows per-line state, peer, negotiated codec,
actual TX packetization, local/remote RTP endpoints, resolved multicast, packet
counts, RX loss and jitter. **Details** also includes RTCP endpoints, actual
received sources, RTCP mux, RTT, bridge frame counters and PCM queue depth.

Draft values from MariaDB are labeled separately from live values. Gateway
identity (SIP host/port) and line identity must match before live metrics are
associated with a draft line. Older gateways without detailed media status show
unknown metrics. Inactive stream measurements are unknown; retained bridge
counters and multicast explicitly identify their scope. Monitoring does not
place, answer or terminate calls, change configuration or record audio.

A SIP line now reserves exactly two UDP ports: even RTP and RTP + 1 for RTCP.
Validation accepts an even base from 1024 to 65534 and rejects pair collisions
with other lines, SIP listeners or mixer-return sockets. RTP ports are required
explicitly in the form and native JSON, including disabled lines. There is no
automatic allocation for a new line. The four silo1 lines now use explicit bases
8000, 8002, 8004 and 8006. The obsolete gateway-level RTP base is removed on export.
Deploying the gateway executable requires a SIP service restart and interrupts
its active calls; saving draft port settings alone does not activate them.


Migration `0004_sip_rtcp_mux` adds per-line **RTCP multiplexing** with server
default `no`, preserving existing port values and rows. Port renumbering on silo1
is a separate audited configuration edit, not part of the schema migration.
The English editor offers `no`, `yes`, `auto`. `auto` negotiates one-port RTP/RTCP
and falls back to two ports; `yes` rejects or terminates a call that cannot
negotiate mux. Default `no` keeps separate RTP/RTCP. The policy is imported and
exported as line-level `rtcp_mux` in `sip.json`; omission means `no`.

PJSIP still reserves a fallback socket at RTP + 1 even when `yes` is configured.
The shared port applies to media traffic, not elimination of that bound socket.
Keep both ports free. Diagnostics distinguish draft policy, running policy and
actual negotiated RTCP mux. Applying changes restarts only the SIP gateway and
briefly interrupts its calls; saving a form alone does not activate the change.


## Form field help

Every configuration field has a compact question-mark button with English help.
Click it, or focus it and press Enter/Space, to expand the explanation below the
field. Press Escape to close the explanation while keeping the form open. Hover
also shows the explanation through the browser tooltip. Help buttons do not
submit forms or toggle checkbox values, and remain usable for disabled fields.

The shared local `static/field_help.js` catalog covers all entity editors,
login/recovery, operator password changes, administrator accounts, deployment
review, monitoring controls and the mission layout editor. Reference fields,
units, defaults and SIP/network settings have contextual explanations. Adding a
new field also requires an English help entry. This is a static UI change; no
database migration or voice-service restart is needed.


## Mixer registrations and reconnect repair

The overview reads the backend's mixer registration count; Servers & services
shows actual mixer processes. Each `ov_mc_mixer` process owns one mixer and
should have one control connection/registration. Duplicate connections are not
additional audio capacity. A discovered core I/O bug scheduled reconnect both
in EOF/close/error handlers and again in `connection_free`, doubling registrations
after disconnects. The repair leaves established-connection reconnect scheduling
in `connection_free` only, for both TCP and TLS. Initial connection failure retry
is preserved. Existing duplicates must be cleared by restarting affected mixer
processes after installing the fixed shared core library.

`src/lib/ov_core/src/ov_io_reconnect_test.c` uses isolated loopback TCP disconnects
and TLS handshake resets. Four connection rounds must each produce one accepted
connection, with no growth after three reconnects. Build its normal test target
and run `build/test/ov_core/ov_io_reconnect_test.run`; it does not contact the
production manager. The original implementation fails the regression; the fixed
implementation retains one connection per client.


Upstream branch review on 2026-11-30: `main` (2.6.3) retains duplicate scheduling
in TCP EOF, TCP close/error and TLS close/error. `development` and `aes` contain
partial fix 337d159 but still duplicate TCP close/error reconnects. Current
`release_candidate` and `cleanup` use only the destructor scheduling path for all
three cases. The deployed minimal fix is published as a main-based backport with
regression tests at `Bonerek/openvocs`, branch `codex/fix-duplicate-reconnect`,
commit `0ea3bdbfea7d9c687bc1b2b474e073c6907c0999`.
The 3.0.1 release candidate includes the reconnect repair. This tree ports the
administration bridge, custom SIP actions, mission profiles, volume controls and
multiple-interface ICE support onto RC. Do not apply the old main-only core patch
on top of RC. See [RC migration](../RC-MIGRATION.md) for deployment settings and
validation details.
