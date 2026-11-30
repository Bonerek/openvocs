# OPENVOCS SIP gateway

One Linux process and one SIP/UDP listener serve multiple configured lines.
Every call has an independent media bridge, mixer identity and RTP/RTCP ports.
SIP uses PCMU or PCMA at 8 kHz (PCMU preferred), OPENVOCS uses mono Opus/48 kHz.
PJSIP handles SIP transactions, RTP and resampling. No REGISTER/password or
server sound device is required.

## Modes

| mode | Behavior | Operator actions |
|---|---|---|
| incoming_auto | Accept configured extension after mixer allocation | None |
| incoming_manual | Send 180 and wait for operator | Answer, reject, hangup |
| outgoing_auto | Dial fixed target; retry after failure, timeout or remote BYE | None |
| outgoing_manual | Dial fixed target on request; no retry | Call, cancel, hangup; no dial pad |

One call per line. Busy incoming gets 486; unknown/disabled extensions get 404.
Manual incoming reserves a dialog but no mixer until answered. The first answer
wins; concurrent answers get 409. Reject/CANCEL/BYE/failure/timeout/shutdown and
backend loss release resources. Automatic lines reject all operator actions.

## Build

Dependencies: C++14, pkg-config, libopus development files, PJSIP/PJSUA 2.15.1,
nlohmann-json 3.11.3. Observe upstream licenses. These optional dependencies are
not required by the normal OPENVOCS build. PJSIP on silo1 was built using:

```sh
./configure --prefix="$HOME/.local" --disable-video --disable-sound \
  --disable-libwebrtc --disable-ffmpeg --disable-v4l2 --disable-openh264 \
  --disable-sdl --disable-opus
make dep && make -j2 && make install
```

Install nlohmann/json.hpp under $HOME/.local/include, then:

```sh
source env.sh
export PKG_CONFIG_PATH="$HOME/.local/lib64/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
make -C src/service/ov_sip_gateway all test
```

Binary: build/bin/ov_sip_gateway. This service is separate from the root build.
The operator API requires the changes in ov_vocs_api.inc, ov_mc_backend_sip.c and
ov_mc_backend_sip.h: rebuild libov_vocs and restart openvocs-main when first
installing it. Later gateway config changes only require a gateway restart.

## Configuration

config.example.json has four disabled lines with placeholder loop UUIDs.
four-modes.example.json has real example loop UUIDs on silo1. production-lines.json
records the four deployed lines. Old loop_id/inbound_loop_id configs are accepted
as outgoing_manual/incoming_auto for compatibility.

Global: backend_host/backend_port (normally 127.0.0.1:10001), sip_host/sip_port
(bind and advertised SIP address), multicast_interface (LOCAL NIC address),
media_host/media_port (local mixer return bind/advertised address and port base),
media_source_host (trusted mixer source IPv4, default 127.0.0.1). RTP ports are
required explicitly on each line. Legacy configs without `lines` must provide
`rtp_port` and, if inbound is enabled, `inbound_rtp_port`.
Each lines entry has id, loop_id, mode, enabled and extension (incoming) or
target_uri (outgoing). dial_number optionally aliases the fixed target. The web
sends destination=configured; arbitrary destinations are rejected.

| Per-line parameter | Default | Meaning |
|---|---|---|
| retry_delay_seconds | 5 | Delay after cleanup before outgoing_auto retry |
| dial_timeout_seconds | 30 | Maximum outgoing setup time |
| answer_timeout_seconds | 60 | Maximum manual incoming wait |
| media_port | global base + 2 * line index | Mixer return UDP port |
| rtp_port | Required, no automatic allocation | Fixed even RTP port; fallback RTCP is RTP + 1 |
| rtcp_mux | no | no = separate ports; auto = negotiate; yes = require multiplexing |

Delays/timeouts must be 1..86400 seconds. Duplicate ids, loops, extensions and
mixer ports or overlapping port ranges are rejected. All line accounts share
one SIP transport. Disable an automatic line with enabled=false and restart;
there is deliberately no pause/hangup operator button.

For the existing same-host deployment, keep media_host and media_source_host at
127.0.0.1. To run the gateway separately, set backend_host to the OPENVOCS server,
sip_host and media_host to the gateway's reachable local addresses, and
multicast_interface to its local multicast NIC address. Set media_source_host to
the source IPv4 of the mixer returning audio (which may differ from backend_host).
Only that exact source is accepted, not every address on the network. The source
must be a numeric unicast IPv4; wildcard, broadcast and multicast are rejected.
The OPENVOCS vocs.sip.socket.manager listener must be reachable from the gateway
(currently it binds 127.0.0.1:10001); expose it only on the intended private network
and allow the gateway to connect. Permit mixer UDP return traffic to media_host
and the configured per-line media_port values. No mixer or multicast design change
is required. Restart the gateway to apply configuration changes.
Multicast group/port comes from OPENVOCS by loop UUID, not from sip.json. Injected
SSRC equals the mixer's excluded source, preventing return of the caller's voice.

The installed PJSIP supports 4 simultaneous dialogs (PJSUA_MAX_CALLS), including
pending incoming calls; configured lines are limited by PJSUA_MAX_ACC. Each active
audio call needs a free OPENVOCS mixer. Four mixer processes currently share
capacity with web clients. Increasing either limit is a separate deployment task.

## Loop metadata and web API

Keep normal loop multicast/audio rights. sip.mode and sip.line_id select the new
widget; administration preserves them when other SIP settings are saved.
sip.roles=false permits incoming_manual answer/reject/hangup. For outgoing_manual,
true permits call/cancel/hangup and false permits ending a call. Automatic modes
have empty sip.roles. Use sip.whitelist=[]; dynamic permit/revoke does not alter
configured routing. Mode, extension and targets are managed in sip.json.

The widget displays disconnected, incoming, preparing, dialing, ringing, connected,
retry countdown, disabled or gateway unavailable independently of listen/TX state.
One shared poll runs per second. Incoming manual calls use inline Answer/Decline
icons in the loop tile, without a modal dialog. Handling by one operator updates
other operators on refresh. No dial pad is shown.

Authorized WebSocket requests (normal event UUID/client envelope required):

```json
{"event":"sip_call","parameter":{"loop":"LOOP_UUID","destination":"configured"}}
{"event":"sip_action","parameter":{"loop":"LOOP_UUID","call":"CALL_ID","action":"answer"}}
{"event":"sip_get_status","parameter":{}}
```

These are RC client event names; 2.6.3 used `call` and `list_sip_status`.
The separate TCP protocol between the SIP gateway and voice backend is unchanged.
Other actions: reject, hangup, cancel. Action response contains status.ok. Status
contains status.registered and status.lines keyed by loop UUID. Backend checks
role and actual call/loop binding; gateway enforces mode and serializes actions.
Legacy hangup also checks call/loop binding. Empty optional status strings are
omitted because the legacy OPENVOCS JSON reader rejects empty string values.

## Tests

make test covers JSON/RTP framing, destination restrictions, line normalization,
duplicate identifiers and overlapping ranges. Integration tests use real OPENVOCS
services and local SIP peers. They send tones: use unoccupied loops. Test-only
dependencies: Python 3.6-3.12 (audioop), Node 22+, libopus. Self-signed HTTPS is
accepted by the fixture. Set OV_TEST_PASSWORD for an existing test account.

```sh
export OV_TEST_PASSWORD='test-account-password'
python3 src/service/ov_sip_gateway/integration_test.py \
  --config /home/openvocs/runtime/sip.json --line incoming_manual \
  --url wss://silo1.dev.esoc.esa.int/api --user test \
  --role 14560077-55c9-204c-c5a4-7bc2012ae721 \
  --multicast 239.2.0.34 --multicast-port 3066 --incoming --manual --codec PCMA
```

--remote-hangup tests peer BYE; otherwise operator hangup. --reject and
--caller-cancel test pending cleanup. Incoming fixtures bind 5092/53004; outgoing
fixtures bind 5090/53000 and require temporary target sip:loop-test@SIP_HOST:5090
with dial_number=loop-test. Restore production config afterwards. Do not run two
gateways serving the same loops.

retry_test.py tests outgoing_auto after 486, answered call/BYE and timeout.
Temporarily use target sip:retry-test@SIP_HOST:5094, retry_delay_seconds=2 and
dial_timeout_seconds=2. It binds 5094/53008. Stop or restore gateway afterwards.

Validated on silo1: auto incoming, manual PCMU/PCMA audio, one winner in an answer
race, operator/peer hangup, reject/CANCEL cleanup, cross-loop denial, automatic
action denial, retry after busy/BYE/timeout and concurrent audio without self-echo.
Browser checks cover no dial pad, no automatic controls, inline Answer/Decline
icons without a modal, updates after another operator handles a call and unavailable status. Browser audio was
also pass on RC from Windows through the reference-network address: ICE reaches
connected and browser RTP counters increase in both directions. The browser
fixture uses a synthetic microphone without enabling loop transmission.

## silo1 deployment

Service: openvocs-sip.service, user openvocs. Config: /home/openvocs/runtime-rc/sip.json.
Sources: /home/openvocs/openvocs-rc/src/service/ov_sip_gateway/.
SIP: 10.80.128.252:5060/UDP. Backend: 127.0.0.1:10001.

| Loop | Mode | Extension or target | Multicast |
|---|---|---|---|
| SIP IN AUTO | incoming_auto | 801103 | 239.2.0.33:3000 |
| SIP IN MANUAL | incoming_manual | 801104 | 239.2.0.34:3000 |
| SIP OUT AUTO | outgoing_auto | 801101@10.80.128.82:5060 | 239.2.0.35:3000 |
| SIP OUT MANUAL | outgoing_manual | 802101@10.80.128.82:5060 | 239.2.0.36:3000 |

Loops belong to User and the normal admin operating role. Grid remains 6x5;
36 loops total. Incoming URI example: sip:801104@10.80.128.252:5060;transport=udp.

```sh
systemctl status openvocs-sip
journalctl -u openvocs-sip -f
systemctl restart openvocs-sip
```

The external Asterisk previously returned 488 for PCMU only. After PCMA support,
the deployed automatic line reached connected calls. Passive capture confirmed
RTP packets in both directions, and gateway logs recorded encoded/decoded Opus
frames on those calls. Human listening quality was not assessed in this test.

The original SIPin/SIPout loops and incoming extension 801102 were removed.
The four remaining lines retain their explicitly configured mixer/RTP ports.


## SIP packetization

The gateway-level `ptime_ms` setting controls requested SIP transmit packetization
for all lines in that gateway process. It defaults to **20 ms** when absent and
accepts integer values **10–120 ms in steps of 10 ms**. It is separate from the
internal 20 ms audio conference/Opus block size, which stays unchanged.

```json
"sip_port": 5060,
"ptime_ms": 20
```

The setting is available in the independent administration under SIP gateways as
**SIP TX packetization (ms)**. Saving the form updates MariaDB; reviewed deployment
exports the value to the corresponding gateway JSON and restarts that SIP gateway.
A restart interrupts its active calls; automatic outgoing lines reconnect according
to their configured retry delay. Manual editing of `sip.json` likewise requires a
gateway restart. This setting does not resize the received packets of the peer.

The media configuration sets `pjsua_media_config.ptime` and G.711 default codec
frames-per-packet. Offers and answers advertise `a=ptime:<value>` for audio. The
underlying PJSIP library handles incoming packetization and jitter buffering.
For G.711 mono/8 kHz, payload length is `8 * ptime_ms` bytes and consecutive RTP
packets' timestamps advance by the same number. For example: 20 ms = 160 bytes,
30 ms = 240 bytes. RTP/UDP/IP headers are additional. Smaller payloads increase
packet rate and header overhead; larger payloads increase packet accumulation
latency and the audio lost with a single missing packet.

Run the isolated loopback transport test on the host with PJSIP installed:

```sh
make test
make test-packetization
```

`packetization_probe` reuses the production codec/SDP configuration helpers.
The Python peer tests PCMU and PCMA at 10, 20, 30, 60 and 120 ms against real RTP
payload lengths and timestamp increments, while the conference clock remains
20 ms. Its SDP deliberately requests 20 ms to check the configured TX override.
It binds loopback and makes no OPENVOCS or external telephone calls.

## Current fixed values and implementation limits

These values remain in code; they are not implied to be adjustable in `sip.json`:

| Area | Current value | Location / purpose |
|---|---|---|
| Internal audio | Mono, 48 kHz, 16-bit PCM, 960 samples / 20 ms | `Media::init`, `put_frame`, PJSUA conference clock |
| Internal Opus RTP | Payload type 100, timestamp step 960 | OPENVOCS media contract |
| Opus encoder | 32 kbit/s, VOIP application | `Media::init`; compressed packet lengths remain variable |
| PCM receive queue | 9,600 samples = 200 ms; overflow clears the queue | `Media::receive`, prevents unbounded latency |
| SIP jitter buffer | Initial 60 ms, adaptive prefetch minimum 40 / maximum 120 ms, hard maximum 200 ms | `Gateway::init` |
| Gateway VAD / echo canceller | VAD disabled, EC tail 0 | This is the gateway's media setting, separate from browser AEC |
| SIP codec set | PCMU first, PCMA second; mono 8 kHz | Other codecs are disabled |
| SIP transport and registration | UDP, direct SIP accounts without REGISTER | STUN disabled for those accounts; IPv4 sockets |
| Multicast TTL | 1 | `Media::init`; multicast stays within its routed boundary |
| RTP allocation | Explicit fixed RTP/RTCP pair per line; no default allocation | `lines.hpp`, `ac.rtp_cfg.port_range = 1` |
| OPENVOCS RPC deadline | 4 seconds | `Gateway::rpc` |
| Media preparation / answer phase | 12 seconds | Different from configurable dial/answer waiting timeouts |
| Backend reconnect | 3 seconds; connection probe waits up to 500 ms | `disconnect`, `connect_backend` |
| Event loop | Poll interval up to 10 ms; at most 32 receive packets per line per iteration | `Gateway::run` |
| Buffer bounds | Backend output 1 MiB, backend read 16 KiB, UDP receive 8 KiB, Opus output packet buffer 1,500 bytes | Implementation resource bounds |
| PJSIP logging / workers | Log level 3, one SIP worker thread | `Gateway::init`; other PJSIP internal limits remain library build limits |
| Calls / accounts | `PJSUA_MAX_CALLS` and `PJSUA_MAX_ACC` from the installed PJSIP build; one active call per configured line | Runtime checks and library compile-time limits; current silo1 build: 4 simultaneous calls / 8 accounts |

Dial timeout, manual answer timeout, automatic retry delay, bind addresses,
multicast interface and media/RTP ports already have configuration fields. Good
candidates for a later configuration extension are jitter-buffer policy, Opus
bitrate, multicast TTL and operational reconnect/RPC deadlines. Changing the
internal sample rate, frame duration or RTP payload type requires coordinated
changes to the OPENVOCS media path; they must not be exposed as independent knobs.


## Fixed media ports and diagnostics

Each line requires its own explicit even `rtp_port`, from 1024 to 65534.
The following port is reserved for fallback RTCP. Missing ports are rejected,
including on disabled lines; there is no allocation from a global base. The
example and silo1 configuration use 8000/8001, 8002/8003, 8004/8005, 8006/8007.
No additional RTP fallback range is used. Pair, SIP and mixer-return
port collisions are rejected. Only one call is supported on each line. A second
incoming call is rejected with SIP 486 Busy before media allocation.

On disconnect, Linux may retain a closed UDP socket while the PJSIP media
`select()` wait finishes. The disconnected callback checks actual availability
of both ports, retrying every 2 ms for at most 250 ms before processing the next
SIP request. It does not enable shared sockets. Locally initiated replacement
calls wait for the queued disconnect callback, including asynchronous teardown.
An unavailable pair is logged and a new media allocation fails rather than
silently moving to another port.

`get_status` includes gateway `sip_host`/`sip_port` and each line's `media`:
configured RTP/RTCP pair, mixer return endpoint, internal codec/frame duration,
bridge counters and queue depth. `media.live` reports available PJSIP values:
codec, clock/channels, TX packetization, payload types, RTP/RTCP endpoints from
SDP, actual received source endpoints, RTCP mux, packet counts, RX loss,
duplicates, reordering, discards, jitter and RTT. Missing measurements are omitted;
jitter and RTT appear only after samples exist. These are snapshots, not a
packet capture or historical time series. TX/RX are relative to the gateway.

Live SIP stream statistics disappear when the call ends. Bridge counters retain
the last call until the next call resets them (`counter_scope`); multicast is
marked `last_resolved` after disconnect and is cleared for a new call before its
own destination is resolved. Internal Opus frame counters are distinct from SIP
RTP packet counters. Receiving silence can still increase both counters.

The administration exposes **SIP → SIP media diagnostics**, with a refresh button
and per-line details. It distinguishes live values from database drafts.

The isolated regression test starts a full gateway and fake backend on loopback,
with four simultaneous PCMU/PCMA calls and three rounds of rapid reuse, including
remote and local hangup. It verifies fixed ports, media traffic, diagnostics and
absence of stale live stream data after disconnect. No external PBX is called:

```sh
make test-fixed-ports
```


## RTCP multiplexing policy

Each line has `"rtcp_mux": "no"` by default:

| Value | Behavior |
|---|---|
| `no` | Do not offer or negotiate RTP/RTCP multiplexing; use RTP and RTP + 1. |
| `auto` | Offer RFC 5761 `a=rtcp-mux`; use one port when negotiated, otherwise use the pair. |
| `yes` | Require multiplexing; reject an incoming SDP offer without it with SIP 488. Reject a subsequent non-mux offer. If an outgoing answer (or late incoming answer) does not negotiate mux, terminate the call without bridging its media. |

This policy concerns the SIP media leg, not OPENVOCS multicast. During a mux call,
RTP and RTCP packets are sent and received using the configured RTP port, and live
RTCP diagnostics show that same port. PJSIP 2.15.1 still creates and binds its
fallback socket at RTP + 1 in every policy, including `yes`; it is not used for
mux media. That port remains reserved in validation and must not be assigned to
another line or service. This does not implement a transport with only one bound
socket. `configured_rtcp_port` identifies the fallback port, while
`media.live.local_rtcp` identifies the negotiated endpoint. Source diagnostics
are omitted if PJSIP does not expose them (notably a separate RTCP source for mux).

The full loopback regression covers incoming and outgoing `no`/`auto`/`yes`,
non-mux rejection, real RTP and RTCP on shared/separate ports, and rapid reuse:

```sh
make test-rtcp-mux
```
