// SPDX-License-Identifier: Apache-2.0
#include "protocol.hpp"
#include "lines.hpp"
#include "media_source.hpp"
#include <cassert>
#include <iostream>
int main() {
    assert(ovsip::ptime_ms(ovsip::json::object()) == 20);
    for (int ptime : {10, 20, 30, 60, 120})
        assert(ovsip::ptime_ms(ovsip::json{{"ptime_ms", ptime}}) == ptime);
    for (auto value : {ovsip::json(0), ovsip::json(15), ovsip::json(130),
                       ovsip::json(20.0), ovsip::json(true), ovsip::json("20"),
                       ovsip::json(nullptr), ovsip::json(uint64_t(4294967316ULL))}) {
        bool invalid = false;
        try { ovsip::ptime_ms(ovsip::json{{"ptime_ms", value}}); }
        catch (const std::runtime_error &) { invalid = true; }
        assert(invalid);
    }
    sockaddr_in source{};
    source.sin_family = AF_INET;
    ovsip::MediaSource local(ovsip::json::object());
    inet_pton(AF_INET, "127.0.0.1", &source.sin_addr);
    assert(local.accepts(source));
    inet_pton(AF_INET, "192.0.2.10", &source.sin_addr);
    assert(!local.accepts(source));
    ovsip::MediaSource remote(ovsip::json{{"media_source_host", "192.0.2.10"}});
    assert(remote.accepts(source));
    inet_pton(AF_INET, "192.0.2.11", &source.sin_addr);
    assert(!remote.accepts(source));
    inet_pton(AF_INET, "127.0.0.1", &source.sin_addr);
    assert(!remote.accepts(source));
    for (const auto *host : {"", "localhost", "192.0.2.999", "0.0.0.0", "255.255.255.255", "239.2.0.1"}) {
        bool invalid = false;
        try { ovsip::MediaSource bad(ovsip::json{{"media_source_host", host}}); }
        catch (const std::runtime_error &) { invalid = true; }
        assert(invalid);
    }
    ovsip::JsonStream stream;
    std::string first = R"({"event":"call","text":"escaped \" } [ ","nested":[{}]})";
    for (size_t i = 0; i + 1 < first.size(); ++i) assert(stream.push(&first[i], 1).empty());
    auto results = stream.push(first.data() + first.size() - 1, 1);
    assert(results.size() == 1 && results[0]["event"] == "call");
    auto combined = stream.push(" {}{} \n", 7); assert(combined.size() == 2);
    uint8_t rtp[17] = {0x80, 100, 0, 9, 0, 0, 0, 0, 1, 2, 3, 4, 42};
    auto p = ovsip::rtp_payload(rtp, 13, 100);
    assert(p.size == 1 && p.data[0] == 42 && p.ssrc == 0x01020304 && p.sequence == 9);
    bool rejected = false;
    try { ovsip::rtp_payload(rtp, 11, 100); } catch (...) { rejected = true; } assert(rejected);
    rtp[0] = 0x90; rejected = false;
    try { ovsip::rtp_payload(rtp, 13, 100); } catch (...) { rejected = true; } assert(rejected);
    uint8_t extended[23] = {0xb0,100,0,1,0,0,0,0,0,0,0,1,0xbe,0xde,0,1,0,0,0,0,42,0,2};
    auto padded = ovsip::rtp_payload(extended, sizeof(extended), 100);
    assert(padded.size == 1 && padded.data[0] == 42);
    extended[22] = 255; rejected = false;
    try { ovsip::rtp_payload(extended, sizeof(extended), 100); } catch (...) { rejected = true; } assert(rejected);
    ovsip::json config = {{"target_uri", "sip:801101@10.80.128.82:5060"}, {"dial_number", "801101"}};
    assert(ovsip::destination(config, "801101") == config["target_uri"]);
    rejected = false; try { ovsip::destination(config, "900"); } catch (...) { rejected = true; } assert(rejected);
    auto response = ovsip::response({{"event","call"},{"uuid","abc"}}, {{"id","xyz"}});
    assert(response["uuid"] == "abc" && response["request"]["event"] == "call");
    auto busy = ovsip::response({{"event","call"},{"uuid","busy"}}, ovsip::json::object(), 486, "Busy");
    assert(busy["error"]["code"] == 486 && busy["request"]["uuid"] == "busy");
    ovsip::json multi = {{"lines", ovsip::json::array({
        {{"rtp_port",8000},{"id","a"},{"loop_id","loop-a"},{"mode","incoming_auto"},{"extension","801103"}},
        {{"rtp_port",8002},{"id","b"},{"loop_id","loop-b"},{"mode","outgoing_auto"},{"target_uri","sip:801101@10.80.128.82:5060"},{"retry_delay_seconds",7}}
    })}};
    auto lines = ovsip::lines(multi);
    assert(lines[0]["rtp_port"] == 8000 && lines[1]["rtp_port"] == 8002 && lines[0]["rtcp_mux"] == "no");
    assert(lines.size() == 2 && ovsip::incoming(lines[0]) && ovsip::automatic(lines[1]));
    assert(lines[1]["retry_delay_seconds"] == 7 && lines[0]["media_port"] != lines[1]["media_port"]);
    multi["lines"][1]["loop_id"] = "loop-a";
    rejected = false; try { ovsip::lines(multi); } catch (...) { rejected = true; } assert(rejected);
    multi["lines"][1]["loop_id"] = "loop-b"; multi["lines"][1]["rtp_port"] = 8000;
    rejected = false; try { ovsip::lines(multi); } catch (...) { rejected = true; } assert(rejected);
    multi["lines"][1]["rtp_port"] = 8002;
    for (const auto *mode : {"no", "yes", "auto"}) {
        multi["lines"][0]["rtcp_mux"] = mode; assert(ovsip::lines(multi)[0]["rtcp_mux"] == mode);
    }
    multi["lines"][0]["rtcp_mux"] = "invalid";
    rejected = false; try { ovsip::lines(multi); } catch (...) { rejected = true; } assert(rejected);
    multi["lines"][0].erase("rtcp_mux"); multi["lines"][0].erase("rtp_port");
    rejected = false; try { ovsip::lines(multi); } catch (...) { rejected = true; } assert(rejected);
    std::cout << "Protocol tests passed\n";
}
