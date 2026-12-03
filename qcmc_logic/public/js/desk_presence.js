/* Short-lived presence only: no input contents, routes or productivity data. */
(() => {
    if (window.qcmcDeskPresenceStarted) return;
    window.qcmcDeskPresenceStarted = true;
    let lastInteraction = Date.now();
    let lastSent = 0;
    let pending = false;
    const method = "qcmc_logic.qcmc_logics.page.user_transaction_dashboard.user_transaction_dashboard.desk_presence_heartbeat";
    async function heartbeat() {
        if (document.hidden || !frappe.session?.user || frappe.session.user === "Guest" ||
            Date.now() - lastInteraction > 60000 || Date.now() - lastSent < 30000 || pending) return;
        lastSent = Date.now();
        pending = true;
        try {
            await frappe.call({method, type: "POST", silent: true, error: () => {}});
        } catch (error) {
            // Presence must never interrupt ordinary Desk use.
        } finally {
            pending = false;
        }
    }
    function interact() {
        lastInteraction = Date.now();
        heartbeat();
    }
    for (const event of ["pointerdown", "keydown", "touchstart", "wheel"]) {
        document.addEventListener(event, interact, {passive: true});
    }
    document.addEventListener("visibilitychange", () => {
        if (!document.hidden) interact();
    });
    setInterval(heartbeat, 30000);
    frappe.ready ? frappe.ready(heartbeat) : heartbeat();
})();
