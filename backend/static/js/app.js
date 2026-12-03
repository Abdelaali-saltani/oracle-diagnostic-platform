/* Oracle Diagnostic Platform — dashboard interactions.
 * All database-derived values are inserted with textContent, never innerHTML.
 */
(function () {
  "use strict";

  function showNotification(message, kind) {
    const host = document.getElementById("notifications");
    if (!host) {
      return;
    }
    const alert = document.createElement("div");
    alert.className = "alert alert-" + (kind || "info") + " alert-dismissible fade show";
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

  function friendlyError(error) {
    if (error && error.status === 401) {
      return "Authentication required. Reload the page and sign in.";
    }
    if (error && error.status === 403) {
      return "Your role does not allow this action.";
    }
    if (error && error.status === 409) {
      return error.message || "The request conflicts with the current state.";
    }
    return (error && error.message) || "The request failed.";
  }

  async function apiFetch(path, options) {
    const opts = Object.assign({ credentials: "same-origin" }, options || {});
    opts.headers = Object.assign({ Accept: "application/json" }, opts.headers || {});
    if (opts.body && typeof opts.body !== "string") {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }

    const response = await fetch(path, opts);
    let payload = null;
    const contentType = response.headers.get("content-type") || "";
    if (contentType.indexOf("application/json") !== -1) {
      payload = await response.json().catch(function () {
        return null;
      });
    }

    if (!response.ok) {
      let detail = payload && payload.detail ? payload.detail : "Request failed (" + response.status + ")";
      if (typeof detail !== "string") {
        detail = "The request was rejected.";
      }
      const error = new Error(detail);
      error.status = response.status;
      throw error;
    }
    return payload;
  }

  function setupIncidentActions() {
    const container = document.querySelector("[data-incident-id]");
    if (!container) {
      return;
    }
    const incidentId = container.getAttribute("data-incident-id");
    const noteField = document.getElementById("action-note");

    document.querySelectorAll("[data-incident-action]").forEach(function (button) {
      button.addEventListener("click", async function () {
        const action = button.getAttribute("data-incident-action");
        const note = noteField ? noteField.value.trim() : "";

        if (action === "false-positive" && !note) {
          showNotification("A comment is required to mark an incident as a false positive.", "warning");
          return;
        }
        if (action === "resolve" && !window.confirm("Resolve this incident?")) {
          return;
        }

        button.disabled = true;
        try {
          await apiFetch("/api/incidents/" + incidentId + "/" + action, {
            method: "POST",
            body: { note: note }
          });
          showNotification("Incident updated.", "success");
          window.setTimeout(function () {
            window.location.reload();
          }, 400);
        } catch (error) {
          showNotification(friendlyError(error), "danger");
        } finally {
          button.disabled = false;
        }
      });
    });
  }

  function setupApprovals() {
    const modalElement = document.getElementById("decision-modal");
    if (!modalElement || typeof window.bootstrap === "undefined") {
      return;
    }
    const modal = window.bootstrap.Modal.getOrCreateInstance(modalElement);
    const commentField = document.getElementById("decision-comment");
    const title = document.getElementById("decision-title");
    const submit = document.getElementById("decision-submit");
    let recommendationId = null;
    let decision = null;

    document.querySelectorAll("[data-decision]").forEach(function (button) {
      button.addEventListener("click", function () {
        recommendationId = button.getAttribute("data-recommendation-id");
        decision = button.getAttribute("data-decision");
        if (title) {
          title.textContent = decision === "approve" ? "Approve recommendation" : "Reject recommendation";
        }
        if (commentField) {
          commentField.value = "";
        }
        modal.show();
      });
    });

    if (!submit) {
      return;
    }

    submit.addEventListener("click", async function () {
      const comment = commentField ? commentField.value.trim() : "";
      if (decision === "reject" && !comment) {
        showNotification("A comment is required to reject a recommendation.", "warning");
        return;
      }

      submit.disabled = true;
      try {
        await apiFetch("/api/approvals/" + recommendationId + "/" + decision, {
          method: "POST",
          body: { comment: comment }
        });
        modal.hide();
        showNotification("Decision recorded.", "success");
        window.setTimeout(function () {
          window.location.reload();
        }, 400);
      } catch (error) {
        showNotification(friendlyError(error), "danger");
      } finally {
        submit.disabled = false;
      }
    });
  }

  function setupCollectButton() {
    const button = document.querySelector("[data-collect]");
    if (!button) {
      return;
    }
    button.addEventListener("click", async function () {
      button.disabled = true;
      try {
        const result = await apiFetch("/api/metrics/collect", { method: "POST" });
        const status = result && result.cycle ? result.cycle.status : "UNKNOWN";
        showNotification("Monitoring cycle finished: " + status + ".", status === "SUCCESS" ? "success" : "warning");
        window.setTimeout(function () {
          window.location.reload();
        }, 700);
      } catch (error) {
        showNotification(friendlyError(error), "danger");
      } finally {
        button.disabled = false;
      }
    });
  }

  function readOverviewData() {
    const element = document.getElementById("overview-data");
    if (!element) {
      return null;
    }
    try {
      return JSON.parse(element.textContent);
    } catch (error) {
      return null;
    }
  }

  function setupCharts() {
    if (typeof window.Chart === "undefined") {
      return;
    }
    const data = readOverviewData();
    if (!data) {
      return;
    }

    const cpuCanvas = document.getElementById("cpu-chart");
    if (cpuCanvas && Array.isArray(data.cpu_history) && data.cpu_history.length) {
      new window.Chart(cpuCanvas, {
        type: "line",
        data: {
          labels: data.cpu_history.map(function (_, index) {
            return String(index + 1);
          }),
          datasets: [{
            label: "CPU %",
            data: data.cpu_history,
            borderColor: "#0d6efd",
            backgroundColor: "rgba(13, 110, 253, 0.15)",
            fill: true,
            tension: 0.3,
            pointRadius: 2
          }]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            y: {
              beginAtZero: true,
              suggestedMax: 100,
              ticks: { callback: function (value) { return value + "%"; } }
            }
          },
          plugins: { legend: { display: false } }
        }
      });
    }

    const tsCanvas = document.getElementById("tablespace-chart");
    if (tsCanvas && Array.isArray(data.tablespace_labels) && data.tablespace_labels.length) {
      new window.Chart(tsCanvas, {
        type: "bar",
        data: {
          labels: data.tablespace_labels,
          datasets: [{
            label: "Usage %",
            data: data.tablespace_values,
            backgroundColor: "#198754"
          }]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            y: {
              beginAtZero: true,
              suggestedMax: 100,
              ticks: { callback: function (value) { return value + "%"; } }
            }
          },
          plugins: { legend: { display: false } }
        }
      });
    }
  }

  function setupMetricRefresh() {
    const data = readOverviewData();
    const lastUpdated = document.getElementById("last-updated");
    if (!data || !lastUpdated || !data.available) {
      return;
    }
    const interval = Math.max(5000, Number(data.refresh_ms) || 15000);

    window.setInterval(async function () {
      try {
        const payload = await apiFetch("/api/metrics/latest");
        lastUpdated.textContent = new Date().toLocaleTimeString();

        const metrics = payload && payload.metrics ? payload.metrics : {};
        const cpuKey = Object.keys(metrics).find(function (key) {
          return key.toLowerCase().indexOf("cpu") !== -1;
        });
        const cpuValue = document.getElementById("cpu-value");
        if (cpuValue && cpuKey) {
          const entry = metrics[cpuKey];
          const value = entry && entry.value !== undefined ? entry.value : "—";
          cpuValue.textContent = String(value);
        }
      } catch (error) {
        lastUpdated.textContent = "refresh failed";
      }
    }, interval);
  }

  document.addEventListener("DOMContentLoaded", function () {
    setupIncidentActions();
    setupApprovals();
    setupCollectButton();
    setupCharts();
    setupMetricRefresh();
  });
})();
