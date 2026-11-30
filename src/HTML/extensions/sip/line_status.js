// SPDX-License-Identifier: Apache-2.0
import * as Websockets from "/lib/ov_websocket_list.js";

const subscribers = new Set();
let timer, polling = false;
export async function refresh() {
    if (polling || !subscribers.size) return;
    polling = true;
    let status;
    try {
        const ws = Websockets.current_lead_websocket;
        if (!ws || !ws.authenticated) throw Error("Gateway unavailable");
        status = (await ws.send_event("sip_get_status")).status;
        if (!status?.registered) throw Error("Gateway unavailable");
    } catch { status = null; }
    finally { polling = false; }
    for (const callback of subscribers) callback(status);
}
export function subscribe(callback) {
    subscribers.add(callback);
    if (!timer) timer = setInterval(refresh, 1000);
    refresh();
    return () => {
        subscribers.delete(callback);
        if (!subscribers.size) { clearInterval(timer); timer = undefined; }
    };
}
export async function action(loop, call, actionName) {
    const ws = Websockets.current_lead_websocket;
    const result = await ws.send_event("sip_action", { loop, call, action: actionName });
    await refresh();
    return result;
}
export async function dial(loop) {
    const result = await Websockets.current_lead_websocket.send_event("sip_call", { loop, destination: "configured" });
    await refresh();
    return result;
}
