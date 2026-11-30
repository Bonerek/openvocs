// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "protocol.hpp"
#include <set>

namespace ovsip {
inline int ptime_ms(const json &config) {
    if (!config.contains("ptime_ms")) return 20;
    const auto &value = config.at("ptime_ms");
    if (!value.is_number_integer() || value < 10 || value > 120 || value.get<int>() % 10)
        throw std::runtime_error("ptime_ms must be 10-120 ms in steps of 10 ms");
    return value.get<int>();
}
inline bool incoming(const json &line) {
    return line.at("mode") == "incoming_auto" || line.at("mode") == "incoming_manual";
}
inline bool automatic(const json &line) {
    return line.at("mode") == "incoming_auto" || line.at("mode") == "outgoing_auto";
}
inline std::vector<json> lines(const json &config) {
    json input = config.value("lines", json::array());
    if (!config.contains("lines")) {
        input.push_back({{"id", "legacy-out"}, {"loop_id", config.at("loop_id")},
            {"mode", "outgoing_manual"}, {"target_uri", config.at("target_uri")},
            {"dial_number", config.at("dial_number")}, {"media_port", config.value("media_port", 51000)},
            {"rtp_port", config.at("rtp_port")},
            {"dial_timeout_seconds", config.value("dial_timeout_seconds", 30)}});
        if (config.contains("inbound_loop_id")) input.push_back({{"id", "legacy-in"},
            {"loop_id", config.at("inbound_loop_id")}, {"mode", "incoming_auto"},
            {"extension", config.value("inbound_user", "801102")},
            {"rtp_port", config.at("inbound_rtp_port")},
            {"media_port", config.value("inbound_media_port", 51002)}});
    }
    if (!input.is_array() || input.empty()) throw std::runtime_error("Configure at least one SIP line");
    std::set<std::string> ids, loops, extensions;
    std::set<int> ports, rtp_ports;
    std::vector<json> result;
    for (auto line : input) {
        auto id = line.at("id").get<std::string>(), loop = line.at("loop_id").get<std::string>();
        auto mode = line.at("mode").get<std::string>();
        if (id.empty() || loop.empty() || !ids.insert(id).second || !loops.insert(loop).second)
            throw std::runtime_error("SIP line ids and loop ids must be unique and nonempty");
        if (mode != "incoming_auto" && mode != "incoming_manual" &&
            mode != "outgoing_auto" && mode != "outgoing_manual") throw std::runtime_error("Unknown SIP line mode");
        line["enabled"] = line.value("enabled", true);
        line["dial_timeout_seconds"] = line.value("dial_timeout_seconds", 30);
        line["answer_timeout_seconds"] = line.value("answer_timeout_seconds", 60);
        line["retry_delay_seconds"] = line.value("retry_delay_seconds", 5);
        for (const auto *key : {"dial_timeout_seconds", "answer_timeout_seconds", "retry_delay_seconds"})
            if (line.at(key).get<int>() < 1 || line.at(key).get<int>() > 86400)
                throw std::runtime_error(std::string("Invalid ") + key);
        line["media_port"] = line.value("media_port", config.value("media_port", 51000) + int(result.size()) * 2);
        int port = line.at("media_port");
        if (port < 1024 || port > 65535 || !ports.insert(port).second)
            throw std::runtime_error("Mixer receive ports must be valid and unique");
        if (!line.contains("rtp_port") || !line.at("rtp_port").is_number_integer())
            throw std::runtime_error("Each SIP line requires an explicit rtp_port");
        line["rtcp_mux"] = line.value("rtcp_mux", std::string("no"));
        if (line.at("rtcp_mux") != "no" && line.at("rtcp_mux") != "yes" && line.at("rtcp_mux") != "auto")
            throw std::runtime_error("rtcp_mux must be no, yes or auto");
        int base = line.at("rtp_port");
        if (base < 1024 || base > 65534 || base % 2) throw std::runtime_error("RTP base must be a valid even port");
        for (int p = base; p < base + 2; ++p)
            if (!rtp_ports.insert(p).second) throw std::runtime_error("Overlapping RTP/RTCP ranges");
        if (incoming(line)) {
            auto extension = line.at("extension").get<std::string>();
            if (extension.empty() || extension.find_first_not_of("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_.-") != std::string::npos ||
                !extensions.insert(extension).second) throw std::runtime_error("Incoming extensions must be valid and unique");
        } else {
            auto target = line.at("target_uri").get<std::string>();
            if (target.compare(0, 4, "sip:") || target.find_first_of("\r\n") != std::string::npos)
                throw std::runtime_error("Configure an explicit SIP target URI");
            line["dial_number"] = line.value("dial_number", target);
        }
        result.push_back(std::move(line));
    }
    for (int p : ports) if (rtp_ports.count(p) || p == config.value("sip_port", 5060))
        throw std::runtime_error("Overlapping SIP, RTP or mixer ports");
    if (rtp_ports.count(config.value("sip_port", 5060))) throw std::runtime_error("SIP port overlaps RTP");
    return result;
}
} // namespace ovsip
