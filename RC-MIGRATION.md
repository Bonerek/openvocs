# OPENVOCS 3.0.1 RC integration

Base: upstream `release_candidate`, commit
`6fb8e407e7b6ba6888adaf2166954daebdbae707`.
The operator client and standalone administration now use the RC API.

## Runtime configuration

The voice service uses RC's `ov_io` HTTPS listener and event broker. TLS domain
documents retain `name`, `path` and `certificate.file/key`. Point `path` to this
tree's `src/HTML` and `io.domain.path` to the domain-document directory.

`vocs.domain` enables the primary `/api` endpoint. Explicit additional TLS
domains can be enabled using:

```json
{
  "vocs": {
    "domain": "voice.example.org",
    "websocket_domains": ["voice-alias.example.org", "192.0.2.10"],
    "mixer": 0,
    "events": {"host": "127.0.0.1", "port": 44444, "type": "TCP"},
    "session": {"path": "/var/lib/openvocs/sessions"},
    "password": {"path": "/etc/openvocs/broker-password"},
    "recorder": {"amount": 0}
  },
  "webserver": {"socket": {"host": "0.0.0.0", "port": 443, "type": "TCP"}}
}
```

This is a fragment to merge into the full configuration. Every alias must have
a corresponding TLS domain document. Invalid aliases stop startup rather than
silently leaving a WebSocket endpoint without an event handler.

The broker password file is a separate private service credential, independent
of operator password hashes. Create writable session and database directories
owned by the service user. RC uses `db.timeout.ldap_request_usec`.

On silo1 the source tree is `/home/openvocs/openvocs-rc`, active runtime is
`/home/openvocs/runtime-rc`, and six externally managed systemd mixer instances
provide capacity. `mixer: 0` prevents RC spawning extra mixers; `recorder.amount: 0`
prevents recorder processes. Existing loop definitions and four SIP modes are
retained; volatile user state and session files start fresh. All multicast
ports are 3000. SIP media uses explicit pairs 8000/8001 through 8006/8007.

The Windows administration runs from `admin-console` in this tree, with its own
`.admin-venv`, ignored `.local.json`, `openvocs.protocol: "rc"` and the clean
MariaDB database `openvocs_rc`. Apply the four existing immutable migrations
before starting it. The host agent's runtime/webroot must point to the RC paths.
No configuration credentials, production password hashes or private TLS keys
belong in this repository.

## Retained extensions

- One SIP gateway with four independently configured incoming/outgoing modes,
  explicit media ports, packetization and RTCP multiplexing policies.
- Permission-checked `sip_action` and call/loop binding checks.
- Inline SIP controls, shared vertical volume popovers and percentage labels.
- Mission profiles using RC's `ov_db.js` collection helpers.
- Multiple concrete ICE candidates when binding the proxy to a wildcard address.
- Directory GET/HEAD redirects to preserve relative operator-client assets.
- Independent administration REST API, MariaDB migrations, deployment review,
  monitoring, host agent and audit history.

The RC core already includes the duplicate-reconnect fix. Its loopback regression
test is retained without reapplying the old core patch. An additional RC defect
in the initial-input watchdog is corrected: the timeout comparison was reversed,
so connections younger than the timeout could be closed. Boundary tests cover
new, expired, active and listener connections.

## Validation

The RC core and SIP gateway build on silo1. Console tests, ICE candidate tests,
fixed-port SIP calls, RTCP policy negotiation, packetization, native configuration
round-trip, authenticated RC database reads/save and a real administrative
deployment are checked independently. Browser checks cover operator/admin login,
36 loop widgets, no JavaScript errors and bidirectional WebRTC RTP counters.

The upstream `ov_io_test.run` has a stale connection assertion: it expects a
nonnegative synchronous return from `ov_io_open_connection`, while RC queues
the connection and returns -1. Its directory-location regression and listener
tests pass after locally refreshing expired upstream test certificates. This
test-suite limitation is separate from the live reconnect regression and the
browser WebRTC checks. Generated test certificates are local test artifacts.
