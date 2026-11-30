// SPDX-License-Identifier: Apache-2.0
import * as CSS from "/css/css.js";
import Loop from "/components/loops/loop/loop.js";
import * as Websockets from "/lib/ov_websocket_list.js";
import * as Lines from "/extensions/sip/line_status.js";

// Phone icons use the same rounded outline in each call state.
function phoneIcon(action) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.7");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    const paths = action === "cancel" ? [
        "M10.68 13.31a16 16 0 0 0 3.41 2l1.27-1.27a2 2 0 0 1 2.11-.45c.7.26 1.44.44 2.19.54A2 2 0 0 1 22 16.16v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6A19.79 19.79 0 0 1 2.12 3.4 2 2 0 0 1 4.11 1.2h3a2 2 0 0 1 2 1.72c.1.75.28 1.48.54 2.19a2 2 0 0 1-.45 2.11L7.93 8.49",
        "M2 2l20 20"
    ] : [
        "M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.1.96.34 1.9.7 2.79a2 2 0 0 1-.45 2.11L8.09 9.89a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.89.36 1.83.6 2.79.7A2 2 0 0 1 22 16.92z"
    ];
    const drawing = document.createElementNS(svg.namespaceURI, "g");
    if (action === "hangup")
        drawing.setAttribute("transform", "translate(12 12) rotate(135) scale(.85) translate(-12 -12)");
    svg.appendChild(drawing);
    for (const d of paths) {
        const path = document.createElementNS(svg.namespaceURI, "path");
        path.setAttribute("d", d);
        drawing.appendChild(path);
    }
    return svg;
}

class SipLineLoop extends Loop {
    #options = {};
    #line;
    #unsubscribe;
    #busy = false;
    #gateway = false;
    parse(id, data, position) {
        this.#options = data.sip || {};
        super.parse(id, data, position);
    }
    async connectedCallback() {
        this.shadowRoot.adoptedStyleSheets = [await CSS.normalize_style_sheet, await CSS.ov_basic_style_sheet,
            await Loop.style_sheet, await SipLineLoop.styles];
        this.shadowRoot.replaceChildren((await SipLineLoop.template).content.cloneNode(true));
        this.setup();
        this.#unsubscribe = Lines.subscribe(status => {
            this.#gateway = !!status;
            this.#line = status?.lines?.[this.loop_id];
            this.#updateLine();
        });
        this.#updateLine();
    }
    disconnectedCallback() {
        this.#unsubscribe?.();
    }
    set sip_offline(value) { if (value) { this.#gateway = false; this.#updateLine(); } }
    add_call() { Lines.refresh(); }
    update_state() {
        super.update_state();
    }
    async #perform(action, call = this.#line?.call) {
        if (this.#busy) return;
        this.#busy = true; this.#updateLine();
        const error = this.shadowRoot.querySelector("#sip_error");
        error.textContent = "";
        try {
            if (action === "call") await Lines.dial(this.loop_id);
            else await Lines.action(this.loop_id, call, action);
        } catch (e) {
            error.textContent = e?.description || "Action failed. Refreshing line status.";
            throw e;
        } finally { this.#busy = false; await Lines.refresh(); this.#updateLine(); }
    }
    #updateLine() {
        const label = this.shadowRoot.querySelector("#sip_line_status");
        if (!label) return;
        const line = this.#line;
        const mode = line?.mode || this.#options.mode;
        const state = this.#gateway ? (line?.state || "disabled") : "unavailable";
        const texts = { disconnected: "Disconnected", disabled: "Line disabled", unavailable: "Gateway unavailable",
            incoming: "Incoming call", preparing: "Connecting", answering: "Answering",
            dialing: "Dialing", ringing: "Ringing", connected: "Connected" };
        label.textContent = state === "retry_wait" ? `Retry in ${line.retry_in_seconds} s` : texts[state] || "Disconnected";
        label.title = line?.last_error || "";
        this.setAttribute("sip-line-state", state);
        this.setAttribute("sip-line-mode", mode || "");
        const controls = this.shadowRoot.querySelector("#sip_controls");
        controls.replaceChildren();
        const rights = this.#options.roles?.[Websockets.user()?.role];
        const permitted = rights === true || rights === false;
        const automatic = mode === "incoming_auto" || mode === "outgoing_auto";
        const add = (text, action, enabled = true) => {
            const button = document.createElement("button");
            button.textContent = text; button.dataset.action = action;
            if (["call", "cancel", "hangup", "answer", "reject"].includes(action)) {
                button.classList.add("sip-phone-action");
                button.setAttribute("aria-label", text);
                button.title = text;
                button.replaceChildren(phoneIcon(action === "reject" ? "hangup" : action));
            }
            button.disabled = this.#busy || !enabled;
            button.onclick = () => this.#perform(action).catch(() => {});
            controls.appendChild(button);
        };
        if (this.#gateway && permitted && !automatic && line) {
            if (mode === "incoming_manual" && state === "incoming") {
                add("Answer", "answer"); add("Decline", "reject");
            } else if (line.call) {
                add(state === "connected" ? "Hang up" : "Cancel", state === "connected" ? "hangup" : "cancel");
            } else if (mode === "outgoing_manual" && rights === true && state !== "disabled") add("Call", "call");
        }
        controls.hidden = !controls.children.length;
        this.toggleAttribute("sip-actions", controls.children.length > 0);
    }
    static styles = CSS.fetch_style_sheet("/extensions/sip/components/loop/line_loop.css");
    static template = (async () => {
        const text = await (await fetch("/extensions/sip/components/loop/line_loop.html")).text();
        return new DOMParser().parseFromString(text, "text/html").querySelector("template");
    })();
}
customElements.define("ov-sip-line-loop", SipLineLoop);
