/***
        ------------------------------------------------------------------------

        Copyright (c) 2024 German Aerospace Center DLR e.V. (GSOC)

        Licensed under the Apache License, Version 2.0 (the "License");
        you may not use this file except in compliance with the License.
        You may obtain a copy of the License at

                http://www.apache.org/licenses/LICENSE-2.0

        Unless required by applicable law or agreed to in writing, software
        distributed under the License is distributed on an "AS IS" BASIS,
        WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
        See the License for the specific language governing permissions and
        limitations under the License.

        This file is part of the openvocs project. https://openvocs.org

        ------------------------------------------------------------------------
*//**
        @file           ov_ice_proxy_multiplexing_test.c
        @author         Markus

        @date           2024-07-26


        ------------------------------------------------------------------------
*/
#include "ov_ice_proxy_multiplexing.c"
#include <ov_test/testrun.h>

/*
 *      ------------------------------------------------------------------------
 *
 *      TEST CASES                                                      #CASES
 *
 *      ------------------------------------------------------------------------
 */

static void free_test_candidates(ov_ice_proxy *proxy) {
    free(proxy->candidate.string);
    for (size_t i = 0; i < proxy->additional_candidate_count; ++i)
        free(proxy->additional_candidates[i].string);
    free(proxy->additional_candidates);
}

static ov_ice_proxy candidate_proxy() {
    ov_ice_proxy proxy = {0};
    proxy.local.sa.ss_family = AF_INET;
    proxy.candidate.type = OV_ICE_HOST;
    proxy.candidate.transport = UDP;
    proxy.candidate.component_id = 1;
    proxy.candidate.priority = 2130706431;
    proxy.candidate.port = 50000;
    snprintf((char *)proxy.candidate.foundation, sizeof(proxy.candidate.foundation), "test");
    return proxy;
}

int test_concrete_host_candidates() {
    ov_ice_proxy proxy = candidate_proxy();
    testrun(!add_ipv4_host_candidate(NULL, "10.33.64.40"));
    testrun(!add_ipv4_host_candidate(&proxy, "0.0.0.0"));
    testrun(!add_ipv4_host_candidate(&proxy, "invalid"));
    testrun(add_ipv4_host_candidate(&proxy, "10.33.64.40"));
    testrun(add_ipv4_host_candidate(&proxy, "10.80.128.252"));
    testrun(add_ipv4_host_candidate(&proxy, "10.33.64.40"));
    testrun(add_ipv4_host_candidate(&proxy, "10.80.128.252"));
    testrun(proxy.additional_candidate_count == 1);
    testrun(strstr(proxy.candidate.string, "10.33.64.40 50000 typ host"));
    testrun(strstr(proxy.additional_candidates[0].string, "10.80.128.252 50000 typ host"));
    testrun(proxy.additional_candidates[0].priority < proxy.candidate.priority);
    testrun(is_local_candidate_address(&proxy, "10.33.64.40"));
    testrun(is_local_candidate_address(&proxy, "10.80.128.252"));
    testrun(!is_local_candidate_address(&proxy, "0.0.0.0"));
    testrun(!is_local_candidate_address(&proxy, "198.51.100.1"));
    testrun(strcmp((char *)proxy.candidate.foundation,
                   (char *)proxy.additional_candidates[0].foundation));
    free_test_candidates(&proxy);
    return testrun_log_success();
}

int test_fixed_bind_keeps_single_candidate() {
    ov_ice_proxy proxy = candidate_proxy();
    snprintf(proxy.local.host, sizeof(proxy.local.host), "127.0.0.1");
    snprintf(proxy.candidate.addr, sizeof(proxy.candidate.addr), "127.0.0.1");
    testrun(configure_host_candidates(&proxy));
    testrun(proxy.additional_candidate_count == 0);
    testrun(strstr(proxy.candidate.string, "127.0.0.1 50000 typ host"));
    free_test_candidates(&proxy);
    return testrun_log_success();
}

int test_wildcard_offers_concrete_interfaces() {
    ov_ice_proxy proxy = candidate_proxy();
    snprintf(proxy.local.host, sizeof(proxy.local.host), "0.0.0.0");
    snprintf(proxy.candidate.addr, sizeof(proxy.candidate.addr), "0.0.0.0");
    testrun(configure_host_candidates(&proxy));
    testrun(!strstr(proxy.candidate.string, " 0.0.0.0 "));
    for (size_t i = 0; i < proxy.additional_candidate_count; ++i)
        testrun(!strstr(proxy.additional_candidates[i].string, " 0.0.0.0 "));
    ov_sdp_description description = {0};
    testrun(strcmp(get_connection(&proxy, &description).address, "0.0.0.0"));
    free_test_candidates(&proxy);

    return testrun_log_success();
}

/*----------------------------------------------------------------------------*/

/*
 *      ------------------------------------------------------------------------
 *
 *      TEST CLUSTER                                                    #CLUSTER
 *
 *      ------------------------------------------------------------------------
 */

int all_tests() {

    testrun_init();
    testrun_test(test_concrete_host_candidates);
    testrun_test(test_fixed_bind_keeps_single_candidate);
    testrun_test(test_wildcard_offers_concrete_interfaces);

    return testrun_counter;
}

/*
 *      ------------------------------------------------------------------------
 *
 *      TEST EXECUTION                                                  #EXEC
 *
 *      ------------------------------------------------------------------------
 */

testrun_run(all_tests);
