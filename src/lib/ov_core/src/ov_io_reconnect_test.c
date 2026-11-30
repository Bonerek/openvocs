// SPDX-License-Identifier: Apache-2.0
// Real loopback disconnects must not multiply a client's manager connections.
#include "../include/ov_io.h"
#include <ov_base/ov_time.h>
#include <ov_test/testrun.h>
#include <ov_test/ov_test.h>
#include <fcntl.h>
#include <string.h>
#include <unistd.h>

typedef struct {
    unsigned connected;
    unsigned closed;
} reconnect_state;

static void connected(void *userdata, int socket) {
    (void)socket;
    ((reconnect_state *)userdata)->connected++;
}

static void closed(void *userdata, int socket) {
    (void)socket;
    ((reconnect_state *)userdata)->closed++;
}

static bool received(void *userdata, int socket, const char *domain,
                     const ov_memory_pointer data) {
    (void)userdata; (void)socket; (void)domain; (void)data;
    return true;
}

static int reconnect_remains_single(ov_socket_transport transport) {
    reconnect_state state = {0};
    ov_event_loop *loop = ov_event_loop_default(
        (ov_event_loop_config){.max.sockets = 128, .max.timers = 128});
    testrun(loop);
    ov_io *io = ov_io_create((ov_io_config){
        .loop = loop, .limits.reconnect_interval_usec = 20000,
        // Keep the initial-input watchdog outside this reconnect test's runtime.
        .limits.timeout_usec = 30000000});
    testrun(io);

    int listener = ov_socket_create((ov_socket_configuration){
        .type = TCP, .host = "127.0.0.1", .port = 0}, false, NULL);
    testrun(listener >= 0);
    testrun(fcntl(listener, F_SETFL, O_NONBLOCK) == 0);
    ov_socket_data local = {0};
    testrun(ov_socket_get_data(listener, &local, NULL));
    ov_io_socket_config config = {
        .auto_reconnect = true,
        .socket = {.type = transport, .host = "127.0.0.1", .port = local.port},
        .callbacks = {.userdata = &state, .connected = connected,
                      .close = closed, .io = received}};
    if (transport == TLS)
        strncpy(config.ssl.ca.file, OV_TEST_CERT, PATH_MAX - 1);
    // The public API schedules asynchronous connection creation.
    ov_io_open_connection(io, config);

    int peer = -1;
    bool passed = true;
    for (unsigned round = 0; round < 4; ++round) {
        unsigned accepted = 0;
        uint64_t deadline = ov_time_get_current_time_usecs() + 2600000;
        while (ov_time_get_current_time_usecs() < deadline) {
            ov_event_loop_run(loop, OV_RUN_ONCE);
            int next = accept(listener, NULL, NULL);
            if (next >= 0) {
                ++accepted;
                if (peer >= 0) close(next);
                else peer = next;
            }
            if (accepted > 1 || state.connected > round + 1) {
                passed = false;
                break;
            }
        }
        if (accepted != 1 || state.connected != round + 1 ||
            state.closed != round) passed = false;
        testrun_log("%s reconnect round %u: accepted=%u connected=%u closed=%u",
                    ov_socket_transport_to_string(transport), round, accepted,
                    state.connected, state.closed);
        if (!passed) break;
        if (round < 3) {
            if (transport == TCP) shutdown(peer, SHUT_RDWR);
            else {
                // Reset an unfinished TLS handshake to exercise SSL client errors.
                struct linger reset = {.l_onoff = 1, .l_linger = 0};
                setsockopt(peer, SOL_SOCKET, SO_LINGER, &reset, sizeof(reset));
            }
            close(peer);
            peer = -1;
        }
    }
    if (peer >= 0) close(peer);
    close(listener);
    io = ov_io_free(io);
    loop = ov_event_loop_free(loop);
    testrun(passed);
    testrun(state.connected == 4);
    return testrun_log_success();
}

static int test_tcp_reconnect_remains_single(void) {
    return reconnect_remains_single(TCP);
}

static int test_tls_reconnect_remains_single(void) {
    return reconnect_remains_single(TLS);
}

OV_TEST_RUN("ov_io reconnect regression", test_tcp_reconnect_remains_single,
            test_tls_reconnect_remains_single);
