// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <nlohmann/json.hpp>
#include <cstdint>
#include <cctype>
#include <stdexcept>
#include <string>
#include <vector>

namespace ovsip {
using json = nlohmann::json;

// OPENVOCS sends concatenated JSON objects over TCP, without length headers.
class JsonStream {
    std::string buffer;
public:
    std::vector<json> push(const char *data, size_t size) {
        buffer.append(data, size);
        if (buffer.size() > 1024 * 1024) throw std::runtime_error("JSON input limit exceeded");
        std::vector<json> result;
        size_t begin = 0;
        while (begin < buffer.size()) {
            while (begin < buffer.size() && isspace(static_cast<unsigned char>(buffer[begin]))) ++begin;
            if (begin == buffer.size()) break;
            if (buffer[begin] != '{') throw std::runtime_error("Expected JSON object");
            int depth = 0; bool quoted = false, escaped = false, complete = false;
            for (size_t i = begin; i < buffer.size(); ++i) {
                char c = buffer[i];
                if (quoted) {
                    if (escaped) escaped = false;
                    else if (c == '\\') escaped = true;
                    else if (c == '"') quoted = false;
                } else if (c == '"') quoted = true;
                else if (c == '{' || c == '[') ++depth;
                else if (c == '}' || c == ']') {
                    if (--depth == 0) {
                        result.push_back(json::parse(buffer.substr(begin, i - begin + 1)));
                        begin = i + 1; complete = true; break;
                    }
                }
            }
            if (!complete) break;
        }
        buffer.erase(0, begin);
        return result;
    }
};

inline json response(const json &request, const json &value = json::object(),
                     int code = 0, const std::string &description = "") {
    json out = {{"event", request.at("event")}, {"uuid", request.at("uuid")},
                {"request", request}, {"response", value}};
    if (code) out["error"] = {{"code", code}, {"description", description}};
    return out;
}

struct RtpPayload { const uint8_t *data; size_t size; uint32_t ssrc; uint16_t sequence; };
inline RtpPayload rtp_payload(const uint8_t *p, size_t n, unsigned type) {
    if (n < 12 || (p[0] >> 6) != 2 || (p[1] & 127) != type)
        throw std::runtime_error("Unexpected RTP packet");
    size_t offset = 12 + 4 * (p[0] & 15);
    if (offset > n) throw std::runtime_error("Truncated RTP CSRC list");
    if (p[0] & 16) {
        if (offset + 4 > n) throw std::runtime_error("Truncated RTP extension");
        size_t words = (size_t(p[offset + 2]) << 8) | p[offset + 3];
        offset += 4 + 4 * words;
    }
    size_t end = n;
    if (p[0] & 32) {
        if (!p[n - 1] || p[n - 1] > end - (offset <= end ? offset : end))
            throw std::runtime_error("Invalid RTP padding");
        end -= p[n - 1];
    }
    if (offset >= end) throw std::runtime_error("Empty or truncated RTP payload");
    uint32_t ssrc = (uint32_t(p[8]) << 24) | (uint32_t(p[9]) << 16) |
                    (uint32_t(p[10]) << 8) | p[11];
    return {p + offset, end - offset, ssrc, uint16_t((unsigned(p[2]) << 8) | p[3])};
}

inline std::string destination(const json &config, const std::string &input) {
    auto target = config.at("target_uri").get<std::string>();
    auto number = config.at("dial_number").get<std::string>();
    if (input != target && input != number && "sip:" + input != target)
        throw std::runtime_error("Destination is not allowed by gateway configuration");
    return target;
}
} // namespace ovsip
