// SPDX-License-Identifier: Apache-2.0
// Independent inbound/outbound SIP/UDP bridges. PJSIP owns SIP and codecs.
#include "protocol.hpp"
#include <pjsua-lib/pjsua.h>
#include <opus/opus.h>
#include <arpa/inet.h>
#include <sys/socket.h>
#include <poll.h>
#include <unistd.h>
#include <fcntl.h>
#include <signal.h>
#include <atomic>
#include <chrono>
#include <deque>
#include <fstream>
#include <functional>
#include <iostream>
#include <map>
#include <memory>
#include <mutex>
#include <random>
#include <array>
#include <cerrno>
#include <cstring>

using ovsip::json;
using Clock = std::chrono::steady_clock;
static volatile sig_atomic_t stopping = 0;
static void signal_stop(int) { stopping = 1; }
static void log(const std::string &s) { std::cerr << "ov_sip_gateway: " << s << std::endl; }
static std::string str(pj_str_t s) { return std::string(s.ptr, s.slen); }
static void check(pj_status_t s, const char *what) {
    if (s != PJ_SUCCESS) { char err[PJ_ERR_MSG_SIZE]; pj_strerror(s, err, sizeof(err));
        throw std::runtime_error(std::string(what) + ": " + err); }
}
static std::string uuid() {
    static std::mt19937 rng(std::random_device{}());
    char out[37]; snprintf(out, sizeof(out), "%08x-%04x-4%03x-a%03x-%04x%08x",
        unsigned(rng()), unsigned(rng() & 65535), unsigned(rng() & 4095),
        unsigned(rng() & 4095), unsigned(rng() & 65535), unsigned(rng()));
    return out;
}
static sockaddr_in address(const std::string &host, int port) {
    sockaddr_in a{}; a.sin_family = AF_INET; a.sin_port = htons(port);
    if (port < 1 || port > 65535 || inet_pton(AF_INET, host.c_str(), &a.sin_addr) != 1)
        throw std::runtime_error("Invalid IPv4 socket address: " + host);
    return a;
}

struct Media {
    pjmedia_port port{};
    std::mutex mutex;
    OpusEncoder *encoder = nullptr;
    OpusDecoder *decoder = nullptr;
    std::deque<int16_t> to_sip;
    int tx_socket = -1;
    sockaddr_in multicast{};
    bool enabled = false;
    uint32_t ssrc = 0, timestamp = 0;
    uint16_t sequence = 0;
    uint32_t rx_ssrc = 0;
    uint16_t rx_sequence = 0;
    bool have_sequence = false;
    std::atomic<uint64_t> encoded{0}, decoded{0}, underruns{0}, discarded{0};

    static pj_status_t get_frame(pjmedia_port *p, pjmedia_frame *frame) {
        auto &m = *static_cast<Media *>(p->port_data.pdata);
        std::lock_guard<std::mutex> lock(m.mutex);
        auto *samples = static_cast<int16_t *>(frame->buf);
        const size_t count = frame->size / sizeof(int16_t);
        if (m.enabled && m.to_sip.size() < count) ++m.underruns;
        for (size_t i = 0; i < count; ++i) {
            samples[i] = 0;
            if (m.enabled && !m.to_sip.empty()) { samples[i] = m.to_sip.front(); m.to_sip.pop_front(); }
        }
        frame->type = PJMEDIA_FRAME_TYPE_AUDIO;
        return PJ_SUCCESS;
    }
    static pj_status_t put_frame(pjmedia_port *p, pjmedia_frame *frame) {
        auto &m = *static_cast<Media *>(p->port_data.pdata);
        std::lock_guard<std::mutex> lock(m.mutex);
        if (!m.enabled || frame->type != PJMEDIA_FRAME_TYPE_AUDIO || frame->size != 1920)
            return PJ_SUCCESS;
        uint8_t packet[1500]{};
        int bytes = opus_encode(m.encoder, static_cast<opus_int16 *>(frame->buf),
                                960, packet + 12, sizeof(packet) - 12);
        if (bytes < 0) return PJ_SUCCESS;
        packet[0] = 0x80; packet[1] = 100;
        uint16_t seq = htons(m.sequence++); uint32_t ts = htonl(m.timestamp), ss = htonl(m.ssrc);
        memcpy(packet + 2, &seq, 2); memcpy(packet + 4, &ts, 4); memcpy(packet + 8, &ss, 4);
        m.timestamp += 960;
        if (sendto(m.tx_socket, packet, bytes + 12, 0,
                   reinterpret_cast<sockaddr *>(&m.multicast), sizeof(m.multicast)) == bytes + 12)
            ++m.encoded;
        return PJ_SUCCESS;
    }
    void init(pj_pool_t *pool, const std::string &interface) {
        int error;
        encoder = opus_encoder_create(48000, 1, OPUS_APPLICATION_VOIP, &error);
        if (!encoder || error) throw std::runtime_error("Cannot create Opus encoder");
        decoder = opus_decoder_create(48000, 1, &error);
        if (!decoder || error) throw std::runtime_error("Cannot create Opus decoder");
        opus_encoder_ctl(encoder, OPUS_SET_BITRATE(32000));
        tx_socket = socket(AF_INET, SOCK_DGRAM, 0);
        if (tx_socket < 0) throw std::runtime_error("Cannot open multicast sender");
        in_addr iface{};
        if (inet_pton(AF_INET, interface.c_str(), &iface) != 1 ||
            setsockopt(tx_socket, IPPROTO_IP, IP_MULTICAST_IF, &iface, sizeof(iface)) < 0)
            throw std::runtime_error("Cannot select multicast interface");
        unsigned char ttl = 1;
        setsockopt(tx_socket, IPPROTO_IP, IP_MULTICAST_TTL, &ttl, sizeof(ttl));
        pj_str_t name = pj_str(const_cast<char *>("openvocs-sip"));
        check(pjmedia_port_info_init(&port.info, &name, PJMEDIA_SIG_CLASS_PORT_AUD('O','V'),
                                    48000, 1, 16, 960), "media port info");
        port.port_data.pdata = this; port.get_frame = get_frame; port.put_frame = put_frame;
        // Media storage outlives pjsua_destroy(), including async bridge removal.
        port.on_destroy = [](pjmedia_port *) -> pj_status_t { return PJ_SUCCESS; };
        (void)pool;
    }
    void reset(uint32_t id) {
        std::lock_guard<std::mutex> lock(mutex);
        enabled = false; to_sip.clear(); ssrc = id; timestamp = 0; sequence = 0;
        multicast = {}; // A new call must resolve its own multicast destination.
        have_sequence = false;
        opus_encoder_ctl(encoder, OPUS_RESET_STATE); opus_decoder_ctl(decoder, OPUS_RESET_STATE);
    }
    void receive(const uint8_t *packet, size_t size) {
        std::lock_guard<std::mutex> lock(mutex);
        if (!enabled) return;
        try {
            auto payload = ovsip::rtp_payload(packet, size, 100);
            if (have_sequence && rx_ssrc == payload.ssrc) {
                uint16_t distance = payload.sequence - rx_sequence;
                if (distance == 0 || distance >= 32768) { ++discarded; return; }
            }
            rx_ssrc = payload.ssrc; rx_sequence = payload.sequence; have_sequence = true;
            int16_t pcm[5760];
            int count = opus_decode(decoder, payload.data, payload.size, pcm, 5760, 0);
            if (count < 0) { ++discarded; return; }
            // A bounded PCM queue prevents growing delay after a scheduling stall.
            if (to_sip.size() + count > 9600) { to_sip.clear(); ++discarded; }
            to_sip.insert(to_sip.end(), pcm, pcm + count); ++decoded;
        } catch (const std::exception &) { ++discarded; }
    }
    ~Media() { if (tx_socket >= 0) close(tx_socket); if (encoder) opus_encoder_destroy(encoder);
               if (decoder) opus_decoder_destroy(decoder); }
};

struct SipEvent { int call; int state; int status; int slot; std::string id, text, target; };
#include "gateway_runtime.hpp"

int main(int argc, char **argv) {
    signal(SIGINT, signal_stop); signal(SIGTERM, signal_stop); signal(SIGPIPE, SIG_IGN);
    try {
        if (argc != 3 || std::string(argv[1]) != "-c") throw std::runtime_error("Usage: ov_sip_gateway -c config.json");
        std::ifstream file(argv[2]); if (!file) throw std::runtime_error("Cannot open configuration");
        json config; file >> config;
        Gateway gateway(config); gateway.init(); gateway.run(); return 0;
    } catch (const std::exception &e) { log(e.what()); return 1; }
}
