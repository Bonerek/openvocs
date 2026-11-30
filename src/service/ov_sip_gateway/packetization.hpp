// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <pjsua-lib/pjsua.h>
#include <cstdio>
#include <initializer_list>

namespace ovsip {
inline pj_status_t configure_codec_ptime(unsigned ptime) {
    if (ptime < 10 || ptime > 120 || ptime % 10) return PJ_EINVAL;
    for (const char *name : {"PCMU/8000/1", "PCMA/8000/1"}) {
        pj_str_t codec = pj_str(const_cast<char *>(name));
        pjmedia_codec_param parameter{};
        pj_status_t status = pjsua_codec_get_param(&codec, &parameter);
        if (status != PJ_SUCCESS) return status;
        if (!parameter.info.frm_ptime || ptime % parameter.info.frm_ptime) return PJ_EINVAL;
        parameter.setting.frm_per_pkt = ptime / parameter.info.frm_ptime;
        status = pjsua_codec_set_param(&codec, &parameter);
        if (status != PJ_SUCCESS) return status;
    }
    return PJ_SUCCESS;
}

inline pj_status_t advertise_ptime(pjmedia_sdp_session *sdp, pj_pool_t *pool,
                                  unsigned ptime) {
    if (!sdp || !pool || ptime < 10 || ptime > 120 || ptime % 10) return PJ_EINVAL;
    char text[8];
    std::snprintf(text, sizeof(text), "%u", ptime);
    pj_str_t value = pj_str(text);
    for (unsigned i = 0; i < sdp->media_count; ++i) {
        auto *media = sdp->media[i];
        if (pj_strcmp2(&media->desc.media, "audio")) continue;
        pjmedia_sdp_media_remove_all_attr(media, "ptime");
        auto *attribute = pjmedia_sdp_attr_create(pool, "ptime", &value);
        if (!attribute) return PJ_ENOMEM;
        pj_status_t status = pjmedia_sdp_media_add_attr(media, attribute);
        if (status != PJ_SUCCESS) return status;
    }
    return PJ_SUCCESS;
}
} // namespace ovsip
