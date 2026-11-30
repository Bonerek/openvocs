// SPDX-License-Identifier: Apache-2.0
// Shared vertical popover for ordinary loops and both SIP widget variants.
const styles = new CSSStyleSheet();
styles.replaceSync(`
#loop_volume { display: flex; align-items: center; justify-content: flex-start; gap: .35em; cursor: pointer; }
#loop_volume .icon, #loop_volume .fluentui_icon { flex: 0 0 auto; margin: 0 0 0 .5em; }
#loop_volume #loop_volume_indicator_value { display: inline !important; width: auto; flex: 0 0 auto; margin: 0; text-align: left; font-variant-numeric: tabular-nums; }
#loop_volume #loop_volume_indicator_value::after { content: none; }
#loop_volume:focus-visible { outline: 2px solid white; outline-offset: -3px; }
#loop_volume_input_container[popover] {
    display: none !important; position: fixed; inset: auto; margin: 0;
    box-sizing: border-box; width: 2.6rem; min-height: 0; max-height: none;
    padding: .4rem .2rem; border: 1px solid #999; border-radius: .3rem;
    background: #353338; color: white; box-shadow: 0 4px 18px #0009;
    flex: none; align-items: center; justify-content: center; gap: .4rem;
}
#loop_volume_input_container[popover]:popover-open { display: flex !important; flex-direction: column; }
#loop_volume_input_container[popover] #loop_volume_input {
    writing-mode: vertical-lr; direction: rtl; appearance: auto; -webkit-appearance: auto;
    accent-color: #eee; width: 2rem; height: 100%;
    min-width: 0; max-width: none; margin: 0; padding: 0; border: 0;
    border-radius: 0; background: transparent; flex: none; touch-action: none;
}
`);

export function syncVolumeControl(loop) {
    const root = loop.shadowRoot;
    const button = root.querySelector("#loop_volume");
    const panel = root.querySelector("#loop_volume_input_container[popover]");
    const slider = panel?.querySelector("input");
    if (!button || !panel || !slider) return;
    const indicator = root.querySelector("#loop_volume_indicator_value");
    if (indicator) indicator.textContent = slider.value + "%";
    slider.setAttribute("aria-valuetext", slider.value + "%");
    button.setAttribute("aria-label", `Volume ${loop.name}: ${slider.value} %`);
    button.setAttribute("aria-disabled", String(slider.disabled));
    button.tabIndex = slider.disabled ? -1 : 0;
    if (slider.disabled && panel.matches(":popover-open")) panel.hidePopover();
}

export function setupVolumeControl(loop) {
    const root = loop.shadowRoot;
    const button = root.querySelector("#loop_volume");
    const panel = root.querySelector("#loop_volume_input_container");
    const slider = panel?.querySelector("input");
    if (!button || !panel || !slider || panel.hasAttribute("popover")) return;
    // RC's ordinary loop template no longer includes a percentage label.
    if (!root.querySelector("#loop_volume_indicator_value")) {
        const indicator = document.createElement("span");
        indicator.id = "loop_volume_indicator_value";
        button.appendChild(indicator);
    }
    root.adoptedStyleSheets = [...root.adoptedStyleSheets, styles];
    panel.setAttribute("popover", "auto");
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", "Loop volume");
    slider.setAttribute("aria-label", "Volume");
    slider.setAttribute("aria-orientation", "vertical");
    slider.step = "1";
    // The panel is outside the button and grid; the top layer avoids clipping.
    root.appendChild(panel);
    button.setAttribute("role", "button");
    button.setAttribute("aria-haspopup", "dialog");
    button.setAttribute("aria-expanded", "false");
    button.setAttribute("aria-controls", panel.id);
    const open = () => {
        if (slider.disabled || button.classList.contains("disabled")) return;
        if (panel.matches(":popover-open")) { panel.hidePopover(); return; }
        syncVolumeControl(loop);
        const anchor = button.getBoundingClientRect();
        const speaker = button.querySelector(".icon, .fluentui_icon")?.getBoundingClientRect() || anchor;
        const top = Math.max(6, loop.getBoundingClientRect().top + 6);
        const availableAbove = Math.min(innerHeight - 6, speaker.top) - top - 6;
        panel.style.height = Math.min(innerHeight - 12,
            availableAbove >= 56 ? availableAbove : 140) + "px";
        panel.showPopover();
        const bounds = panel.getBoundingClientRect();
        const x = Math.max(6, Math.min(innerWidth - bounds.width - 6,
            speaker.left + speaker.width / 2 - bounds.width / 2));
        const above = speaker.top - bounds.height - 6;
        const y = above >= 6 ? above : Math.max(6, Math.min(innerHeight - bounds.height - 6, speaker.bottom + 6));
        panel.style.left = x + "px";
        panel.style.top = y + "px";
        slider.focus({ preventScroll: true });
    };
    button.onclick = open;
    button.onkeydown = event => {
        if (event.key === "Enter" || event.key === " ") {
            event.preventDefault(); event.stopPropagation(); open();
        }
    };
    panel.addEventListener("keydown", event => event.stopPropagation());
    panel.addEventListener("toggle", () => button.setAttribute("aria-expanded", String(panel.matches(":popover-open"))));
    slider.addEventListener("input", () => syncVolumeControl(loop));
    syncVolumeControl(loop);
}
