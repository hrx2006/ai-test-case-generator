/* AI Test Case Generator UI. The API handles auth, parsing, generation, validation, persistence, and exports. */
(() => {
  "use strict";

  const $ = (selector) => document.querySelector(selector);
  const browserFetch = window.fetch.bind(window);
  function csrfCookie() {
    const match = document.cookie.match(/(?:^|; )tcgen_csrf=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  }
  window.fetch = (input, init = {}) => {
    const method = String(init.method || (input instanceof Request ? input.method : "GET")).toUpperCase();
    const headers = new Headers(init.headers || {});
    const token = csrfCookie();
    if (!["GET", "HEAD", "OPTIONS"].includes(method) && token) headers.set("X-CSRF-Token", token);
    return browserFetch(input, { ...init, headers });
  };
  const state = {
    file: null, fileName: "", result: null, requirements: [], flagged: [], extraction: null,
    cases: [], baseline: [], errors: [], aiStats: {}, activeTab: "cases", generating: false,
    authMode: "login", currentUser: null,
    activeView: "workspace",
    currentProjectId: null, projectTitle: "", saving: false, saveMode: "create",
    projects: [], projectsTotal: 0, projectsLimit: 12, projectsOffset: 0,
    projectsSort: "updated_at:desc", projectsSearch: "", projectsSearchTimer: null, loadingProjects: false,
    dashboardStats: { projects: 0, requirements: 0, test_cases: 0 },
    pendingDeleteProject: null, deletingProject: false,
    evaluationDatasets: [], evaluationResults: [], evaluationLoading: false,
  };

  function escapeHTML(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
  }
  function clone(value) { return JSON.parse(JSON.stringify(value)); }
  function showMessage(text, kind = "error") {
    const host = $("#message-area");
    host.innerHTML = text ? `<div class="alert ${kind}">${escapeHTML(text)}</div>` : "";
  }
  function showProjectsMessage(text, kind = "error") {
    const host = $("#projects-message");
    if (host) host.innerHTML = text ? `<div class="alert ${kind}">${escapeHTML(text)}</div>` : "";
  }
  function setLoading(loading, title = "Working through your requirements…", detail = "Extracting sections and constraints") {
    state.generating = loading;
    $("#progress-panel").classList.toggle("hidden", !loading);
    $("#empty-state").classList.toggle("hidden", loading || !!state.result);
    $("#generate-button").disabled = loading || !state.file;
    $("#generate-button").innerHTML = loading ? '<span class="spinner button-spinner"></span> Generating…' : '<span class="button-icon">✳</span> Generate test cases <span class="button-arrow">↗</span>';
    $("#progress-title").textContent = title;
    $("#progress-detail").textContent = detail;
  }
  function clearResults() {
    state.result = null; state.requirements = []; state.flagged = []; state.cases = []; state.baseline = [];
    state.errors = []; state.aiStats = {}; state.extraction = null;
    state.currentProjectId = null; state.projectTitle = "";
    hideSavePanel();
    updateProjectHeaderControls();
    $("#results-area").classList.add("hidden");
    $("#extraction-summary").classList.add("hidden");
    $("#requirements-preview").classList.add("hidden");
    $("#empty-state").classList.remove("hidden");
    $("#message-area").innerHTML = "";
    $("#selected-file").classList.add("hidden");
    $("#selected-file").textContent = "";
  }
  function setFile(file) {
    clearResults();
    state.file = file || null;
    state.fileName = file?.name || "";
    const selected = $("#selected-file");
    if (file) {
      selected.textContent = `↳  ${file.name}  ·  ${formatBytes(file.size)}`;
      selected.classList.remove("hidden");
    }
    $("#generate-button").disabled = !file;
    $("#review-requirements-button").disabled = !file;
    $("#sample-select").value = "";
  }
  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  }
  function formatDateTime(isoString) {
    if (!isoString) return "—";
    const parsed = new Date(isoString);
    if (Number.isNaN(parsed.getTime())) return String(isoString);
    return parsed.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  }
  function extractErrorMessage(payload, fallback) {
    const detail = payload?.detail;
    if (Array.isArray(detail)) return detail.map((item) => item.msg || String(item)).join(" ");
    if (detail && typeof detail === "object") return detail.message || fallback;
    return detail || fallback;
  }

  function setAuthError(message = "") {
    const host = $("#auth-error");
    host.textContent = message;
    host.classList.toggle("hidden", !message);
  }

  function showAuth(mode = "login") {
    state.authMode = mode;
    state.currentUser = null;
    state.file = null;
    state.fileName = "";
    state.projects = [];
    state.projectsTotal = 0;
    state.projectsOffset = 0;
    state.pendingDeleteProject = null;
    closeDeleteModal();
    clearResults();
    switchView("workspace", { skipFetch: true });
    updateProjectsCountBadges();
    $("#sample-select").value = "";
    $("#file-input").value = "";
    $("#app-shell").classList.add("hidden");
    $("#auth-screen").classList.remove("hidden");
    const registering = mode === "register";
    const recovery = mode === "forgot";
    const resetting = mode === "reset";
    const verifying = mode === "verify";
    $("#auth-title").textContent = registering ? "Create your account" : recovery ? "Reset your password" : resetting ? "Choose a new password" : verifying ? "Verify your email" : "Welcome back";
    $("#auth-description").textContent = registering
      ? "Create an account to build and review your test plans."
      : recovery ? "If the address exists, we will send safe reset instructions." : resetting ? "Enter the one-time token and a new password." : verifying ? "Enter the verification token sent to your email address." : "Turn product requirements into clear, reviewable test plans.";
    $("#auth-name-wrap").classList.toggle("hidden", !registering);
    $("#auth-email").closest(".auth-field").classList.toggle("hidden", verifying);
    $("#auth-email").required = !verifying;
    $("#auth-name").required = registering;
    $("#auth-password").closest(".auth-field").classList.toggle("hidden", recovery || verifying);
    $("#auth-password").required = !recovery && !verifying;
    $("#auth-password").autocomplete = registering || resetting ? "new-password" : "current-password";
    $("#auth-token-wrap").classList.toggle("hidden", !resetting && !verifying);
    $("#auth-token").required = resetting || verifying;
    $("#auth-submit").textContent = registering ? "Create account" : recovery ? "Send reset instructions" : resetting ? "Reset password" : verifying ? "Verify email" : "Sign in";
    $("#auth-switch").innerHTML = registering
      ? 'Already have an account? <button id="auth-switch-button" type="button">Sign in</button>'
      : recovery || resetting || verifying
        ? '<button id="auth-switch-button" type="button">Back to sign in</button>'
        : 'New to TestCase Studio? <button id="auth-switch-button" type="button">Create an account</button>';
    $("#auth-recovery").classList.toggle("hidden", registering || recovery || resetting || verifying);
    setAuthError();
    $("#auth-switch-button").addEventListener("click", () => showAuth(registering ? "login" : recovery || resetting || verifying ? "login" : "register"), { once: true });
    $("#forgot-password-button").onclick = () => showAuth("forgot");
  }

  async function submitAuth(event) {
    event.preventDefault();
    setAuthError();
    const registering = state.authMode === "register";
    const recovery = state.authMode === "forgot";
    const resetting = state.authMode === "reset";
    const verifying = state.authMode === "verify";
    const payload = {
      email: $("#auth-email").value.trim(),
      password: $("#auth-password").value,
    };
    if (registering) payload.display_name = $("#auth-name").value.trim();
    if (resetting) payload.token = $("#auth-token").value.trim();
    if (verifying) { delete payload.email; delete payload.password; payload.token = $("#auth-token").value.trim(); }
    const button = $("#auth-submit");
    button.disabled = true;
    button.textContent = registering ? "Creating account…" : recovery ? "Sending…" : resetting ? "Resetting…" : verifying ? "Verifying…" : "Signing in…";
    try {
      const endpoint = registering ? "/auth/register" : recovery ? "/auth/forgot-password" : resetting ? "/auth/reset-password" : verifying ? "/auth/verify-email" : "/auth/login";
      const response = await fetch(endpoint, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(extractErrorMessage(result, "Could not sign in. Check your details and try again."));
      }
      if (recovery) {
        setAuthError(result.development_token ? `Development token: ${result.development_token}` : result.message);
      } else if (resetting) {
        showAuth("login");
        setAuthError("Password reset successfully. Sign in with your new password.");
      } else if (verifying) {
        showAuth("login");
        setAuthError("Email verified. Sign in to continue.");
      } else if (registering && result.email_verified === false) {
        showAuth("verify");
        setAuthError("Account created. Enter the verification token sent to your email.");
      } else await enterWorkspace(result);
    } catch (error) {
      setAuthError(error.message || "Could not connect to the local application.");
    } finally {
      button.disabled = false;
      button.textContent = registering ? "Create account" : recovery ? "Send reset instructions" : resetting ? "Reset password" : verifying ? "Verify email" : "Sign in";
    }
  }

  async function enterWorkspace(user) {
    state.currentUser = user;
    $("#current-user").textContent = user.display_name || user.email;
    $("#auth-screen").classList.add("hidden");
    $("#app-shell").classList.remove("hidden");
    await Promise.all([loadConfiguration(), loadProjects({ silent: true }), loadDashboardSummary(), loadEvaluation({ silent: true })]);
  }

  async function initializeAuth() {
    $("#auth-form").addEventListener("submit", submitAuth);
    $("#logout-button").addEventListener("click", async () => {
      try { await fetch("/auth/logout", { method: "POST" }); } catch {}
      $("#auth-form").reset();
      showAuth("login");
    });
    try {
      const response = await fetch("/auth/me");
      if (response.ok) await enterWorkspace(await response.json());
      else showAuth("login");
    } catch {
      showAuth("login");
      setAuthError("Could not connect to the local application. Start the API and reload this page.");
    }
  }

  async function loadConfiguration() {
    try {
      const [healthResponse, samplesResponse] = await Promise.all([fetch("/health"), fetch("/samples")]);
      if (!healthResponse.ok || !samplesResponse.ok) throw new Error("The local API is unavailable.");
      const health = await healthResponse.json();
      const samples = await samplesResponse.json();
      const backend = health.ai_backend || "off";
      $("#backend-name").textContent = backend;
      $("#ai-enhancement-section").classList.toggle("hidden", backend === "off");
      const aiSwitch = $("#ai-toggle");
      aiSwitch.checked = backend !== "off";
      aiSwitch.disabled = backend === "off";
      $("#ai-mode-note").textContent = "Adds optional scenario suggestions";
      const select = $("#sample-select");
      select.innerHTML = '<option value="">Choose a sample…</option>';
      const filenames = (samples.files || []).filter((filename) => /\.(txt|pdf)$/i.test(filename));
      const baseCounts = new Map();
      for (const filename of filenames) {
        const base = filename.replace(/\.(txt|pdf)$/i, "").toLowerCase();
        baseCounts.set(base, (baseCounts.get(base) || 0) + 1);
      }
      for (const filename of filenames) {
        const base = filename.replace(/\.(txt|pdf)$/i, "");
        const extension = filename.match(/\.(txt|pdf)$/i)?.[0].toUpperCase();
        const option = document.createElement("option");
        option.value = filename;
        option.textContent = `${base.replace(/[_-]/g, " ")}${baseCounts.get(base.toLowerCase()) > 1 ? ` (${extension})` : ""}`;
        select.append(option);
      }
    } catch (error) {
      $("#backend-name").textContent = "unavailable";
      showMessage("Could not connect to the local API. Start it with: uvicorn tcgen.api.main:app --reload", "error");
    }
  }

  async function chooseSample(filename) {
    if (!filename) { setFile(null); return; }
    try {
      const response = await fetch(`/samples/${encodeURIComponent(filename)}`);
      if (!response.ok) throw new Error((await response.json()).detail || "Could not load that sample.");
      const blob = await response.blob();
      switchView("workspace", { skipFetch: true });
      setFile(new File([blob], filename, { type: blob.type }));
    } catch (error) {
      setFile(null);
      showMessage(error.message || "Could not load that sample.");
    }
  }

  function installUploadControls() {
    const input = $("#file-input");
    input.addEventListener("change", () => {
      switchView("workspace", { skipFetch: true });
      setFile(input.files?.[0] || null);
    });
    $("#sample-select").addEventListener("change", (event) => chooseSample(event.target.value));
    const zone = $("#dropzone");
    ["dragenter", "dragover"].forEach((name) => zone.addEventListener(name, (event) => { event.preventDefault(); zone.classList.add("dragover"); }));
    ["dragleave", "drop"].forEach((name) => zone.addEventListener(name, (event) => { event.preventDefault(); zone.classList.remove("dragover"); }));
    zone.addEventListener("drop", (event) => {
      switchView("workspace", { skipFetch: true });
      setFile(event.dataTransfer?.files?.[0] || null);
    });
    $("#new-generation-button").addEventListener("click", () => switchView("workspace"));
    $("#dashboard-projects-button").addEventListener("click", () => switchView("projects"));
    $("#projects-empty-cta").addEventListener("click", () => switchView("workspace"));
    document.querySelectorAll("[data-view]").forEach((button) => {
      button.addEventListener("click", () => switchView(button.dataset.view));
    });

    $("#generate-button").addEventListener("click", generate);
    $("#review-requirements-button").addEventListener("click", reviewRequirements);
    $("#close-requirements-preview").addEventListener("click", () => $("#requirements-preview").classList.add("hidden"));
    $("#reset-button").addEventListener("click", resetEdits);
    $("#add-case").addEventListener("click", addCase);
    $("#download-main").addEventListener("click", () => exportCurrent("xlsx"));
    document.querySelectorAll("[data-export]").forEach((button) => button.addEventListener("click", () => exportCurrent(button.dataset.export)));
    document.querySelectorAll(".tab").forEach((tab) => tab.addEventListener("click", () => activateTab(tab.dataset.tab)));
    ["search-input", "filter-type", "filter-priority", "filter-source", "filter-req"].forEach((id) => {
      $(`#${id}`).addEventListener(id === "search-input" ? "input" : "change", renderCases);
    });
    $("#case-table-body").addEventListener("input", onCellInput);
    $("#case-table-body").addEventListener("focusout", onCellCommit);
    $("#case-table-body").addEventListener("click", onTableClick);

    $("#save-project-button").addEventListener("click", onSaveProjectClick);
    $("#save-as-new-button").addEventListener("click", () => openSavePanel("save_as_new"));
    $("#rename-project-button").addEventListener("click", () => openSavePanel("rename"));
    $("#cancel-save-project").addEventListener("click", hideSavePanel);
    $("#save-project-panel").addEventListener("submit", submitSavePanel);

    $("#projects-sort").addEventListener("change", (event) => {
      state.projectsSort = event.target.value;
      state.projectsOffset = 0;
      loadProjects();
    });
    $("#projects-search").addEventListener("input", (event) => {
      state.projectsSearch = event.target.value.trim();
      state.projectsOffset = 0;
      window.clearTimeout(state.projectsSearchTimer);
      state.projectsSearchTimer = window.setTimeout(() => loadProjects(), 220);
    });
    $("#refresh-projects-button").addEventListener("click", () => loadProjects());
    $("#projects-prev").addEventListener("click", () => {
      state.projectsOffset = Math.max(0, state.projectsOffset - state.projectsLimit);
      loadProjects();
    });
    $("#projects-next").addEventListener("click", () => {
      if (state.projectsOffset + state.projectsLimit < state.projectsTotal) {
        state.projectsOffset += state.projectsLimit;
        loadProjects();
      }
    });
    $("#projects-list").addEventListener("click", onProjectsListClick);
    $("#evaluation-run-button").addEventListener("click", runEvaluation);
    $("#cancel-delete-project").addEventListener("click", closeDeleteModal);
    $("#confirm-delete-project").addEventListener("click", confirmDeleteProject);
    $("#delete-modal").addEventListener("click", (event) => {
      if (event.target === $("#delete-modal")) closeDeleteModal();
    });
  }

  function switchView(view, { skipFetch = false } = {}) {
    const normalized = ["projects", "evaluation"].includes(view) ? view : "workspace";
    state.activeView = normalized;
    $("#workspace-view").classList.toggle("hidden", normalized !== "workspace");
    $("#projects-view").classList.toggle("hidden", normalized !== "projects");
    $("#evaluation-view").classList.toggle("hidden", normalized !== "evaluation");
    $("#breadcrumb-current").textContent = normalized === "projects" ? "Saved projects" : normalized === "evaluation" ? "Quality review" : "Test generation";
    document.querySelectorAll("[data-view]").forEach((element) => {
      const active = element.dataset.view === normalized;
      element.classList.toggle("active", active);
      if (active) element.setAttribute("aria-current", "page");
      else element.removeAttribute("aria-current");
    });
    if (normalized === "projects" && !skipFetch) loadProjects();
    if (normalized === "evaluation" && !skipFetch) loadEvaluation();
  }

  async function loadEvaluation({ silent = false } = {}) {
    if (!state.currentUser || state.evaluationLoading) return;
    state.evaluationLoading = true;
    if (!silent) $("#evaluation-loading").classList.remove("hidden");
    try {
      const [datasetsResponse, resultsResponse] = await Promise.all([fetch("/evaluation/datasets"), fetch("/evaluation/results")]);
      const datasets = await datasetsResponse.json();
      const results = await resultsResponse.json();
      if (!datasetsResponse.ok || !resultsResponse.ok) throw new Error(extractErrorMessage(datasets, "Could not load evaluation data."));
      state.evaluationDatasets = datasets.datasets || [];
      state.evaluationResults = results.results || [];
      const select = $("#evaluation-dataset");
      const prior = select.value || "phase3_v1";
      select.innerHTML = state.evaluationDatasets.map((item) => `<option value="${escapeHTML(item.key)}">${escapeHTML(item.name)} · ${escapeHTML(item.version)}</option>`).join("");
      if (state.evaluationDatasets.some((item) => item.key === prior)) select.value = prior;
      renderEvaluation(state.evaluationResults[0] || null);
    } catch (error) {
      if (!silent) $("#evaluation-message").innerHTML = `<div class="alert error">${escapeHTML(error.message || "Could not load evaluation data.")}</div>`;
    } finally {
      state.evaluationLoading = false;
      $("#evaluation-loading").classList.add("hidden");
    }
  }

  async function runEvaluation() {
    if (state.evaluationLoading) return;
    state.evaluationLoading = true;
    $("#evaluation-loading").classList.remove("hidden");
    $("#evaluation-run-button").disabled = true;
    try {
      const response = await fetch("/evaluation/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ dataset: $("#evaluation-dataset").value || "phase3_v1" }) });
      const payload = await response.json();
      if (!response.ok) throw new Error(extractErrorMessage(payload, `Evaluation failed (${response.status}).`));
      state.evaluationResults.unshift(payload);
      renderEvaluation(payload);
      $("#evaluation-message").innerHTML = '<div class="alert success">Evaluation completed and saved to your private history.</div>';
    } catch (error) {
      $("#evaluation-message").innerHTML = `<div class="alert error">${escapeHTML(error.message || "Evaluation failed.")}</div>`;
    } finally {
      state.evaluationLoading = false;
      $("#evaluation-loading").classList.add("hidden");
      $("#evaluation-run-button").disabled = false;
    }
  }

  function renderEvaluation(result) {
    const summary = $("#evaluation-summary");
    if (!result) { summary.className = "evaluation-summary empty-list"; summary.textContent = "Run a quality check to view the results."; return; }
    const metricItems = [["Precision", result.precision], ["Recall", result.recall], ["F1-score", result.f1_score], ["Requirement coverage", result.requirement_coverage], ["Duplicate rate", result.duplicate_rate], ...Object.entries(result.category_coverage || {}).map(([key, value]) => [`${key} coverage`, value])];
    summary.className = "evaluation-summary";
    summary.innerHTML = `<div class="evaluation-run-meta"><strong>${escapeHTML(result.dataset_name)}</strong><span>Version ${escapeHTML(result.dataset_version)} · ${result.generated_case_count} generated / ${result.expected_case_count} expected</span></div><div class="evaluation-metric-grid">${metricItems.map(([label, value]) => `<div class="metric-card"><div class="metric-label">${escapeHTML(label)}</div><div class="metric-value">${(Number(value) * 100).toFixed(1)}%</div></div>`).join("")}</div>`;
    $("#evaluation-missing").innerHTML = result.missing_scenarios?.length ? result.missing_scenarios.map((item) => `<div class="audit-row"><code>${escapeHTML(item.expected_case_id)}</code><span>${escapeHTML(item.title)}</span></div>`).join("") : '<div class="empty-list">No missing scenarios.</div>';
    $("#evaluation-false-positives").innerHTML = result.false_positives?.length ? result.false_positives.map((item) => `<div class="audit-row"><code>${escapeHTML(item.tc_id)}</code><span>${escapeHTML(item.title)}</span></div>`).join("") : '<div class="empty-list">No false positives.</div>';
    $("#evaluation-history").innerHTML = state.evaluationResults.length ? state.evaluationResults.slice(0, 10).map((item) => `<div class="audit-row"><code>${escapeHTML(item.dataset_version)}</code><span>${escapeHTML(formatDateTime(item.created_at || ""))} · F1 ${(Number(item.f1_score) * 100).toFixed(1)}%</span></div>`).join("") : '<div class="empty-list">No runs yet.</div>';
  }

  async function generate() {
    if (!state.file || state.generating) return;
    switchView("workspace", { skipFetch: true });
    showMessage("");
    if (!/\.(txt|pdf)$/i.test(state.file.name)) return showMessage("Unsupported file type. Choose a TXT or PDF document.");
    if (state.file.size > 10 * 1024 * 1024) return showMessage("That file is over the 10 MB limit.");
    if (state.file.size === 0) return showMessage("The selected document is empty.");
    const ai = $("#ai-toggle").checked;
    setLoading(true, "Reading your requirements…", /\.pdf$/i.test(state.file.name) ? "Checking PDF pages and OCR requirements" : "Extracting sections and measurable constraints");
    const body = new FormData();
    body.append("file", state.file, state.file.name);
    try {
      const response = await fetch(`/generate?use_ai=${ai ? "true" : "false"}`, { method: "POST", body });
      const payload = await response.json();
      if (response.status === 401) { showAuth("login"); setAuthError("Session expired. Sign in to continue."); return; }
      if (!response.ok) throw new Error(extractErrorMessage(payload, `Generation failed (${response.status}).`));
      loadResult(payload, {
        projectId: null,
        title: state.fileName.replace(/\.[^.]+$/, "") || "Your test suite",
        sourceFilename: state.fileName,
      });
      renderExtraction(payload.extraction);
      showMessage(`Generated ${state.cases.length} test cases from ${state.requirements.length} requirements.`, "success");
    } catch (error) {
      showMessage(error.message || "Generation failed. Check the document and local API, then try again.");
    } finally {
      setLoading(false);
      if (state.result) $("#empty-state").classList.add("hidden");
    }
  }

  async function reviewRequirements() {
    if (!state.file || state.generating) return;
    setLoading(true, "Previewing extracted requirements…", /\.pdf$/i.test(state.file.name) ? "Reading text pages and scanning image pages" : "Reading the text document");
    const body = new FormData();
    body.append("file", state.file, state.file.name);
    try {
      const response = await fetch("/extract", { method: "POST", body });
      const payload = await response.json();
      if (response.status === 401) { showAuth("login"); setAuthError("Session expired. Sign in to continue."); return; }
      if (!response.ok) throw new Error(extractErrorMessage(payload, `Extraction failed (${response.status}).`));
      renderExtraction(payload.extraction);
      const list = $("#requirements-preview-list");
      list.innerHTML = (payload.requirements || []).map((item) => `<article class="requirement-preview-card"><div><code>${escapeHTML(item.requirement_id)}</code><span class="status ${item.needs_review ? "flagged" : "covered"}">${item.needs_review ? "Needs review" : "Identified"}</span></div><p>${escapeHTML(item.raw_text)}</p></article>`).join("") || '<div class="empty-list">No requirements were identified.</div>';
      $("#requirements-preview").classList.remove("hidden");
    } catch (error) {
      showMessage(error.message || "Could not extract requirements.", "error");
    } finally {
      setLoading(false);
      if (state.result) $("#empty-state").classList.add("hidden");
    }
  }

  function renderExtraction(extraction) {
    state.extraction = extraction || null;
    const host = $("#extraction-summary");
    if (!host || !extraction) return;
    const warningItems = extraction.warnings || [];
    const pages = extraction.page_count ? `${extraction.pages_processed}/${extraction.page_count} pages processed` : "Text document processed";
    host.innerHTML = `<div><strong>Extraction complete</strong><span>${pages} · ${extraction.ocr_used ? `OCR used on ${(extraction.ocr_pages || []).length} page(s)` : "No OCR needed"}</span></div>${warningItems.length ? `<ul>${warningItems.map((warning) => `<li>${escapeHTML(warning)}</li>`).join("")}</ul>` : '<small>No extraction warnings.</small>'}`;
    host.classList.remove("hidden");
  }

  function loadResult(payload, options = {}) {
    const projectId = options.projectId ?? null;
    const sourceFilename = options.sourceFilename ?? payload.source_filename ?? state.fileName ?? "";
    const resolvedTitle = options.title || payload.title || sourceFilename.replace(/\.[^.]+$/, "") || "Your test suite";

    const metadata = payload.metadata || {};
    state.result = {
      ...payload,
      removed_duplicates: payload.removed_duplicates ?? metadata.removed_duplicates ?? [],
      rejected_cases: payload.rejected_cases ?? metadata.rejected_cases ?? [],
      warnings: payload.warnings || [],
    };
    state.extraction = clone(payload.extraction || null);
    state.currentProjectId = projectId;
    state.fileName = sourceFilename;
    state.projectTitle = resolvedTitle;
    state.flagged = clone(payload.flagged_requirements || []);

    if (Array.isArray(payload.requirements) && payload.requirements.length) {
      state.requirements = clone(payload.requirements);
    } else {
      const flaggedById = new Map(state.flagged.map((item) => [item.requirement_id, item]));
      state.requirements = (payload.traceability || []).map((row) => {
        const flagged = flaggedById.get(row.Requirement_ID);
        return {
          requirement_id: row.Requirement_ID,
          raw_text: row["Requirement Text"] || "",
          actor: flagged?.actor ?? null,
          action: flagged?.action ?? null,
          object: flagged?.object ?? null,
          conditions: flagged?.conditions ?? [],
          input_fields: flagged?.input_fields ?? [],
          constraints: flagged?.constraints ?? [],
          needs_review: row.Status === "flagged for review",
          review_reason: flagged?.review_reason ?? null,
        };
      });
    }

    state.cases = clone(payload.test_cases || []);
    state.baseline = clone(state.cases);
    state.errors = [];
    state.aiStats = clone(payload.ai_stats || { backend_used: "off", calls_made: 0, cases_added: 0, failures: 0 });
    hideSavePanel();
    $("#results-area").classList.remove("hidden");
    $("#empty-state").classList.add("hidden");
    updateProjectHeaderControls();
    const sourceNote = state.fileName ? ` · source: ${state.fileName}` : "";
    $("#result-subtitle").textContent = `${state.cases.length} cases · ${state.requirements.length} parsed requirements${sourceNote}`;
    populateFilters();
    activateTab("cases");
    refreshPanels();
  }

  function updateProjectHeaderControls() {
    const isSaved = state.currentProjectId !== null;
    $("#project-status-badge").textContent = isSaved ? `SAVED PROJECT · #${state.currentProjectId}` : "GENERATION COMPLETE";
    $("#result-title").textContent = state.projectTitle || "Your test suite";
    $("#save-project-button").textContent = isSaved ? "Save changes" : "Save project";
    $("#save-as-new-button").classList.toggle("hidden", !isSaved);
    $("#rename-project-button").classList.toggle("hidden", !isSaved);
    $("#save-project-button").disabled = state.saving;
    $("#save-as-new-button").disabled = state.saving;
  }

  function openSavePanel(mode = "create") {
    if (!state.result || state.saving) return;
    state.saveMode = mode;
    const panel = $("#save-project-panel");
    const heading = $("#save-panel-heading");
    const input = $("#project-title-input");
    const submitBtn = $("#confirm-save-project");
    if (mode === "rename") {
      heading.textContent = "Rename saved project";
      input.value = state.projectTitle || "";
      submitBtn.textContent = "Update project";
    } else if (mode === "save_as_new") {
      heading.textContent = "Save a new copy of this project";
      input.value = state.projectTitle ? `${state.projectTitle} (copy)` : "";
      submitBtn.textContent = "Save copy";
    } else {
      heading.textContent = "Save project to your workspace";
      input.value = state.projectTitle || state.fileName.replace(/\.[^.]+$/, "") || "";
      submitBtn.textContent = "Save project";
    }
    panel.classList.remove("hidden");
    input.focus();
    input.select();
  }

  function hideSavePanel() {
    const panel = $("#save-project-panel");
    if (panel) panel.classList.add("hidden");
  }

  function onSaveProjectClick() {
    if (!state.result || state.saving) return;
    if (state.currentProjectId !== null) {
      saveProject("update", state.projectTitle);
    } else {
      openSavePanel("create");
    }
  }

  function submitSavePanel(event) {
    event.preventDefault();
    if (state.saving) return;
    const title = $("#project-title-input").value.trim();
    if (!title) {
      showMessage("Enter a project name before saving.", "error");
      $("#project-title-input").focus();
      return;
    }
    const mode = state.saveMode === "rename" ? "update" : "create";
    saveProject(mode, title);
  }

  async function saveProject(mode, title) {
    if (!state.result || state.saving) return;
    const cleanTitle = String(title || "").trim();
    if (!cleanTitle) {
      showMessage("Project name cannot be blank.", "error");
      return;
    }
    if (!state.requirements.length) {
      showMessage("Generate or open requirements before saving a project.", "error");
      return;
    }
    if (!validateCases()) {
      renderValidationErrors();
      showMessage("Fix the highlighted test case validation errors before saving.", "error");
      return;
    }

    let normalizedCases;
    try {
      normalizedCases = state.cases.map((item, index) => normalizedCase(item, index));
    } catch (error) {
      showMessage(error.message || "Fix invalid test data JSON before saving.", "error");
      return;
    }

    const coverage = currentCoverage();
    const traceability = traceRows().map((row) => ({
      Requirement_ID: row.requirement_id,
      "Requirement Text": row.raw_text,
      Status: row.status,
      TC_IDs: row.tc_ids.join(", "),
      Count: row.count,
    }));

    const payload = {
      title: cleanTitle,
      source_filename: state.fileName || "",
      requirements: state.requirements,
      test_cases: normalizedCases,
      flagged_requirements: state.flagged,
      ai_stats: state.aiStats || {},
      coverage_report: {
        ...coverage,
        flagged_requirement_ids: state.flagged.map((item) => item.requirement_id),
      },
      traceability,
      warnings: state.result?.warnings || [],
      metadata: {
        removed_duplicates: state.result?.removed_duplicates || [],
        rejected_cases: state.result?.rejected_cases || [],
      },
    };

    const isUpdate = mode === "update" && state.currentProjectId !== null;
    const url = isUpdate ? `/projects/${encodeURIComponent(state.currentProjectId)}` : "/projects";
    const method = isUpdate ? "PUT" : "POST";

    state.saving = true;
    updateProjectHeaderControls();
    $("#save-project-button").textContent = "Saving…";
    $("#confirm-save-project").disabled = true;

    try {
      const response = await fetch(url, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (response.status === 401) {
        showAuth("login");
        setAuthError("Session expired. Sign in to save your project.");
        return;
      }
      const saved = await response.json();
      if (!response.ok) {
        throw new Error(extractErrorMessage(saved, `Could not save project (${response.status}).`));
      }
      loadResult(saved, {
        projectId: saved.id,
        title: saved.title,
        sourceFilename: saved.source_filename,
      });
      showMessage(isUpdate ? `Updated project "${saved.title}".` : `Saved project "${saved.title}".`, "success");
      await loadProjects({ silent: true });
    } catch (error) {
      showMessage(error.message || "Could not save project.", "error");
    } finally {
      state.saving = false;
      $("#confirm-save-project").disabled = false;
      updateProjectHeaderControls();
    }
  }

  function updateProjectsCountBadges() {
    const countText = String(state.projectsTotal || 0);
    const navCount = $("#projects-nav-count");
    const mobileCount = $("#projects-mobile-count");
    if (navCount) navCount.textContent = countText;
    if (mobileCount) mobileCount.textContent = countText;
  }

  async function loadDashboardSummary() {
    if (!state.currentUser) return;
    try {
      const response = await fetch("/projects/summary");
      const payload = await response.json();
      if (!response.ok) throw new Error("Could not load workspace statistics.");
      state.dashboardStats = payload;
      $("#dashboard-project-count").textContent = Number(payload.projects || 0).toLocaleString();
      $("#dashboard-case-count").textContent = Number(payload.test_cases || 0).toLocaleString();
      $("#dashboard-requirement-count").textContent = Number(payload.requirements || 0).toLocaleString();
    } catch {
      $("#dashboard-project-count").textContent = "—";
      $("#dashboard-case-count").textContent = "—";
      $("#dashboard-requirement-count").textContent = "—";
    }
  }

  async function loadProjects({ silent = false } = {}) {
    if (!state.currentUser) return;
    const [sortBy, order] = String(state.projectsSort || "updated_at:desc").split(":");
    state.loadingProjects = true;
    if (!silent) {
      showProjectsMessage("");
      $("#projects-loading").classList.remove("hidden");
    }
    try {
      const params = new URLSearchParams({
        limit: String(state.projectsLimit),
        offset: String(state.projectsOffset),
        sort_by: sortBy || "updated_at",
        order: order || "desc",
      });
      if (state.projectsSearch) params.set("search", state.projectsSearch);
      const response = await fetch(`/projects?${params.toString()}`);
      if (response.status === 401) {
        if (!silent) { showAuth("login"); setAuthError("Session expired. Sign in to continue."); }
        return;
      }
      const payload = await response.json();
      if (!response.ok) throw new Error(extractErrorMessage(payload, `Could not load saved projects (${response.status}).`));
      state.projects = payload.projects || [];
      state.projectsTotal = Number(payload.total || 0);
      updateProjectsCountBadges();
      renderProjects();
      loadDashboardSummary();
    } catch (error) {
      if (!silent) showProjectsMessage(error.message || "Could not load saved projects.");
    } finally {
      state.loadingProjects = false;
      $("#projects-loading").classList.add("hidden");
    }
  }

  function renderProjects() {
    const list = $("#projects-list");
    const empty = $("#projects-empty");
    const pagination = $("#projects-pagination");
    if (!state.projects.length) {
      list.innerHTML = "";
      empty.classList.remove("hidden");
      pagination.classList.add("hidden");
      return;
    }
    empty.classList.add("hidden");
    list.innerHTML = state.projects.map((project) => {
      const isCurrent = state.currentProjectId === project.id;
      return `<article class="project-card" data-project-id="${project.id}">
        <div class="project-card-head">
          <div>
            <h3 class="project-card-title">${escapeHTML(project.title)}</h3>
            <span class="project-card-file" title="${escapeHTML(project.source_filename || "No source filename")}">${escapeHTML(project.source_filename || "No source file")}</span>
          </div>
          ${isCurrent ? '<span class="status covered">Open</span>' : ""}
        </div>
        <div class="project-card-stats">
          <div class="project-stat"><span>Requirements</span><strong>${escapeHTML(project.requirements_count)}</strong></div>
          <div class="project-stat"><span>Test cases</span><strong>${escapeHTML(project.test_cases_count)}</strong></div>
          <div class="project-stat"><span>Coverage</span><strong>${Number(project.coverage_percent ?? 0).toFixed(0)}%</strong></div>
        </div>
        <div class="project-card-dates">
          <span>Updated: ${escapeHTML(formatDateTime(project.updated_at))}</span>
          <span>Created: ${escapeHTML(formatDateTime(project.created_at))}</span>
        </div>
        <div class="project-card-actions">
          <button type="button" class="download-button project-open-btn" data-open-project="${project.id}">Open project</button>
          <button type="button" class="danger-button" data-delete-project="${project.id}">Delete</button>
        </div>
      </article>`;
    }).join("");

    const showPagination = state.projectsTotal > state.projectsLimit;
    pagination.classList.toggle("hidden", !showPagination);
    if (showPagination) {
      const start = state.projectsOffset + 1;
      const end = Math.min(state.projectsOffset + state.projects.length, state.projectsTotal);
      $("#projects-page-info").textContent = `Showing ${start}–${end} of ${state.projectsTotal} projects`;
      $("#projects-prev").disabled = state.projectsOffset <= 0;
      $("#projects-next").disabled = state.projectsOffset + state.projectsLimit >= state.projectsTotal;
    }
  }

  function onProjectsListClick(event) {
    const openBtn = event.target.closest("[data-open-project]");
    if (openBtn) {
      openProject(Number(openBtn.dataset.openProject), openBtn);
      return;
    }
    const deleteBtn = event.target.closest("[data-delete-project]");
    if (deleteBtn) {
      const id = Number(deleteBtn.dataset.deleteProject);
      const project = state.projects.find((item) => item.id === id);
      if (project) openDeleteModal(project);
    }
  }

  async function openProject(projectId, button = null) {
    showProjectsMessage("");
    if (button) { button.disabled = true; button.textContent = "Opening…"; }
    try {
      const response = await fetch(`/projects/${encodeURIComponent(projectId)}`);
      if (response.status === 401) {
        showAuth("login");
        setAuthError("Session expired. Sign in to reopen your project.");
        return;
      }
      const project = await response.json();
      if (!response.ok) throw new Error(extractErrorMessage(project, `Could not open project (${response.status}).`));
      switchView("workspace", { skipFetch: true });
      loadResult(project, {
        projectId: project.id,
        title: project.title,
        sourceFilename: project.source_filename,
      });
      renderProjects();
      showMessage(`Opened project "${project.title}". You can continue editing or export.`, "success");
    } catch (error) {
      showProjectsMessage(error.message || "Could not open that project.");
    } finally {
      if (button) { button.disabled = false; button.textContent = "Open project"; }
    }
  }

  function openDeleteModal(project) {
    state.pendingDeleteProject = project;
    $("#delete-modal-title").textContent = `Delete "${project.title}"?`;
    $("#delete-modal-text").textContent = "This permanently removes the saved project, its requirements, and all edited test cases. This action cannot be undone.";
    $("#delete-modal").classList.remove("hidden");
    $("#confirm-delete-project").focus();
  }

  function closeDeleteModal() {
    state.pendingDeleteProject = null;
    const modal = $("#delete-modal");
    if (modal) modal.classList.add("hidden");
  }

  async function confirmDeleteProject() {
    const target = state.pendingDeleteProject;
    if (!target || state.deletingProject) return;
    state.deletingProject = true;
    const confirmBtn = $("#confirm-delete-project");
    confirmBtn.disabled = true;
    confirmBtn.textContent = "Deleting…";
    try {
      const response = await fetch(`/projects/${encodeURIComponent(target.id)}`, { method: "DELETE" });
      if (response.status === 401) {
        closeDeleteModal();
        showAuth("login");
        setAuthError("Session expired. Sign in to continue.");
        return;
      }
      const payload = await response.json();
      if (!response.ok) throw new Error(extractErrorMessage(payload, `Could not delete project (${response.status}).`));
      if (state.currentProjectId === target.id) {
        state.currentProjectId = null;
        updateProjectHeaderControls();
      }
      if (state.projects.length === 1 && state.projectsOffset > 0) {
        state.projectsOffset = Math.max(0, state.projectsOffset - state.projectsLimit);
      }
      closeDeleteModal();
      await loadProjects({ silent: true });
      showProjectsMessage(`Deleted project "${target.title}".`, "success");
    } catch (error) {
      closeDeleteModal();
      showProjectsMessage(error.message || "Could not delete project.");
    } finally {
      state.deletingProject = false;
      confirmBtn.disabled = false;
      confirmBtn.textContent = "Delete project";
    }
  }

  function populateFilters() {
    const fields = [["filter-type", new Set(state.cases.map((c) => c.type))], ["filter-priority", new Set(state.cases.map((c) => c.priority))], ["filter-source", new Set(state.cases.map((c) => c.source))], ["filter-req", new Set(state.cases.map((c) => c.requirement_id))]];
    const labels = { "filter-type": "All types", "filter-priority": "All priorities", "filter-source": "All methods", "filter-req": "All requirements" };
    for (const [id, values] of fields) {
      const select = $(`#${id}`);
      const prior = select.value;
      select.innerHTML = `<option value="">${labels[id]}</option>` + [...values].filter(Boolean).sort().map((value) => `<option value="${escapeHTML(value)}">${escapeHTML(value)}</option>`).join("");
      if ([...values].includes(prior)) select.value = prior;
    }
  }

  function activateTab(name) {
    state.activeTab = name;
    document.querySelectorAll(".tab").forEach((tab) => tab.classList.toggle("active", tab.dataset.tab === name));
    document.querySelectorAll(".tab-panel").forEach((panel) => panel.classList.toggle("hidden", panel.id !== `panel-${name}`));
  }

  function renderCases() {
    if (!state.result) return;
    const type = $("#filter-type").value, priority = $("#filter-priority").value, source = $("#filter-source").value, req = $("#filter-req").value;
    const search = $("#search-input").value.trim().toLowerCase();
    const subset = state.cases.map((item, index) => ({ item, index })).filter(({ item }) => {
      if (type && item.type !== type) return false;
      if (priority && item.priority !== priority) return false;
      if (source && item.source !== source) return false;
      if (req && item.requirement_id !== req) return false;
      return !search || [item.tc_id, item.requirement_id, item.title, item.expected_result, ...(item.steps || [])].join(" ").toLowerCase().includes(search);
    });
    $("#case-table-body").innerHTML = subset.map(({ item, index }) => renderCaseRow(item, index)).join("");
    $("#visible-case-count").textContent = `${subset.length} of ${state.cases.length} cases`;
    $("#case-tab-count").textContent = state.cases.length;
    validateCases();
    renderValidationErrors();
  }

  function renderCaseRow(item, index) {
    const dataText = item.__testDataText ?? JSON.stringify(item.test_data || {}, null, 2);
    const edited = JSON.stringify(cleanCase(item)) !== JSON.stringify(cleanCase(state.baseline[index] || {}));
    const errors = state.errors[index] || [];
    const fieldCell = (key, value, extra = "") => `<td contenteditable="true" spellcheck="false" data-index="${index}" data-key="${key}" class="${extra}" title="Click to edit">${escapeHTML(value)}</td>`;
    return `<tr data-index="${index}" class="${errors.length ? "is-invalid" : ""} ${edited ? "is-edited" : ""}">
      ${fieldCell("tc_id", item.tc_id)}${fieldCell("requirement_id", item.requirement_id)}${fieldCell("title", item.title)}
      ${fieldCell("type", item.type, "type-edit")}${fieldCell("preconditions", (item.preconditions || []).join("\n"))}
      ${fieldCell("steps", (item.steps || []).join("\n"))}${fieldCell("test_data", dataText, "data-edit")}
      ${fieldCell("expected_result", item.expected_result)}${fieldCell("priority", item.priority, "priority-edit")}
      <td class="source-cell" data-index="${index}" data-key="source"><span class="source-badge ${item.source === "ai" ? "ai" : "algorithm"}">${item.source === "ai" ? "AI suggestion" : "Rule-based"}</span></td>
      <td><button class="delete-row" data-remove="${index}" aria-label="Remove ${escapeHTML(item.tc_id)}">×</button></td></tr>`;
  }

  function onCellInput(event) {
    const cell = event.target.closest("[contenteditable=true]");
    if (!cell) return;
    const index = Number(cell.dataset.index), key = cell.dataset.key;
    const item = state.cases[index];
    if (!item) return;
    const text = cell.innerText.replace(/\r/g, "").trimEnd();
    if (key === "steps" || key === "preconditions") item[key] = splitLines(text);
    else if (key === "test_data") item.__testDataText = text;
    else item[key] = text;
    validateCases();
    renderValidationErrors();
  }
  function onCellCommit(event) {
    if (event.target.closest("[contenteditable=true]")) {
      validateCases(); renderCases(); renderMetrics(); renderCoverage(); renderTraceability();
    }
  }
  function onTableClick(event) {
    const button = event.target.closest("[data-remove]");
    if (!button) return;
    const index = Number(button.dataset.remove);
    state.cases.splice(index, 1);
    populateFilters(); refreshPanels();
  }
  function splitLines(text) { return String(text || "").split(/\n/).map((part) => part.trim()).filter(Boolean); }

  function cleanCase(item) {
    const cloneItem = { ...item };
    delete cloneItem.__testDataText;
    return cloneItem;
  }
  function normalizedCase(item, index) {
    const candidate = cleanCase(item);
    if (item.__testDataText !== undefined) {
      try {
        const parsed = JSON.parse(item.__testDataText || "{}");
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Test Data must be a JSON object.");
        candidate.test_data = parsed;
      } catch (error) {
        throw new Error(`Row ${index + 1}: ${error.message}`);
      }
    }
    return candidate;
  }

  function validateCases() {
    const errors = {};
    const knownRequirements = new Set(state.requirements.map((item) => item.requirement_id));
    const idCounts = new Map();
    state.cases.forEach((item) => idCounts.set(item.tc_id, (idCounts.get(item.tc_id) || 0) + 1));
    state.cases.forEach((item, index) => {
      const list = [];
      let candidate;
      try { candidate = normalizedCase(item, index); } catch (error) { (errors[index] ||= []).push(error.message); return; }
      if (!candidate.tc_id?.trim()) list.push("TC_ID is required.");
      if (idCounts.get(candidate.tc_id) > 1) list.push("TC_ID must be unique.");
      if (!knownRequirements.has(candidate.requirement_id)) list.push(`Unknown Requirement_ID: ${candidate.requirement_id || "blank"}.`);
      if (!candidate.title?.trim()) list.push("Title cannot be blank.");
      if (!["functional", "negative", "boundary", "edge"].includes(candidate.type)) list.push("Type must be functional, negative, boundary, or edge.");
      if (!Array.isArray(candidate.steps) || !candidate.steps.length || candidate.steps.some((step) => !String(step).trim())) list.push("Add at least one non-empty step.");
      if (!candidate.test_data || typeof candidate.test_data !== "object" || Array.isArray(candidate.test_data)) list.push("Test Data must be a JSON object.");
      if (!candidate.expected_result?.trim()) list.push("Expected Result cannot be blank.");
      if (/\b(xxx+|tbd|todo|n\/?a|not applicable|to be determined|placeholder|lorem ipsum|same as above)\b/i.test(candidate.expected_result || "")) list.push("Expected Result contains placeholder text.");
      if (!["High", "Medium", "Low"].includes(candidate.priority)) list.push("Priority must be High, Medium, or Low.");
      if (!["algorithm", "ai"].includes(candidate.source)) list.push("Source must be algorithm or ai.");
      if (list.length) errors[index] = list;
    });
    state.errors = errors;
    return Object.keys(errors).length === 0;
  }
  function renderValidationErrors() {
    const host = $("#validation-errors");
    const messages = Object.entries(state.errors).flatMap(([index, errors]) => errors.map((error) => `Row ${Number(index) + 1}: ${error}`));
    host.classList.toggle("hidden", messages.length === 0);
    host.innerHTML = messages.length ? `<strong>${messages.length} validation issue${messages.length === 1 ? "" : "s"}</strong><ul>${messages.map((message) => `<li>${escapeHTML(message)}</li>`).join("")}</ul>` : "";
  }

  function addCase() {
    const firstRequirement = state.requirements.find((item) => !item.needs_review)?.requirement_id || state.requirements[0]?.requirement_id || "";
    let suffix = state.cases.length + 1;
    while (state.cases.some((item) => item.tc_id === `TC_UI_${String(suffix).padStart(3, "0")}`)) suffix++;
    state.cases.push({
      tc_id: `TC_UI_${String(suffix).padStart(3, "0")}`,
      requirement_id: firstRequirement,
      title: "New test case",
      type: "functional",
      preconditions: [], steps: ["Enter test steps here"], test_data: {},
      expected_result: "Describe the observable expected result.", priority: "Medium", source: "algorithm",
    });
    populateFilters(); refreshPanels();
    $("#case-table-body tr:last-child")?.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  function resetEdits() {
    if (!state.baseline.length && !state.cases.length) return;
    state.cases = clone(state.baseline); state.errors = {}; populateFilters(); refreshPanels(); showMessage("Edits reset to the saved baseline cases.", "success");
  }

  function currentCoverage() {
    const flagged = state.requirements.filter((item) => item.needs_review);
    const eligible = state.requirements.filter((item) => !item.needs_review);
    const covered = eligible.filter((req) => state.cases.some((item) => item.requirement_id === req.requirement_id));
    const uncovered = eligible.filter((req) => !state.cases.some((item) => item.requirement_id === req.requirement_id));
    const weak = covered.filter((req) => state.cases.filter((item) => item.requirement_id === req.requirement_id).length === 1);
    return {
      total_requirements: state.requirements.length,
      covered_requirements: covered.length,
      flagged_for_review: flagged.length,
      total_test_cases: state.cases.length,
      coverage_percent: eligible.length ? Math.round(covered.length / eligible.length * 10000) / 100 : 100,
      weak_coverage_requirement_ids: weak.map((item) => item.requirement_id),
      uncovered_requirement_ids: uncovered.map((item) => item.requirement_id),
      test_cases_by_type: countBy(state.cases, "type"),
      test_cases_by_priority: countBy(state.cases, "priority"),
    };
  }
  function countBy(items, key) { return items.reduce((counts, item) => { counts[item[key]] = (counts[item[key]] || 0) + 1; return counts; }, {}); }
  function traceRows() {
    return state.requirements.map((req) => {
      const matches = state.cases.filter((item) => item.requirement_id === req.requirement_id);
      return { ...req, tc_ids: matches.map((item) => item.tc_id), count: matches.length, status: req.needs_review ? "flagged for review" : (matches.length ? "covered" : "uncovered") };
    });
  }

  function refreshPanels() {
    renderCases(); renderMetrics(); renderCoverage(); renderTraceability(); renderReview(); renderAudit(); renderAiStats();
  }
  function renderMetrics() {
    const report = currentCoverage();
    $("#metric-grid").innerHTML = [
      metric("Requirements", report.total_requirements, `${report.total_requirements - report.flagged_for_review} eligible`),
      metric("Covered", report.covered_requirements, `${report.uncovered_requirement_ids.length} uncovered`),
      metric("Needs review", report.flagged_for_review, "clarify before testing", "amber"),
      metric("Test cases", report.total_test_cases, `${countBy(state.cases, "source").ai || 0} AI suggestions`),
      metric("Coverage", `${report.coverage_percent.toFixed(1)}%`, "eligible requirements", "accent"),
    ].join("");
    $("#review-tab-count").textContent = report.flagged_for_review;
    $("#case-tab-count").textContent = report.total_test_cases;
  }
  function metric(label, value, foot, tone = "") { return `<div class="metric-card ${tone}"><div class="metric-label">${escapeHTML(label)}</div><div class="metric-value">${escapeHTML(value)}</div><div class="metric-foot">${escapeHTML(foot)}</div></div>`; }

  function renderCoverage() {
    const report = currentCoverage();
    renderBars("#type-chart", report.test_cases_by_type, ["functional", "negative", "boundary", "edge"], false);
    renderBars("#priority-chart", report.test_cases_by_priority, ["High", "Medium", "Low"], true);
    $("#weak-list").innerHTML = listRows(report.weak_coverage_requirement_ids, "Only one test case is linked.");
    $("#uncovered-list").innerHTML = listRows(report.uncovered_requirement_ids, "No test case is linked yet.");
  }
  function renderBars(target, counts, order, violet) {
    const max = Math.max(1, ...Object.values(counts));
    $(target).innerHTML = order.map((name) => `<div class="bar-row"><span>${escapeHTML(name)}</span><div class="bar-track"><div class="bar-fill ${violet ? "violet" : ""}" style="width:${((counts[name] || 0) / max) * 100}%"></div></div><span class="bar-count">${counts[name] || 0}</span></div>`).join("");
  }
  function listRows(ids, description) {
    if (!ids.length) return '<div class="empty-list">All clear — nothing to show.</div>';
    return `<div class="list-items">${ids.map((id) => `<div class="list-item"><code>${escapeHTML(id)}</code><span>${escapeHTML(description)}</span></div>`).join("")}</div>`;
  }
  function renderTraceability() {
    const rows = traceRows();
    $("#trace-count").textContent = `${rows.length} requirements`;
    $("#trace-table").innerHTML = `<table><thead><tr><th>REQUIREMENT</th><th>REQUIREMENT TEXT</th><th>STATUS</th><th>TC IDs</th><th>COUNT</th></tr></thead><tbody>${rows.map((row) => `<tr><td><code>${escapeHTML(row.requirement_id)}</code></td><td>${escapeHTML(row.raw_text)}</td><td><span class="status ${row.status === "covered" ? "covered" : row.status === "uncovered" ? "uncovered" : "flagged"}">${escapeHTML(row.status)}</span></td><td>${row.tc_ids.map(escapeHTML).join(", ") || "—"}</td><td>${row.count}</td></tr>`).join("")}</tbody></table>`;
  }
  function renderReview() {
    const items = state.flagged;
    $("#review-list").innerHTML = items.length ? items.map((item) => `<article class="review-card"><code>${escapeHTML(item.requirement_id)}</code><h4>${escapeHTML(item.raw_text)}</h4><p>${escapeHTML(item.review_reason || "Acceptance criteria need clarification.")}</p></article>`).join("") : '<div class="empty-list">No requirements were flagged for review.</div>';
  }
  function renderAudit() {
    const duplicateRows = state.result?.removed_duplicates || [];
    const rejectedRows = state.result?.rejected_cases || [];
    const rows = [
      ...duplicateRows.map((item) => ({ kind: "duplicate", id: item.removed_tc_id, related: item.duplicate_of_tc_id, reason: item.reason })),
      ...rejectedRows.map((item) => ({ kind: "rejected", id: item.tc_id || "—", related: item.requirement_id || "", reason: item.rejection_reason || "Validation rejected the item." })),
    ];
    $("#audit-list").innerHTML = rows.length ? rows.map((row) => `<div class="audit-row"><span class="audit-kind ${row.kind}">${row.kind === "duplicate" ? "Duplicate removed" : "Rejected"}</span><code>${escapeHTML(row.id)}${row.related ? ` → ${escapeHTML(row.related)}` : ""}</code><span class="audit-reason">${escapeHTML(row.reason)}</span></div>`).join("") : '<div class="empty-list">No duplicates removed and no cases rejected.</div>';
  }
  function renderAiStats() {
    const used = Number(state.aiStats.calls_made || 0) > 0 || Number(state.aiStats.failures || 0) > 0;
    $(".ai-tab").classList.toggle("hidden", !used);
    $("#ai-stats").innerHTML = [
      ["AI provider", state.aiStats.backend_used || "off"], ["Suggestions requested", state.aiStats.calls_made || 0],
      ["Cases added", state.aiStats.cases_added || 0], ["Failures", state.aiStats.failures || 0],
    ].map(([label, value]) => `<div class="ai-stat-card"><span>${escapeHTML(label)}</span><strong>${escapeHTML(value)}</strong></div>`).join("");
    const warnings = state.result?.warnings || [];
    $("#ai-warnings").innerHTML = warnings.map((warning) => `<div class="warning-item">${escapeHTML(warning)}</div>`).join("") || '<div class="empty-list">No AI warnings.</div>';
  }

  async function exportCurrent(format) {
    if (!validateCases() || !state.cases.length) {
      renderValidationErrors();
      showMessage(state.cases.length ? "Fix the highlighted test case errors before exporting." : "There are no test cases to export.", "error");
      return;
    }
    renderCases();
    const payload = {
      test_cases: state.cases.map((item, index) => normalizedCase(item, index)),
      requirements: state.requirements,
      ai_stats: state.aiStats,
    };
    try {
      const response = await fetch(`/export-reviewed/${format}`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
      });
      if (!response.ok) {
        let message = `Export failed (${response.status}).`;
        try { const body = await response.json(); message = typeof body.detail === "string" ? body.detail : body.detail?.message || message; } catch {}
        throw new Error(message);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `casecraft-${format === "xlsx" ? "test-cases.xlsx" : `test-cases.${format}`}`;
      document.body.append(anchor); anchor.click(); anchor.remove(); URL.revokeObjectURL(url);
      showMessage(`${format.toUpperCase()} export downloaded.`, "success");
    } catch (error) {
      showMessage(error.message || "Export failed.", "error");
    }
  }

  installUploadControls();
  initializeAuth();
})();
