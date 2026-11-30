// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "protocol.hpp"
#include <arpa/inet.h>

namespace ovsip {
// One explicitly trusted mixer address; binding and SIP signalling are separate.
class MediaSource {
    in_addr allowed{};
public:
    explicit MediaSource(const json &config) {
        const auto host = config.value("media_source_host", "127.0.0.1");
        if (inet_pton(AF_INET, host.c_str(), &allowed) != 1 ||
            allowed.s_addr == htonl(INADDR_ANY) ||
            allowed.s_addr == htonl(INADDR_BROADCAST) ||
            IN_MULTICAST(ntohl(allowed.s_addr)))
            throw std::runtime_error("media_source_host must be a unicast IPv4 address: " + host);
    }
    bool accepts(const sockaddr_in &source) const {
        return source.sin_family == AF_INET && source.sin_addr.s_addr == allowed.s_addr;
    }
};
} // namespace ovsip
