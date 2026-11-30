// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "protocol.hpp"
#include <pjsua-lib/pjsua.h>

namespace ovsip {
inline json media_endpoint(const pj_sockaddr &address) {
    if ((address.addr.sa_family != pj_AF_INET() && address.addr.sa_family != pj_AF_INET6()) ||
        !pj_sockaddr_has_addr(&address)) return nullptr;
    char host[PJ_INET6_ADDRSTRLEN]{};
    pj_sockaddr_print(&address, host, sizeof(host), 0);
    return {{"host", host}, {"port", pj_sockaddr_get_port(&address)}};
}
inline json sip_media_diagnostics(pjsua_call_id call) {
    json result = json::object();
    pjsua_stream_info info{};
    if (pjsua_call_get_stream_info(call, 0, &info) == PJ_SUCCESS && info.type == PJMEDIA_TYPE_AUDIO) {
        const auto &audio = info.info.aud;
        if (audio.fmt.encoding_name.ptr && audio.fmt.encoding_name.slen)
            result["codec"] = std::string(audio.fmt.encoding_name.ptr, audio.fmt.encoding_name.slen);
        result["clock_rate"] = audio.fmt.clock_rate;
        result["channels"] = audio.fmt.channel_cnt;
        result["tx_payload_type"] = audio.tx_pt; result["rx_payload_type"] = audio.rx_pt;
        result["rtcp_mux"] = audio.rtcp_mux != 0;
        if (audio.param) result["tx_ptime_ms"] = audio.param->info.frm_ptime * audio.param->setting.frm_per_pkt;
        auto endpoint = media_endpoint(audio.rem_addr);
        if (!endpoint.is_null()) result["remote_rtp"] = endpoint;
        endpoint = media_endpoint(audio.rem_rtcp);
        if (!endpoint.is_null()) result["remote_rtcp"] = endpoint;
    }
    pjmedia_transport_info transport; pjmedia_transport_info_init(&transport);
    if (pjsua_call_get_med_transport_info(call, 0, &transport) == PJ_SUCCESS) {
        for (const auto &entry : {std::make_pair("local_rtp", &transport.sock_info.rtp_addr_name),
                                 std::make_pair("local_rtcp", &transport.sock_info.rtcp_addr_name),
                                 std::make_pair("received_rtp_from", &transport.src_rtp_name),
                                 std::make_pair("received_rtcp_from", &transport.src_rtcp_name)}) {
            auto endpoint = media_endpoint(*entry.second);
            if (!endpoint.is_null()) result[entry.first] = endpoint;
        }
    }
    pjsua_stream_stat statistics{};
    if (pjsua_call_get_stream_stat(call, 0, &statistics) == PJ_SUCCESS) {
        const auto &s = statistics.rtcp;
        result["rtp"] = {{"tx_packets", s.tx.pkt}, {"tx_bytes", s.tx.bytes},
                         {"rx_packets", s.rx.pkt}, {"rx_bytes", s.rx.bytes},
                         {"rx_lost", s.rx.loss}, {"rx_discarded", s.rx.discard},
                         {"rx_reordered", s.rx.reorder}, {"rx_duplicates", s.rx.dup}};
        if (s.rx.jitter.n) result["rtp"]["rx_jitter_ms"] = s.rx.jitter.mean / 1000.0;
        if (s.rtt.n) result["rtp"]["rtt_ms"] = s.rtt.mean / 1000.0;
    }
    return result;
}
} // namespace ovsip
