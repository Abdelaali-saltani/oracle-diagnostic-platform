/*
 * Oracle Diagnostic Platform
 * Complete dashboard interactions.
 *
 * Database-derived values are inserted using textContent,
 * never innerHTML.
 */

(function () {
    "use strict";

    /*
     * ------------------------------------------------------
     * Notifications
     * ------------------------------------------------------
     */

    function showNotification(message, kind) {
        const host = document.getElementById("notifications");

        if (!host) {
            return;
        }

        const alert = document.createElement("div");

        alert.className =
            "alert alert-" +
            (kind || "info") +
            " alert-dismissible fade show";

        alert.setAttribute("role", "alert");

        const text = document.createElement("span");

        text.textContent = String(message);

        alert.appendChild(text);

        const close = document.createElement("button");

        close.type = "button";
        close.className = "btn-close";
        close.setAttribute("data-bs-dismiss", "alert");
        close.setAttribute("aria-label", "Close");

        alert.appendChild(close);
        host.appendChild(alert);

        if (kind !== "danger") {
            window.setTimeout(function () {
                alert.classList.remove("show");

                window.setTimeout(function () {
                    alert.remove();
                }, 200);
            }, 5000);
        }
    }


    /*
     * ------------------------------------------------------
     * Friendly API errors
     * ------------------------------------------------------
     */

    function friendlyError(error) {
        if (error && error.status === 401) {
            return "Authentication required. Reload the page and sign in.";
        }

        if (error && error.status === 403) {
            return "Your role does not allow this action.";
        }

        if (error && error.status === 409) {
            return (
                error.message ||
                "The request conflicts with the current state."
            );
        }

        return (
            (error && error.message) ||
            "The request could not be completed."
        );
    }


    /*
     * ------------------------------------------------------
     * Central API client
     * ------------------------------------------------------
     */

    async function apiFetch(path, options) {
        const opts = Object.assign(
            {
                credentials: "same-origin"
            },
            options || {}
        );

        opts.headers = Object.assign(
            {
                Accept: "application/json"
            },
            opts.headers || {}
        );

        if (opts.body && typeof opts.body !== "string") {
            opts.headers["Content-Type"] = "application/json";
            opts.body = JSON.stringify(opts.body);
        }

        const response = await fetch(path, opts);

        let payload = null;

        const contentType =
            response.headers.get("content-type") || "";

        if (contentType.indexOf("application/json") !== -1) {
            payload = await response
                .json()
                .catch(function () {
                    return null;
                });
        }

        if (!response.ok) {
            let detail =
                payload && payload.detail
                    ? payload.detail
                    : "Request failed (" + response.status + ")";

            if (typeof detail !== "string") {
                detail = "The request was rejected.";
            }

            const error = new Error(detail);

            error.status = response.status;

            throw error;
        }

        return payload;
    }


    /*
     * ------------------------------------------------------
     * Responsive sidebar
     * ------------------------------------------------------
     */

    function setupResponsiveSidebar() {
        const sidebar =
            document.getElementById("app-sidebar");

        const openButton =
            document.getElementById("mobile-menu-button");

        const closeButton =
            document.getElementById("sidebar-close");

        const overlay =
            document.getElementById("sidebar-overlay");

        if (!sidebar || !openButton || !overlay) {
            return;
        }

        function openSidebar() {
            sidebar.classList.add("open");
            overlay.classList.add("visible");

            openButton.setAttribute(
                "aria-expanded",
                "true"
            );

            document.body.classList.add(
                "sidebar-is-open"
            );
        }

        function closeSidebar() {
            sidebar.classList.remove("open");
            overlay.classList.remove("visible");

            openButton.setAttribute(
                "aria-expanded",
                "false"
            );

            document.body.classList.remove(
                "sidebar-is-open"
            );
        }

        openButton.addEventListener(
            "click",
            openSidebar
        );

        overlay.addEventListener(
            "click",
            closeSidebar
        );

        if (closeButton) {
            closeButton.addEventListener(
                "click",
                closeSidebar
            );
        }

        sidebar
            .querySelectorAll(".sidebar-link")
            .forEach(function (link) {
                link.addEventListener(
                    "click",
                    function () {
                        if (
                            window.matchMedia(
                                "(max-width: 1199.98px)"
                            ).matches
                        ) {
                            closeSidebar();
                        }
                    }
                );
            });

        document.addEventListener(
            "keydown",
            function (event) {
                if (
                    event.key === "Escape" &&
                    sidebar.classList.contains("open")
                ) {
                    closeSidebar();
                    openButton.focus();
                }
            }
        );

        window.addEventListener(
            "resize",
            function () {
                if (
                    window.innerWidth >= 1200 &&
                    sidebar.classList.contains("open")
                ) {
                    closeSidebar();
                }
            }
        );
    }


    /*
     * ------------------------------------------------------
     * Incident administrative actions
     * ------------------------------------------------------
     */

    function setupIncidentActions() {
        const container =
            document.querySelector("[data-incident-id]");

        if (!container) {
            return;
        }

        const incidentId =
            container.getAttribute("data-incident-id");

        const noteField =
            document.getElementById("action-note");

        document
            .querySelectorAll("[data-incident-action]")
            .forEach(function (button) {
                button.addEventListener(
                    "click",
                    async function () {
                        const action =
                            button.getAttribute(
                                "data-incident-action"
                            );

                        const note = noteField
                            ? noteField.value.trim()
                            : "";

                        if (
                            action === "false-positive" &&
                            !note
                        ) {
                            showNotification(
                                "A comment is required to mark an incident as a false positive.",
                                "warning"
                            );

                            if (noteField) {
                                noteField.focus();
                            }

                            return;
                        }

                        if (
                            action === "resolve" &&
                            !window.confirm(
                                "Resolve this incident?"
                            )
                        ) {
                            return;
                        }

                        const originalText =
                            button.textContent;

                        button.disabled = true;
                        button.textContent =
                            "Processing...";

                        try {
                            await apiFetch(
                                "/api/incidents/" +
                                    incidentId +
                                    "/" +
                                    action,
                                {
                                    method: "POST",
                                    body: {
                                        note: note
                                    }
                                }
                            );

                            showNotification(
                                "Incident updated successfully.",
                                "success"
                            );

                            window.setTimeout(
                                function () {
                                    window.location.reload();
                                },
                                500
                            );
                        } catch (error) {
                            showNotification(
                                friendlyError(error),
                                "danger"
                            );
                        } finally {
                            button.disabled = false;
                            button.textContent =
                                originalText;
                        }
                    }
                );
            });
    }


    /*
     * ------------------------------------------------------
     * Approval actions
     * ------------------------------------------------------
     */

    function setupApprovals() {
        const modalElement =
            document.getElementById("decision-modal");

        if (
            !modalElement ||
            typeof window.bootstrap === "undefined"
        ) {
            return;
        }

        const modal =
            window.bootstrap.Modal.getOrCreateInstance(
                modalElement
            );

        const commentField =
            document.getElementById(
                "decision-comment"
            );

        const title =
            document.getElementById(
                "decision-title"
            );

        const submit =
            document.getElementById(
                "decision-submit"
            );

        let recommendationId = null;
        let decision = null;

        document
            .querySelectorAll("[data-decision]")
            .forEach(function (button) {
                button.addEventListener(
                    "click",
                    function () {
                        recommendationId =
                            button.getAttribute(
                                "data-recommendation-id"
                            );

                        decision =
                            button.getAttribute(
                                "data-decision"
                            );

                        if (title) {
                            title.textContent =
                                decision === "approve"
                                    ? "Approve recommendation"
                                    : "Reject recommendation";
                        }

                        if (commentField) {
                            commentField.value = "";
                        }

                        if (submit) {
                            submit.textContent =
                                decision === "approve"
                                    ? "Approve recommendation"
                                    : "Reject recommendation";

                            submit.classList.toggle(
                                "btn-danger",
                                decision === "reject"
                            );

                            submit.classList.toggle(
                                "btn-primary",
                                decision !== "reject"
                            );
                        }

                        modal.show();

                        window.setTimeout(
                            function () {
                                if (commentField) {
                                    commentField.focus();
                                }
                            },
                            300
                        );
                    }
                );
            });

        if (!submit) {
            return;
        }

        submit.addEventListener(
            "click",
            async function () {
                const comment = commentField
                    ? commentField.value.trim()
                    : "";

                if (
                    decision === "reject" &&
                    !comment
                ) {
                    showNotification(
                        "A comment is required to reject a recommendation.",
                        "warning"
                    );

                    if (commentField) {
                        commentField.focus();
                    }

                    return;
                }

                const originalText =
                    submit.textContent;

                submit.disabled = true;
                submit.textContent =
                    "Recording decision...";

                try {
                    await apiFetch(
                        "/api/approvals/" +
                            recommendationId +
                            "/" +
                            decision,
                        {
                            method: "POST",
                            body: {
                                comment: comment
                            }
                        }
                    );

                    modal.hide();

                    showNotification(
                        "Decision recorded successfully.",
                        "success"
                    );

                    window.setTimeout(
                        function () {
                            window.location.reload();
                        },
                        500
                    );
                } catch (error) {
                    showNotification(
                        friendlyError(error),
                        "danger"
                    );
                } finally {
                    submit.disabled = false;
                    submit.textContent =
                        originalText;
                }
            }
        );
    }


    /*
     * ------------------------------------------------------
     * Manual monitoring-cycle button
     * ------------------------------------------------------
     */

    function setupCollectButtons() {
        const buttons =
            document.querySelectorAll("[data-collect]");

        if (!buttons.length) {
            return;
        }

        buttons.forEach(function (button) {
            button.addEventListener(
                "click",
                async function () {
                    const originalText =
                        button.textContent;

                    buttons.forEach(
                        function (item) {
                            item.disabled = true;
                        }
                    );

                    button.textContent =
                        "Running monitoring...";

                    try {
                        const result =
                            await apiFetch(
                                "/api/metrics/collect",
                                {
                                    method: "POST"
                                }
                            );

                        const status =
                            result && result.cycle
                                ? result.cycle.status
                                : "UNKNOWN";

                        const notificationKind =
                            status === "SUCCESS"
                                ? "success"
                                : status === "FAILED"
                                    ? "danger"
                                    : "warning";

                        showNotification(
                            "Monitoring cycle finished: " +
                                status +
                                ".",
                            notificationKind
                        );

                        window.setTimeout(
                            function () {
                                window.location.reload();
                            },
                            900
                        );
                    } catch (error) {
                        showNotification(
                            friendlyError(error),
                            "danger"
                        );
                    } finally {
                        buttons.forEach(
                            function (item) {
                                item.disabled = false;
                            }
                        );

                        button.textContent =
                            originalText;
                    }
                }
            );
        });
    }


    /*
     * ------------------------------------------------------
     * Overview JSON data
     * ------------------------------------------------------
     */

    function readOverviewData() {
        const element =
            document.getElementById(
                "overview-data"
            );

        if (!element) {
            return null;
        }

        try {
            return JSON.parse(
                element.textContent
            );
        } catch (error) {
            console.error(
                "Overview data could not be parsed.",
                error
            );

            return null;
        }
    }


    /*
     * ------------------------------------------------------
     * Numeric validation
     * ------------------------------------------------------
     */

    function isUsableNumber(value) {
        return (
            value !== null &&
            value !== undefined &&
            value !== "" &&
            Number.isFinite(Number(value))
        );
    }


    /*
     * ------------------------------------------------------
     * Chart theme
     * ------------------------------------------------------
     */

    function configureChartTheme() {
        if (
            typeof window.Chart === "undefined"
        ) {
            return;
        }

        window.Chart.defaults.color =
            "#667085";

        window.Chart.defaults.font.family =
            'Inter, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';

        window.Chart.defaults.font.size = 11;

        window.Chart.defaults.borderColor =
            "rgba(102, 112, 133, 0.14)";
    }


    /*
     * ------------------------------------------------------
     * CPU history chart
     * ------------------------------------------------------
     */

    let cpuChartInstance = null;

    function createCpuChart(data) {
        const cpuCanvas =
            document.getElementById(
                "cpu-chart"
            );

        if (!cpuCanvas) {
            return;
        }

        if (
            !Array.isArray(data.cpu_history)
        ) {
            return;
        }

        const validHistory =
            data.cpu_history.map(
                function (value) {
                    return isUsableNumber(value)
                        ? Number(value)
                        : null;
                }
            );

        const hasValidHistory =
            validHistory.some(
                function (value) {
                    return value !== null;
                }
            );

        if (!hasValidHistory) {
            return;
        }

        const context =
            cpuCanvas.getContext("2d");

        const gradient =
            context.createLinearGradient(
                0,
                0,
                0,
                310
            );

        gradient.addColorStop(
            0,
            "rgba(198, 40, 40, 0.24)"
        );

        gradient.addColorStop(
            1,
            "rgba(198, 40, 40, 0.01)"
        );

        if (cpuChartInstance) {
            cpuChartInstance.destroy();
        }

        cpuChartInstance = new window.Chart(
            cpuCanvas,
            {
                type: "line",

                data: {
                    labels:
                        validHistory.map(
                            function (_, index) {
                                const timestamp =
                                    Array.isArray(data.cpu_history_labels)
                                        ? data.cpu_history_labels[index]
                                        : null;
                                if (timestamp) {
                                    const date = new Date(timestamp);
                                    if (!Number.isNaN(date.getTime())) {
                                        return date.toLocaleTimeString([], {
                                            hour: "2-digit",
                                            minute: "2-digit"
                                        });
                                    }
                                }
                                return "Sample " + String(index + 1);
                            }
                        ),

                    datasets: [
                        {
                            label: "CPU usage",

                            data: validHistory,

                            borderColor:
                                "#c62828",

                            backgroundColor:
                                gradient,

                            borderWidth: 2.5,

                            fill: true,

                            tension: 0.35,

                            pointRadius: 0,

                            pointHoverRadius: 5,

                            pointHoverBackgroundColor:
                                "#c62828",

                            pointHoverBorderColor:
                                "#ffffff",

                            pointHoverBorderWidth: 2,

                            spanGaps: true
                        },
                        {
                            label: "Warning threshold (80%)",
                            data: validHistory.map(function () { return 80; }),
                            borderColor: "#d97706",
                            backgroundColor: "transparent",
                            borderWidth: 1.5,
                            borderDash: [7, 5],
                            pointRadius: 0,
                            tension: 0
                        },
                        {
                            label: "Critical threshold (90%)",
                            data: validHistory.map(function () { return 90; }),
                            borderColor: "#dc2626",
                            backgroundColor: "transparent",
                            borderWidth: 1.5,
                            borderDash: [3, 5],
                            pointRadius: 0,
                            tension: 0
                        }
                    ]
                },

                options: {
                    responsive: true,

                    maintainAspectRatio: false,

                    interaction: {
                        intersect: false,
                        mode: "index"
                    },

                    scales: {
                        x: {
                            grid: {
                                display: false
                            },

                            ticks: {
                                maxTicksLimit: 8
                            }
                        },

                        y: {
                            beginAtZero: true,

                            suggestedMax: 100,

                            border: {
                                display: false
                            },

                            grid: {
                                color:
                                    "rgba(102, 112, 133, 0.12)"
                            },

                            ticks: {
                                callback:
                                    function (value) {
                                        return (
                                            value + "%"
                                        );
                                    }
                            }
                        }
                    },

                    plugins: {
                        legend: {
                            display: false
                        },

                        tooltip: {
                            displayColors: false,

                            callbacks: {
                                label:
                                    function (context) {
                                        return (
                                            "CPU: " +
                                            context.parsed.y +
                                            "%"
                                        );
                                    }
                            }
                        }
                    }
                }
            }
        );
    }

    function updateCpuChart(entry) {
        if (!cpuChartInstance || !entry) {
            return;
        }

        let values = [];
        let labels = [];
        const metadata = entry.metadata || {};

        if (Array.isArray(metadata.samples)) {
            metadata.samples.forEach(function (sample) {
                const value = typeof sample === "object"
                    ? sample.value
                    : sample;
                if (isUsableNumber(value)) {
                    values.push(Number(value));
                    labels.push(sample.timestamp || sample.collected_at || "");
                }
            });
        } else if (Array.isArray(entry.value)) {
            values = entry.value.filter(isUsableNumber).map(Number);
        }

        if (!values.length) {
            return;
        }

        cpuChartInstance.data.labels = values.map(function (_, index) {
            const timestamp = labels[index];
            if (timestamp) {
                const date = new Date(timestamp);
                if (!Number.isNaN(date.getTime())) {
                    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
                }
            }
            return "Sample " + String(index + 1);
        });
        cpuChartInstance.data.datasets[0].data = values;
        cpuChartInstance.data.datasets[1].data = values.map(function () { return 80; });
        cpuChartInstance.data.datasets[2].data = values.map(function () { return 90; });
        cpuChartInstance.update("none");
    }


    /*
     * ------------------------------------------------------
     * Tablespace chart
     * ------------------------------------------------------
     */

    function createTablespaceChart(data) {
        const tablespaceCanvas =
            document.getElementById(
                "tablespace-chart"
            );

        if (!tablespaceCanvas) {
            return;
        }

        if (
            !Array.isArray(
                data.tablespace_labels
            ) ||
            !Array.isArray(
                data.tablespace_values
            )
        ) {
            hideInvalidChart(
                tablespaceCanvas,
                "No usable tablespace measurements are available."
            );

            return;
        }

        const validRows = [];

        data.tablespace_labels.forEach(
            function (label, index) {
                const value =
                    data.tablespace_values[
                        index
                    ];

                if (isUsableNumber(value)) {
                    validRows.push({
                        label: String(label),
                        value: Number(value)
                    });
                }
            }
        );

        if (!validRows.length) {
            hideInvalidChart(
                tablespaceCanvas,
                "No usable tablespace measurements are available."
            );

            return;
        }

        const colors =
            validRows.map(
                function (row) {
                    if (row.value >= 90) {
                        return "#dc2626";
                    }

                    if (row.value >= 80) {
                        return "#d97706";
                    }

                    return "#2563eb";
                }
            );

        new window.Chart(
            tablespaceCanvas,
            {
                type: "bar",

                data: {
                    labels:
                        validRows.map(
                            function (row) {
                                return row.label;
                            }
                        ),

                    datasets: [
                        {
                            label:
                                "Tablespace usage",

                            data:
                                validRows.map(
                                    function (row) {
                                        return row.value;
                                    }
                                ),

                            backgroundColor:
                                colors,

                            borderRadius: 7,

                            borderSkipped: false,

                            maxBarThickness: 45
                        }
                    ]
                },

                options: {
                    responsive: true,

                    maintainAspectRatio: false,

                    scales: {
                        x: {
                            grid: {
                                display: false
                            }
                        },

                        y: {
                            beginAtZero: true,

                            max: 100,

                            border: {
                                display: false
                            },

                            grid: {
                                color:
                                    "rgba(102, 112, 133, 0.12)"
                            },

                            ticks: {
                                callback:
                                    function (value) {
                                        return (
                                            value + "%"
                                        );
                                    }
                            }
                        }
                    },

                    plugins: {
                        legend: {
                            display: false
                        },

                        tooltip: {
                            displayColors: false,

                            callbacks: {
                                label:
                                    function (context) {
                                        return (
                                            "Usage: " +
                                            context.parsed.y +
                                            "%"
                                        );
                                    }
                            }
                        }
                    }
                }
            }
        );
    }


    /*
     * ------------------------------------------------------
     * Replace an invalid chart with a safe empty state
     * ------------------------------------------------------
     */

    function hideInvalidChart(
        canvas,
        message
    ) {
        const wrapper = canvas.parentElement;

        if (!wrapper) {
            canvas.hidden = true;
            return;
        }

        canvas.hidden = true;

        const emptyState =
            document.createElement("div");

        emptyState.className =
            "empty-state dashboard-empty-state";

        const icon =
            document.createElement("span");

        icon.className =
            "empty-state-icon";

        icon.textContent = "N/A";

        const title =
            document.createElement("strong");

        title.textContent =
            "Chart data unavailable";

        const description =
            document.createElement("p");

        description.textContent =
            message;

        emptyState.appendChild(icon);
        emptyState.appendChild(title);
        emptyState.appendChild(
            description
        );

        wrapper.appendChild(emptyState);
    }


    /*
     * ------------------------------------------------------
     * Initialize overview charts
     * ------------------------------------------------------
     */

    function setupCharts() {
        const data = readOverviewData();

        if (!data) {
            return;
        }

        updateNextCycleCountdown(data);

        if (
            typeof window.Chart === "undefined"
        ) {
            return;
        }

        configureChartTheme();
        createCpuChart(data);
        createTablespaceChart(data);
    }


    /*
     * ------------------------------------------------------
     * Safe CPU metric display
     * ------------------------------------------------------
     */

    function updateCpuDisplay(rawValue) {
        const cpuValue =
            document.getElementById(
                "cpu-value"
            );

        const cpuUnit =
            document.querySelector(
                ".cpu-unit"
            );

        if (!cpuValue) {
            return;
        }

        if (isUsableNumber(rawValue)) {
            const numericValue =
                Number(rawValue);

            cpuValue.textContent =
                Number.isInteger(numericValue)
                    ? String(numericValue)
                    : numericValue.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");

            cpuValue.dataset.hasValue =
                "true";

            if (numericValue >= 90) {
                cpuValue.dataset.level = "critical";
            } else if (numericValue >= 80) {
                cpuValue.dataset.level = "warning";
            } else {
                cpuValue.dataset.level = "normal";
            }
        } else {
            cpuValue.textContent = "N/A";

            cpuValue.dataset.hasValue =
                "false";

            if (cpuUnit) {
                cpuUnit.hidden = true;
            }
        }
    }


    /*
     * ------------------------------------------------------
     * Automatic metric refresh
     * ------------------------------------------------------
     */

    function setupMetricRefresh() {
        const data = readOverviewData();

        const lastUpdated =
            document.getElementById(
                "last-updated"
            );

        if (!data || !lastUpdated) {
            return;
        }

        /*
         * Normalize the initial server-rendered value before
         * automatic refresh begins.
         */

        const initialCpuElement =
            document.getElementById(
                "cpu-value"
            );

        if (initialCpuElement) {
            const initialText =
                initialCpuElement.textContent.trim();

            updateCpuDisplay(initialText);
        }

        const interval =
            Math.max(
                1000,
                Number(data.refresh_ms) ||
                    1000
            );

        window.setInterval(
            async function () {
                try {
                    const payload =
                        await apiFetch(
                            "/api/metrics/latest"
                        );

                    lastUpdated.textContent =
                        new Date()
                            .toLocaleTimeString();

                    const metrics =
                        payload &&
                        payload.metrics
                            ? payload.metrics
                            : {};

                    const cpuKey =
                        Object.prototype.hasOwnProperty.call(metrics, "cpu.oracle_process_usage_pct")
                            ? "cpu.oracle_process_usage_pct"
                            : (
                                Object.prototype.hasOwnProperty.call(metrics, "cpu.instance_usage_pct")
                                    ? "cpu.instance_usage_pct"
                                    : (
                                        Object.prototype.hasOwnProperty.call(metrics, "cpu.host_utilization_pct")
                                            ? "cpu.host_utilization_pct"
                                            : Object.keys(metrics).find(function (key) {
                                                return key.toLowerCase().indexOf("cpu") !== -1;
                                            })
                                    )
                            );

                    const entry =
                        cpuKey
                            ? metrics[cpuKey]
                            : null;

                    let rawValue =
                        entry
                            ? entry.value
                            : null;

                    if (Array.isArray(rawValue)) {
                        rawValue = rawValue.length
                            ? rawValue[rawValue.length - 1]
                            : null;

                        if (
                            rawValue &&
                            typeof rawValue === "object"
                        ) {
                            rawValue =
                                rawValue.value !== undefined
                                    ? rawValue.value
                                    : rawValue.used_pct;
                        }
                    }

                    updateCpuDisplay(rawValue);
                    updateCpuChart(entry);
                } catch (error) {
                    lastUpdated.textContent =
                        "Refresh failed";

                    updateCpuDisplay(null);
                }
            },
            interval
        );
    }


    /*
     * ------------------------------------------------------
     * Filter-form improvement
     * ------------------------------------------------------
     */

    function setupFilterForm() {
        const filterForm =
            document.querySelector(
                'form[action="/incidents"]'
            );

        if (!filterForm) {
            return;
        }

        filterForm
            .querySelectorAll("select")
            .forEach(function (select) {
                select.addEventListener(
                    "change",
                    function () {
                        select.classList.toggle(
                            "filter-active",
                            Boolean(select.value)
                        );
                    }
                );

                select.classList.toggle(
                    "filter-active",
                    Boolean(select.value)
                );
            });
    }


    /*
     * ------------------------------------------------------
     * Icon and punctuation normalization
     * ------------------------------------------------------
     */

    function normalizeRenderedGlyphs() {
        const replacements = {
            "â†”": "↔",
            "â†": "←",
            "â†’": "→",
            "â†—": "↗",
            "â†»": "↻",
            "â’": "→",
            "âœ“": "✓",
            "âŒ•": "⌕",
            "â—‰": "◉",
            "â—·": "◷",
            "â–³": "△",
            "â–¥": "▥",
            "Ã—": "×"
        };

        const walker = document.createTreeWalker(
            document.body,
            NodeFilter.SHOW_TEXT
        );

        let node = walker.nextNode();

        while (node) {
            let text = node.nodeValue;

            Object.keys(replacements).forEach(function (encoded) {
                text = text.split(encoded).join(replacements[encoded]);
            });

            node.nodeValue = text;
            node = walker.nextNode();
        }
    }


    /*
     * ------------------------------------------------------
     * Tablespace progress bars
     * ------------------------------------------------------
     */

    function setupUsageProgress() {
        document.querySelectorAll(".usage-progress-value[data-progress]")
            .forEach(function (bar) {
                const rawValue = Number(bar.dataset.progress);
                const percentage = Number.isFinite(rawValue)
                    ? Math.min(100, Math.max(0, rawValue))
                    : 0;

                bar.style.width = percentage + "%";
            });
    }


    /*
     * ------------------------------------------------------
     * Initialize application
     * ------------------------------------------------------
     */

    document.addEventListener(
        "DOMContentLoaded",
        function () {
            normalizeRenderedGlyphs();
            setupResponsiveSidebar();
            setupIncidentActions();
            setupApprovals();
            setupCollectButtons();
            setupCharts();
            setupMetricRefresh();
            setupUsageProgress();
            setupFilterForm();
        }
    );

    /*
     * ------------------------------------------------------
     * Next monitoring cycle countdown
     * ------------------------------------------------------
     */

    function updateNextCycleCountdown(data) {
        const countdown = document.getElementById("next-cycle-countdown");
        const detail = document.getElementById("next-cycle-detail");
        if (!countdown) {
            return;
        }

        const scheduler = data && data.scheduler;
        if (!scheduler || !scheduler.enabled || !scheduler.thread_alive) {
            countdown.textContent = "Stopped";
            if (detail) {
                detail.textContent = "Scheduler is not running";
            }
            return;
        }

        const interval = Number(scheduler.interval_s) || 0;
        const lastStart = scheduler.last_started_at;
        const base = lastStart ? new Date(lastStart) : new Date();
        const update = function () {
            const elapsed = interval
                ? Math.max(0, Math.floor((Date.now() - base.getTime()) / 1000))
                : 0;
            const remaining = interval ? Math.max(0, interval - elapsed) : 0;
            countdown.textContent = remaining > 0
                ? remaining + " seconds"
                : "Cycle due now";
            if (detail) {
                detail.textContent = "Every " + interval + " seconds";
            }
        };
        update();
        window.setInterval(update, 1000);
    }
})();