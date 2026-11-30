// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "lines.hpp"
#include "media_source.hpp"
#include "packetization.hpp"
#include "media_diagnostics.hpp"

class Gateway {
    json config;
    int sip_ptime = 20;
    ovsip::MediaSource media_source;
    int backend = -1;
    pj_pool_t *pool = nullptr;
    pjsip_module admission{};
    bool pj_created = false, registered = false;
    ovsip::JsonStream parser;
    std::string output;
    Clock::time_point retry = Clock::now();
    std::mutex event_mutex;
    std::deque<SipEvent> events;
    struct Pending { Clock::time_point deadline; std::function<void(const json &)> done; };
    std::map<std::string, Pending> pending;
    struct Call {
        std::string user, id, peer, phase = "preparing";
        json request, control;
        int pj = PJSUA_INVALID_ID, slot = PJSUA_INVALID_ID;
        uint32_t ssrc = 0;
        bool incoming = false, confirmed = false, closing = false;
        bool mixer_requested = false, exposed = false;
        Clock::time_point deadline;
    };
    struct Lane {
        json options;
        Media media;
        int receiver = -1;
        pjsua_acc_id account = PJSUA_INVALID_ID;
        pjsua_conf_port_id media_slot = PJSUA_INVALID_ID;
        std::unique_ptr<Call> call;
        int retiring_call = PJSUA_INVALID_ID;
        std::string retiring_id;
        Clock::time_point retry_at = Clock::now();
        std::string last_error;
    };
    std::vector<std::unique_ptr<Lane>> lanes;
    static Gateway *instance;
    static bool offers_mux(const pjmedia_sdp_session *sdp) {
        if (!sdp) return false;
        for (unsigned i = 0; i < sdp->media_count; ++i) {
            const auto *media = sdp->media[i];
            if (pj_stricmp2(&media->desc.media, "audio") == 0 && media->desc.port)
                return pjmedia_sdp_attr_find2(media->attr_count, media->attr, "rtcp-mux", nullptr) != nullptr;
        }
        return false;
    }
    static bool requires_mux(pjsua_call_id id) {
        pjsua_call_info info;
        if (pjsua_call_get_info(id, &info) == PJ_SUCCESS)
            for (const auto &lane : instance->lanes) if (lane->account == info.acc_id)
                return lane->options.at("rtcp_mux") == "yes";
        return false;
    }
    static void on_rx_offer(pjsua_call_id id, const pjmedia_sdp_session *sdp, void *,
                            pjsip_status_code *code, pjsua_call_setting *) {
        if (requires_mux(id) && !offers_mux(sdp)) *code = PJSIP_SC_NOT_ACCEPTABLE_HERE;
    }
    static pj_bool_t admit_request(pjsip_rx_data *data) {
        auto *message = data->msg_info.msg;
        if (message->line.req.method.id != PJSIP_INVITE_METHOD || data->msg_info.to->tag.slen) return PJ_FALSE;
        auto *uri = static_cast<pjsip_uri *>(pjsip_uri_get_uri(message->line.req.uri));
        if (!PJSIP_URI_SCHEME_IS_SIP(uri)) return PJ_FALSE;
        auto user = str(reinterpret_cast<pjsip_sip_uri *>(uri)->user);
        for (const auto &lane : instance->lanes) if (ovsip::incoming(lane->options) && lane->options.at("extension") == user) {
            auto *sdp = pjsip_rdata_get_sdp_info(data);
            if (lane->options.at("rtcp_mux") == "yes" && sdp && sdp->sdp && !offers_mux(sdp->sdp)) {
                pjsip_endpt_respond_stateless(pjsua_get_pjsip_endpt(), data, 488, nullptr, nullptr, nullptr);
                return PJ_TRUE;
            }
            // PJSUA allocates incoming media before on_incoming_call. Reject an
            // occupied line first so a second INVITE cannot compete for its pair.
            pjsua_call_id calls[PJSUA_MAX_CALLS]; unsigned count = PJ_ARRAY_SIZE(calls);
            if (pjsua_enum_calls(calls, &count) != PJ_SUCCESS) return PJ_FALSE;
            for (unsigned i = 0; i < count; ++i) {
                pjsua_call_info info;
                if (pjsua_call_get_info(calls[i], &info) == PJ_SUCCESS && info.acc_id == lane->account &&
                    info.state != PJSIP_INV_STATE_DISCONNECTED) {
                    pjsip_endpt_respond_stateless(pjsua_get_pjsip_endpt(), data, 486, nullptr, nullptr, nullptr);
                    return PJ_TRUE;
                }
            }
        }
        return PJ_FALSE;
    }
    bool rtp_pair_available(const Lane &lane) const {
        int sockets[2] = {-1, -1}; bool available = true;
        for (int i = 0; i < 2; ++i) {
            sockets[i] = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
            auto local = address(config.at("sip_host"), lane.options.at("rtp_port").get<int>() + i);
            if (sockets[i] < 0 || bind(sockets[i], reinterpret_cast<sockaddr *>(&local), sizeof(local))) {
                available = false; break;
            }
        }
        for (int fd : sockets) if (fd >= 0) close(fd);
        return available;
    }
    bool media_closing(Lane &lane) {
        // Only the queued DISCONNECTED callback confirms teardown has completed.
        return lane.retiring_call != PJSUA_INVALID_ID;
    }
    static void on_sdp_created(pjsua_call_id, pjmedia_sdp_session *sdp,
                               pj_pool_t *pool, const pjmedia_sdp_session *) {
        if (ovsip::advertise_ptime(sdp, pool, instance->sip_ptime) != PJ_SUCCESS)
            log("Cannot advertise SIP packetization in SDP");
    }
    static void on_call_state(pjsua_call_id id, pjsip_event *) {
        pjsua_call_info info;
        if (pjsua_call_get_info(id, &info) == PJ_SUCCESS) {
            if (info.state == PJSIP_INV_STATE_DISCONNECTED) {
                // Linux select() may still retain the closed UDP sockets until its
                // media IO wait returns. Check the actual pair before this SIP worker
                // accepts another INVITE; never enable socket sharing or change ports.
                for (const auto &lane : instance->lanes) if (lane->account == info.acc_id) {
                    auto deadline = Clock::now() + std::chrono::milliseconds(250);
                    while (!instance->rtp_pair_available(*lane) && Clock::now() < deadline) poll(nullptr, 0, 2);
                    if (!instance->rtp_pair_available(*lane)) log("RTP/RTCP pair remains unavailable after teardown");
                }
            }
            instance->enqueue({id, int(info.state), int(info.last_status), -1,
                str(info.call_id), str(info.last_status_text), ""});
        }
    }
    static void on_media_state(pjsua_call_id id) {
        pjsua_call_info info;
        if (pjsua_call_get_info(id, &info) == PJ_SUCCESS && info.media_status == PJSUA_CALL_MEDIA_ACTIVE) {
            pjsua_stream_info stream{};
            if (requires_mux(id) && (pjsua_call_get_stream_info(id, 0, &stream) != PJ_SUCCESS ||
                stream.type != PJMEDIA_TYPE_AUDIO || !stream.info.aud.rtcp_mux))
                instance->enqueue({id, -3, 488, -1, str(info.call_id), "Peer did not negotiate required RTCP multiplexing", ""});
            else instance->enqueue({id, -1, 0, int(info.conf_slot), str(info.call_id), "", ""});
        }
    }
    static void on_incoming(pjsua_acc_id, pjsua_call_id id, pjsip_rx_data *data) {
        pjsua_call_info info;
        if (pjsua_call_get_info(id, &info) != PJ_SUCCESS) return;
        auto *uri = static_cast<pjsip_uri *>(pjsip_uri_get_uri(data->msg_info.msg->line.req.uri));
        std::string user;
        if (PJSIP_URI_SCHEME_IS_SIP(uri)) user = str(reinterpret_cast<pjsip_sip_uri *>(uri)->user);
        pjsua_call_answer(id, PJSIP_SC_TRYING, nullptr, nullptr);
        instance->enqueue({id, -2, 0, -1, str(info.call_id), str(info.remote_info), user});
    }
    void enqueue(SipEvent event) {
        std::lock_guard<std::mutex> lock(event_mutex); events.push_back(std::move(event));
    }
    void send(const json &message) {
        if (backend < 0) throw std::runtime_error("Backend disconnected");
        output += message.dump();
        if (output.size() > 1024 * 1024) throw std::runtime_error("Backend output limit exceeded");
    }
    void rpc(const std::string &event, json parameter, std::function<void(const json &)> done) {
        std::string id = uuid();
        pending.emplace(id, Pending{Clock::now() + std::chrono::seconds(4), std::move(done)});
        send({{"event", event}, {"uuid", id}, {"parameter", parameter}});
    }
    void notify(Lane &lane, const std::string &type) {
        auto &c = *lane.call;
        send({{"event", "notify"}, {"uuid", uuid()}, {"parameter", {{"type", type},
            {"id", c.id}, {"loop", lane.options.at("loop_id")}, {"peer", c.peer}}}});
        if (type == "new_call") c.exposed = true;
    }
    void cleanup(Lane &lane) {
        if (!lane.call) return;
        auto &c = *lane.call;
        { std::lock_guard<std::mutex> lock(lane.media.mutex); lane.media.enabled = false; lane.media.to_sip.clear(); }
        if (c.slot != PJSUA_INVALID_ID) {
            pjsua_conf_disconnect(c.slot, lane.media_slot); pjsua_conf_disconnect(lane.media_slot, c.slot);
        }
        if (backend >= 0) {
            if (c.exposed) notify(lane, "call_terminated");
            if (c.mixer_requested) rpc("release", {{"user", c.user}}, [](const json &) {});
        }
        log("line=" + lane.options.at("id").get<std::string>() + " ended; frames SIP->OV=" +
            std::to_string(lane.media.encoded.load()) + " OV->SIP=" + std::to_string(lane.media.decoded.load()));
        if (c.pj != PJSUA_INVALID_ID) { lane.retiring_call = c.pj; lane.retiring_id = c.id; }
        lane.call.reset();
        lane.retry_at = Clock::now() + std::chrono::seconds(lane.options.at("retry_delay_seconds").get<int>());
    }
    void control_response(Call &c, int code = 0, const std::string &why = "") {
        if (!c.control.is_object()) return;
        send(ovsip::response(c.control, {{"status", {{"ok", code == 0}, {"call", c.id}}}}, code, why));
        c.control = nullptr;
    }
    void fail(Lane &lane, const std::string &why, int status = 500) {
        lane.last_error = why;
        if (!lane.call) return;
        auto &c = *lane.call;
        log("line=" + lane.options.at("id").get<std::string>() + " " + why);
        if (backend >= 0) {
            if (c.request.is_object() && !c.exposed) send(ovsip::response(c.request, json::object(), status, why));
            control_response(c, status, why);
        }
        if (c.pj != PJSUA_INVALID_ID) pjsua_call_hangup(c.pj, c.confirmed ? 0 : status, nullptr, nullptr);
        cleanup(lane);
    }
    json forward(Lane &lane) {
        return {{"user", lane.call->user}, {"loop", lane.options.at("loop_id")},
            {"host", config.value("media_host", "127.0.0.1")}, {"port", lane.options.at("media_port")},
            {"type", "UDP"}, {"payload_type", 100}, {"ssrc", lane.call->ssrc}};
    }
    void new_call(Lane &lane) {
        lane.call.reset(new Call{}); auto &c = *lane.call;
        c.user = uuid(); std::mt19937 rng(std::random_device{}()); c.ssrc = rng() | 1;
        c.deadline = Clock::now() + std::chrono::seconds(12);
        lane.last_error.clear(); lane.media.reset(c.ssrc);
        lane.media.encoded = 0; lane.media.decoded = 0; lane.media.underruns = 0; lane.media.discarded = 0;
    }
    void ready(Lane &lane) {
        auto &c = *lane.call;
        if (c.incoming) {
            pjsua_call_info info;
            if (pjsua_call_get_info(c.pj, &info) != PJ_SUCCESS || info.state == PJSIP_INV_STATE_DISCONNECTED) {
                fail(lane, "Caller cancelled", 487); return;
            }
            check(pjsua_call_answer(c.pj, PJSIP_SC_OK, nullptr, nullptr), "answer call");
            c.phase = "answering"; c.deadline = Clock::now() + std::chrono::seconds(12);
            control_response(c);
        } else {
            pj_str_t uri = pj_str(const_cast<char *>(c.peer.c_str()));
            pjsua_call_setting setting; pjsua_call_setting_default(&setting); setting.aud_cnt = 1; setting.vid_cnt = 0;
            check(pjsua_call_make_call(lane.account, &uri, &setting, nullptr, nullptr, &c.pj), "make call");
            pjsua_call_info info; check(pjsua_call_get_info(c.pj, &info), "call info"); c.id = str(info.call_id);
            c.phase = "dialing"; c.deadline = Clock::now() + std::chrono::seconds(lane.options.at("dial_timeout_seconds").get<int>());
            if (c.request.is_object()) { send(ovsip::response(c.request, {{"id", c.id}})); c.exposed = true; }
            log("dialing " + c.peer + " line=" + lane.options.at("id").get<std::string>());
        }
    }
    void prepare_media(Lane &lane) {
        auto generation = lane.call->user;
        lane.call->phase = "preparing"; lane.call->mixer_requested = true;
        auto valid = [this, &lane, generation](const json &r) {
            if (!lane.call || lane.call->user != generation) return false;
            if (r.contains("error")) { fail(lane, "OPENVOCS: " + r["error"].dump(), 503); return false; }
            return true;
        };
        rpc("acquire", forward(lane), [this, &lane, valid](const json &r) {
            if (!valid(r)) return;
            rpc("get_multicast_ip", {{"loop", lane.options.at("loop_id")}}, [this, &lane, valid](const json &r2) {
                if (!valid(r2)) return;
                try {
                    const auto &v = r2.at("response"); auto group = address(v.at("host"), v.at("port"));
                    if (!IN_MULTICAST(ntohl(group.sin_addr.s_addr))) throw std::runtime_error("Loop is not multicast");
                    { std::lock_guard<std::mutex> lock(lane.media.mutex); lane.media.multicast = group; }
                    rpc("set_singlecast_ip", forward(lane), [this, &lane, valid](const json &r3) {
                        if (!valid(r3)) return;
                        try { ready(lane); } catch (const std::exception &e) { fail(lane, e.what()); }
                    });
                } catch (const std::exception &e) { fail(lane, e.what()); }
            });
        });
    }
    Lane *by_loop(const std::string &loop) {
        for (auto &l : lanes) if (l->options.at("loop_id") == loop) return l.get();
        return nullptr;
    }
    void start_outgoing(Lane &lane, const json &request = nullptr) {
        if (lane.call || media_closing(lane)) throw std::runtime_error("Line is busy or closing its previous call");
        new_call(lane); lane.call->request = request; lane.call->peer = lane.options.at("target_uri");
        prepare_media(lane);
    }
    void start_incoming(const SipEvent &event) {
        Lane *found = nullptr;
        for (auto &l : lanes) if (ovsip::incoming(l->options) && l->options.at("extension") == event.target &&
            l->options.at("enabled").get<bool>()) found = l.get();
        if (!found) { pjsua_call_answer(event.call, 404, nullptr, nullptr); return; }
        if (!registered) { pjsua_call_answer(event.call, 503, nullptr, nullptr); return; }
        auto &lane = *found;
        if (lane.call || media_closing(lane)) { pjsua_call_answer(event.call, 486, nullptr, nullptr); return; }
        pjsua_call_info info;
        if (pjsua_call_get_info(event.call, &info) != PJ_SUCCESS || info.state == PJSIP_INV_STATE_DISCONNECTED) return;
        new_call(lane); auto &c = *lane.call; c.incoming = true; c.pj = event.call; c.id = event.id; c.peer = event.text;
        try {
            if (ovsip::automatic(lane.options)) prepare_media(lane);
            else {
                c.phase = "incoming";
                c.deadline = Clock::now() + std::chrono::seconds(lane.options.at("answer_timeout_seconds").get<int>());
                check(pjsua_call_answer(c.pj, 180, nullptr, nullptr), "ring incoming call");
                notify(lane, "new_call"); // Registers pending dialog for role-checked operator actions.
            }
        } catch (const std::exception &e) { fail(lane, e.what()); }
    }
    void control(const json &message, bool legacy = false) {
        auto p = message.at("parameter"); auto id = p.at("call").get<std::string>();
        Lane *found = nullptr;
        for (auto &l : lanes) if (l->call && l->call->id == id) found = l.get();
        if (!found) { send(ovsip::response(message, json::object(), 481, "Call not found")); return; }
        auto &lane = *found; auto &c = *lane.call;
        if ((!legacy && p.at("loop") != lane.options.at("loop_id")) || ovsip::automatic(lane.options)) {
            send(ovsip::response(message, json::object(), 403, "No operator actions on this line")); return;
        }
        auto action = legacy ? "hangup" : p.at("action").get<std::string>();
        if (action == "answer") {
            if (lane.options.at("mode") != "incoming_manual" || c.phase != "incoming") {
                send(ovsip::response(message, json::object(), 409, "Call already handled")); return;
            }
            c.control = message; c.deadline = Clock::now() + std::chrono::seconds(12); prepare_media(lane);
        } else if (action == "reject" || action == "hangup" || action == "cancel") {
            if (c.control.is_object()) control_response(c, 487, "Call ended by another operator");
            if (legacy) send(ovsip::response(message));
            else send(ovsip::response(message, {{"status", {{"ok", true}, {"call", id}}}}));
            if (c.pj != PJSUA_INVALID_ID) pjsua_call_hangup(c.pj, c.confirmed ? 0 : 603, nullptr, nullptr);
            cleanup(lane);
        } else send(ovsip::response(message, json::object(), 400, "Unknown action"));
    }
    json status() {
        json states = json::object(); size_t count = 0;
        for (auto &l : lanes) {
            auto &lane = *l; auto &o = lane.options;
            std::string state = o.at("enabled").get<bool>() ? "disconnected" : "disabled";
            int wait = 0;
            if (lane.call) { state = lane.call->phase; ++count; }
            else if (state != "disabled" && o.at("mode") == "outgoing_auto") {
                state = "retry_wait";
                wait = std::max(0, int(std::chrono::duration_cast<std::chrono::milliseconds>(lane.retry_at - Clock::now()).count() + 999) / 1000);
            }
            // OPENVOCS' legacy JSON reader rejects empty string values.
            json item = {{"id", o.at("id")}, {"mode", o.at("mode")},
                {"state", state}, {"retry_in_seconds", wait}};
            item["media_closing"] = media_closing(lane);
            item["rtcp_mux_policy"] = o.at("rtcp_mux");
            item["loop_id"] = o.at("loop_id");
            item["media"] = {{"configured_rtp_port", o.at("rtp_port")},
                {"configured_rtcp_port", o.at("rtp_port").get<int>() + 1},
                {"mixer_host", config.value("media_host", "127.0.0.1")},
                {"mixer_port", o.at("media_port")}, {"configured_ptime_ms", sip_ptime},
                {"internal_codec", "Opus/48000/1"}, {"internal_ptime_ms", 20},
                {"sip_to_loop_frames", lane.media.encoded.load()},
                {"loop_to_sip_frames", lane.media.decoded.load()},
                {"underruns", lane.media.underruns.load()}, {"discarded", lane.media.discarded.load()},
                {"counter_scope", lane.call ? "current_call" : "last_call_or_startup"}};
            { std::lock_guard<std::mutex> lock(lane.media.mutex);
              if (lane.media.multicast.sin_addr.s_addr) {
                  char host[INET_ADDRSTRLEN]{};
                  inet_ntop(AF_INET, &lane.media.multicast.sin_addr, host, sizeof(host));
                  item["media"]["multicast"] = {{"host", host}, {"port", ntohs(lane.media.multicast.sin_port)},
                      {"scope", lane.call ? "current_call" : "last_resolved"}};
              }
              item["media"]["pcm_queue_ms"] = lane.media.to_sip.size() / 48.0;
            }
            if (lane.call && lane.call->pj != PJSUA_INVALID_ID)
                item["media"]["live"] = ovsip::sip_media_diagnostics(lane.call->pj);
            if (lane.call && !lane.call->id.empty()) item["call"] = lane.call->id;
            if (lane.call && !lane.call->peer.empty()) item["peer"] = lane.call->peer;
            if (!lane.last_error.empty()) item["last_error"] = lane.last_error;
            states[o.at("loop_id").get<std::string>()] = item;
        }
        return {{"registered", registered}, {"active_calls", count}, {"active_call", count > 0},
            {"codecs", json::array({"PCMU/8000", "PCMA/8000"})}, {"ptime_ms", sip_ptime},
            {"sip_host", config.at("sip_host")}, {"sip_port", config.value("sip_port",5060)}, {"lines", states}};
    }
    void dispatch(const json &message) {
        if (message.contains("response")) {
            auto it = pending.find(message.value("uuid", ""));
            if (it != pending.end()) { auto done = std::move(it->second.done); pending.erase(it); done(message); }
            return;
        }
        auto event = message.at("event").get<std::string>();
        if (event == "call") {
            auto p = message.at("parameter"); auto *lane = by_loop(p.at("loop"));
            if (!lane || !lane->options.at("enabled").get<bool>() || lane->options.at("mode") != "outgoing_manual") {
                send(ovsip::response(message, json::object(), 403, "Manual dialing unavailable on this loop")); return;
            }
            if (lane->call || media_closing(*lane)) { send(ovsip::response(message, json::object(), 486, "Line busy")); return; }
            try {
                if (p.at("callee") != "configured") ovsip::destination(lane->options, p.at("callee"));
                start_outgoing(*lane, message);
            } catch (const std::exception &e) {
                if (lane->call) fail(*lane, e.what());
                else send(ovsip::response(message, json::object(), 403, e.what()));
            }
        } else if (event == "control_call" || event == "hangup") control(message, event == "hangup");
        else if (event == "get_status") send(ovsip::response(message, {{"status", status()}}));
        else if (event == "list_calls") {
            json calls = json::object();
            for (auto &l : lanes) if (l->call && !l->call->id.empty()) calls[l->call->id] = {
                {"loop", l->options.at("loop_id")}, {"peer", l->call->peer}, {"state", l->call->phase}};
            send(ovsip::response(message, {{"calls", calls}}));
        } else if (event == "list_permissions") send(ovsip::response(message, {{"permissions", json::array()}}));
        else if (event == "permit" || event == "revoke") send(ovsip::response(message));
        else send(ovsip::response(message, json::object(), 501, "Unsupported gateway event"));
    }
    void process_events() {
        std::deque<SipEvent> batch;
        { std::lock_guard<std::mutex> lock(event_mutex); batch.swap(events); }
        for (auto &event : batch) {
            if (event.state == -2) { start_incoming(event); continue; }
            for (auto &l : lanes) {
                auto &lane = *l;
                if (event.state == PJSIP_INV_STATE_DISCONNECTED && lane.retiring_call == event.call && lane.retiring_id == event.id) {
                    lane.retiring_call = PJSUA_INVALID_ID; lane.retiring_id.clear();
                }
                if (!lane.call || lane.call->pj != event.call || lane.call->id != event.id) continue;
                auto &c = *lane.call;
                try {
                    if (event.state == -3) {
                        fail(lane, event.text, event.status);
                    } else if (event.state == PJSIP_INV_STATE_DISCONNECTED) {
                        lane.last_error = std::to_string(event.status) + " " + event.text;
                        if (c.control.is_object()) control_response(c, 487, "Caller disconnected");
                        cleanup(lane);
                        lane.retiring_call = PJSUA_INVALID_ID; lane.retiring_id.clear();
                    } else if (event.state == PJSIP_INV_STATE_CONFIRMED) {
                        c.phase = "connected"; lane.last_error.clear();
                        if (!c.confirmed) { c.confirmed = true; notify(lane, "new_call"); }
                    } else if (event.state == PJSIP_INV_STATE_EARLY && !c.incoming) c.phase = "ringing";
                    else if (event.slot >= 0) {
                        c.slot = event.slot;
                        check(pjsua_conf_connect(c.slot, lane.media_slot), "connect SIP receive");
                        check(pjsua_conf_connect(lane.media_slot, c.slot), "connect SIP transmit");
                        std::lock_guard<std::mutex> lock(lane.media.mutex); lane.media.enabled = true;
                    }
                } catch (const std::exception &e) { fail(lane, e.what()); }
            }
        }
    }
    void disconnect() {
        if (backend >= 0) close(backend);
        backend = -1; registered = false; output.clear(); pending.clear(); parser = ovsip::JsonStream{};
        for (auto &l : lanes) if (l->call) {
            if (l->call->pj != PJSUA_INVALID_ID) pjsua_call_hangup(l->call->pj, 0, nullptr, nullptr);
            cleanup(*l);
        }
        retry = Clock::now() + std::chrono::seconds(3);
    }
    void connect_backend() {
        int fd = socket(AF_INET, SOCK_STREAM, 0); if (fd < 0) return;
        auto target = address(config.value("backend_host", "127.0.0.1"), config.value("backend_port", 10001));
        fcntl(fd, F_SETFL, O_NONBLOCK);
        int rc = connect(fd, reinterpret_cast<sockaddr *>(&target), sizeof(target));
        if (rc < 0 && errno != EINPROGRESS) { close(fd); retry = Clock::now() + std::chrono::seconds(3); return; }
        pollfd p{fd, POLLOUT, 0}; int error = 0; socklen_t len = sizeof(error);
        if (poll(&p, 1, 500) <= 0 || getsockopt(fd, SOL_SOCKET, SO_ERROR, &error, &len) || error) {
            close(fd); retry = Clock::now() + std::chrono::seconds(3); return;
        }
        backend = fd;
        rpc("register", {{"type", "sip_gateway"}}, [this](const json &r) {
            if (r.contains("error")) throw std::runtime_error("Gateway registration rejected");
            registered = true; log("registered with OPENVOCS SIP manager");
        });
    }
public:
    explicit Gateway(json c): config(std::move(c)), media_source(config) {
        sip_ptime = ovsip::ptime_ms(config);
        instance = this;
        for (auto &options : ovsip::lines(config)) { std::unique_ptr<Lane> l(new Lane{}); l->options = options; lanes.push_back(std::move(l)); }
    }
    void init() {
        if (lanes.size() > PJSUA_MAX_ACC) throw std::runtime_error("Too many lines for the installed PJSIP account limit");
        check(pjsua_create(), "pjsua_create"); pj_created = true;
        pjsua_config ua; pjsua_config_default(&ua); ua.max_calls = PJSUA_MAX_CALLS; ua.thread_cnt = 1;
        ua.cb.on_call_state = on_call_state; ua.cb.on_call_media_state = on_media_state; ua.cb.on_incoming_call = on_incoming;
        ua.cb.on_call_sdp_created = on_sdp_created;
        ua.cb.on_call_rx_offer = on_rx_offer;
        pjsua_logging_config logging; pjsua_logging_config_default(&logging);
        logging.level = 3; logging.console_level = 3; logging.msg_logging = PJ_FALSE;
        pjsua_media_config mc; pjsua_media_config_default(&mc);
        mc.clock_rate = 48000; mc.snd_clock_rate = 48000; mc.channel_count = 1; mc.audio_frame_ptime = 20;
        mc.ptime = sip_ptime;
        mc.ec_tail_len = 0; mc.no_vad = PJ_TRUE; mc.jb_init = 60; mc.jb_min_pre = 40; mc.jb_max_pre = 120; mc.jb_max = 200;
        check(pjsua_init(&ua, &logging, &mc), "pjsua_init");
        pjsua_transport_config tc; pjsua_transport_config_default(&tc);
        auto host = config.at("sip_host").get<std::string>(); address(host, config.value("sip_port", 5060));
        tc.bound_addr = pj_str(const_cast<char *>(host.c_str())); tc.public_addr = tc.bound_addr; tc.port = config.value("sip_port", 5060);
        pjsua_transport_id transport; check(pjsua_transport_create(PJSIP_TRANSPORT_UDP, &tc, &transport), "SIP UDP listener");
        for (auto &l : lanes) {
            pjsua_acc_config ac; pjsua_acc_config_default(&ac);
            auto user = ovsip::incoming(l->options) ? l->options.at("extension").get<std::string>() : l->options.value("identity_user", "openvocs");
            auto identity = "sip:" + user + "@" + host + ":" + std::to_string(tc.port);
            ac.id = pj_str(const_cast<char *>(identity.c_str())); ac.transport_id = transport; ac.register_on_acc_add = PJ_FALSE;
            ac.rtp_cfg.port = l->options.at("rtp_port"); ac.rtp_cfg.port_range = 1;
            ac.enable_rtcp_mux = l->options.at("rtcp_mux") != "no";
            ac.rtp_cfg.bound_addr = tc.bound_addr; ac.rtp_cfg.public_addr = tc.public_addr;
            ac.sip_stun_use = PJSUA_STUN_USE_DISABLED; ac.media_stun_use = PJSUA_STUN_USE_DISABLED;
            check(pjsua_acc_add(&ac, lanes.front().get() == l.get(), &l->account), "SIP line account");
        }
        admission.name = pj_str(const_cast<char *>("ov-sip-admission")); admission.id = -1;
        admission.priority = PJSIP_MOD_PRIORITY_APPLICATION - 1; admission.on_rx_request = admit_request;
        check(pjsip_endpt_register_module(pjsua_get_pjsip_endpt(), &admission), "SIP line admission");
        pj_str_t all = pj_str(const_cast<char *>("*")); check(pjsua_codec_set_priority(&all, 0), "disable codecs");
        pj_str_t pcmu = pj_str(const_cast<char *>("PCMU/8000/1")); check(pjsua_codec_set_priority(&pcmu, 255), "PCMU");
        pj_str_t pcma = pj_str(const_cast<char *>("PCMA/8000/1")); check(pjsua_codec_set_priority(&pcma, 254), "PCMA");
        check(ovsip::configure_codec_ptime(sip_ptime), "SIP packetization");
        check(pjsua_start(), "pjsua_start"); check(pjsua_set_null_snd_dev(), "null audio clock");
        pool = pjsua_pool_create("ov-sip", 4096, 4096); if (!pool) throw std::runtime_error("Cannot allocate media pool");
        for (auto &l : lanes) {
            l->media.init(pool, config.at("multicast_interface"));
            check(pjsua_conf_add_port(pool, &l->media.port, &l->media_slot), "add media bridge");
            l->receiver = socket(AF_INET, SOCK_DGRAM, 0);
            auto local = address(config.value("media_host", "127.0.0.1"), l->options.at("media_port"));
            if (l->receiver < 0 || bind(l->receiver, reinterpret_cast<sockaddr *>(&local), sizeof(local)) < 0)
                throw std::runtime_error("Cannot bind mixer receive socket");
            fcntl(l->receiver, F_SETFL, O_NONBLOCK);
        }
        log("ready, lines=" + std::to_string(lanes.size()) + " SIP=" + host + ":" + std::to_string(tc.port));
    }
    void run() {
        while (!stopping) {
            if (backend < 0 && Clock::now() >= retry) connect_backend();
            std::vector<pollfd> sockets{{backend, short(POLLIN | (output.empty() ? 0 : POLLOUT)), 0}};
            for (auto &l : lanes) sockets.push_back({l->receiver, POLLIN, 0});
            if (poll(sockets.data(), sockets.size(), 10) < 0 && errno != EINTR) throw std::runtime_error("poll failed");
            if (sockets[0].revents & (POLLERR | POLLHUP | POLLNVAL)) disconnect();
            else if (backend >= 0) try {
                if (sockets[0].revents & POLLOUT) {
                    ssize_t n = ::send(backend, output.data(), output.size(), MSG_NOSIGNAL);
                    if (n > 0) output.erase(0, n);
                    else if (n < 0 && errno != EAGAIN && errno != EWOULDBLOCK) throw std::runtime_error("Backend send failed");
                }
                if (sockets[0].revents & POLLIN) {
                    char data[16384]; ssize_t n = recv(backend, data, sizeof(data), 0);
                    if (n == 0) throw std::runtime_error("Backend closed connection");
                    if (n > 0) for (auto &msg : parser.push(data, n)) dispatch(msg);
                    else if (errno != EAGAIN && errno != EWOULDBLOCK) throw std::runtime_error("Backend receive failed");
                }
            } catch (const std::exception &e) { log(e.what()); disconnect(); }
            for (size_t i = 0; i < lanes.size(); ++i) if (sockets[i + 1].revents & POLLIN)
                for (int packet = 0; packet < 32; ++packet) {
                    uint8_t data[8192]; sockaddr_in source{}; socklen_t len = sizeof(source);
                    ssize_t n = recvfrom(lanes[i]->receiver, data, sizeof(data), 0, reinterpret_cast<sockaddr *>(&source), &len);
                    if (n < 0) break;
                    if (media_source.accepts(source)) lanes[i]->media.receive(data, n);
                }
            process_events();
            for (auto &l : lanes) {
                if (l->call && !l->call->confirmed && Clock::now() > l->call->deadline) fail(*l, "Call setup timed out", 408);
                if (registered && !l->call && !media_closing(*l) && l->options.at("enabled").get<bool>() && l->options.at("mode") == "outgoing_auto" && Clock::now() >= l->retry_at)
                    try { start_outgoing(*l); } catch (const std::exception &e) { fail(*l, e.what()); }
            }
            bool timed_out = false;
            for (const auto &p : pending) if (Clock::now() > p.second.deadline) { timed_out = true; break; }
            if (timed_out) {
                for (auto &l : lanes) fail(*l, "OPENVOCS request timed out", 503);
                disconnect();
            }
        }
        for (auto &l : lanes) if (l->call) {
            if (l->call->pj != PJSUA_INVALID_ID) pjsua_call_hangup(l->call->pj, 0, nullptr, nullptr);
            cleanup(*l);
        }
        if (backend >= 0 && !output.empty()) ::send(backend, output.data(), output.size(), MSG_NOSIGNAL);
    }
    ~Gateway() {
        if (pj_created) pjsua_destroy();
        if (backend >= 0) close(backend);
        for (auto &l : lanes) if (l->receiver >= 0) close(l->receiver);
        instance = nullptr;
    }
};
Gateway *Gateway::instance = nullptr;
