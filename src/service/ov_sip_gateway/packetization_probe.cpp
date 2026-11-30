// SPDX-License-Identifier: Apache-2.0
// Isolated loopback-only PJSIP harness: no OPENVOCS backend or external calls.
#include "packetization.hpp"
#include <csignal>
#include <cstdlib>
#include <iostream>
#include <thread>
#include <chrono>

static unsigned ptime;
static volatile sig_atomic_t stop = 0;
static void stopped(int) { stop = 1; }
static void checked(pj_status_t status) {
    if (status != PJ_SUCCESS) { std::cerr << "PJSIP failure " << status << std::endl; std::exit(1); }
}
static void sdp_created(pjsua_call_id, pjmedia_sdp_session *sdp, pj_pool_t *pool,
                         const pjmedia_sdp_session *) {
    checked(ovsip::advertise_ptime(sdp, pool, ptime));
}
static void incoming(pjsua_acc_id, pjsua_call_id call, pjsip_rx_data *) {
    checked(pjsua_call_answer(call, 200, nullptr, nullptr));
}
static void media_state(pjsua_call_id call) {
    pjsua_call_info info;
    checked(pjsua_call_get_info(call, &info));
    if (info.media_status == PJSUA_CALL_MEDIA_ACTIVE) {
        checked(pjsua_conf_connect(0, info.conf_slot));
        checked(pjsua_conf_connect(info.conf_slot, 0));
    }
}
int main(int argc, char **argv) {
    if (argc != 3) return 2;
    ptime = std::strtoul(argv[1], nullptr, 10);
    unsigned port = std::strtoul(argv[2], nullptr, 10);
    std::signal(SIGINT, stopped); std::signal(SIGTERM, stopped);
    checked(pjsua_create());
    pjsua_config ua; pjsua_config_default(&ua);
    ua.cb.on_incoming_call = incoming; ua.cb.on_call_media_state = media_state;
    ua.cb.on_call_sdp_created = sdp_created;
    pjsua_logging_config logging; pjsua_logging_config_default(&logging);
    logging.level = logging.console_level = 0;
    pjsua_media_config media; pjsua_media_config_default(&media);
    media.clock_rate = media.snd_clock_rate = 48000;
    media.channel_count = 1; media.audio_frame_ptime = 20;
    media.ptime = ptime; media.no_vad = PJ_TRUE; media.ec_tail_len = 0;
    checked(pjsua_init(&ua, &logging, &media));
    pjsua_transport_config transport; pjsua_transport_config_default(&transport);
    transport.bound_addr = pj_str(const_cast<char *>("127.0.0.1")); transport.port = port;
    pjsua_transport_id id;
    checked(pjsua_transport_create(PJSIP_TRANSPORT_UDP, &transport, &id));
    pjsua_acc_id account;
    checked(pjsua_acc_add_local(id, PJ_TRUE, &account));
    pj_str_t all = pj_str(const_cast<char *>("*")); checked(pjsua_codec_set_priority(&all, 0));
    pj_str_t pcmu = pj_str(const_cast<char *>("PCMU/8000/1")); checked(pjsua_codec_set_priority(&pcmu, 255));
    pj_str_t pcma = pj_str(const_cast<char *>("PCMA/8000/1")); checked(pjsua_codec_set_priority(&pcma, 254));
    checked(ovsip::configure_codec_ptime(ptime));
    checked(pjsua_start()); checked(pjsua_set_null_snd_dev());
    std::cout << "READY" << std::endl;
    for (int i = 0; !stop && i < 300; ++i) std::this_thread::sleep_for(std::chrono::milliseconds(100));
    pjsua_destroy();
}
