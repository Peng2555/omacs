(function () {
  "use strict";

  const el = {
    loginPanel: qs("#login-panel"),
    appPanel: qs("#app-panel"),
    loginForm: qs("#login-form"),
    loginUsername: qs("#login-username"),
    loginPassword: qs("#login-password"),
    wechatLoginButton: qs("#wechat-login-button"),
    wechatLoginPanel: qs("#wechat-login-panel"),
    wechatLoginTitle: qs("#wechat-login-title"),
    wechatLoginStatus: qs("#wechat-login-status"),
    wechatLoginLink: qs("#wechat-login-link"),
    wechatLoginCancel: qs("#wechat-login-cancel"),
    logoutButton: qs("#logout-button"),
    currentUser: qs("#current-user"),
    refreshButton: qs("#refresh-button"),
    navItems: qsa(".nav-item"),
    workflowNavItems: qsa("[data-workflow]"),
    views: qsa(".nexus-view"),
    projectForm: qs("#project-form-backend"),
    projectName: qs("#backend-project-name"),
    projectOrganism: qs("#backend-project-organism"),
    projectDescription: qs("#backend-project-description"),
    projectSelect: qs("#project-select"),
    projectSummary: qs("#project-summary"),
    metrics: {
      projects: qs("#metric-projects"),
      datasets: qs("#metric-datasets"),
      jobs: qs("#metric-jobs"),
      finished: qs("#metric-finished"),
    },
    uploadForm: qs("#backend-upload-form"),
    datasetName: qs("#backend-dataset-name"),
    fileInput: qs("#backend-file"),
    omicsType: qs("#backend-omics-type"),
    dataType: qs("#backend-data-type"),
    workflowForm: qs("#workflow-form"),
    workflowSelect: qs("#workflow-select"),
    workflowDataset: qs("#workflow-dataset"),
    metadataDataset: qs("#metadata-dataset"),
    sampleColumn: qs("#sample-column"),
    groupColumn: qs("#group-column"),
    controlGroup: qs("#control-group"),
    caseGroup: qs("#case-group"),
    pseudocount: qs("#pseudocount"),
    fcThreshold: qs("#backend-fc-threshold"),
    pThreshold: qs("#backend-p-threshold"),
    annotationFields: qs("#annotation-fields"),
    annotationDataset: qs("#annotation-dataset"),
    inputIdColumn: qs("#input-id-column"),
    annotationIdColumn: qs("#annotation-id-column"),
    annotationColumns: qs("#annotation-columns"),
    sequenceFields: qs("#sequence-fields"),
    sequenceIdColumn: qs("#sequence-id-column"),
    sequenceColumn: qs("#sequence-column"),
    motifDataset: qs("#motif-dataset"),
    homologyFields: qs("#homology-fields"),
    homologyEngine: qs("#homology-engine"),
    homologyProgram: qs("#homology-program"),
    homologyIdColumn: qs("#homology-id-column"),
    homologySequenceColumn: qs("#homology-sequence-column"),
    homologyDbPath: qs("#homology-db-path"),
    homologyExecutable: qs("#homology-executable"),
    homologyEvalue: qs("#homology-evalue"),
    homologyMaxTargets: qs("#homology-max-targets"),
    homologyThreads: qs("#homology-threads"),
    diamondSensitivityRow: qs("#diamond-sensitivity-row"),
    diamondSensitivity: qs("#diamond-sensitivity"),
    variantFields: qs("#variant-fields"),
    minQuality: qs("#min-quality"),
    impactTerms: qs("#impact-terms"),
    geneQuery: qs("#gene-query"),
    groupDiffFields: qs("#group-diff-fields"),
    thresholdFields: qs("#threshold-fields"),
    jobList: qs("#job-list"),
    jobListDashboard: qs("#job-list-dashboard"),
    previewSelect: qs("#preview-select"),
    tablePreview: qs("#backend-table-preview"),
    adminPanel: qs("#admin-panel"),
    userForm: qs("#user-form"),
    newUsername: qs("#new-username"),
    newPassword: qs("#new-password"),
    newRole: qs("#new-role"),
    userList: qs("#user-list"),
    quickActions: qsa("[data-jump]"),
    toast: qs("#toast"),
  };

  const state = {
    user: null,
    projects: [],
    projectId: "",
    datasets: [],
    workflows: [],
    jobs: [],
    metadata: null,
    pollTimer: null,
    wechatPollTimer: null,
    wechatToken: "",
    pendingWorkflow: "",
  };

  bindEvents();
  boot();

  function qs(selector, root = document) {
    return root.querySelector(selector);
  }

  function qsa(selector, root = document) {
    return Array.from(root.querySelectorAll(selector));
  }

  function bindEvents() {
    el.loginForm.addEventListener("submit", login);
    el.wechatLoginButton.addEventListener("click", startWeChatLogin);
    el.wechatLoginCancel.addEventListener("click", stopWeChatLogin);
    el.logoutButton.addEventListener("click", logout);
    el.refreshButton.addEventListener("click", refreshAll);
    el.navItems.forEach((button) => button.addEventListener("click", () => activateView(button.dataset.view)));
    el.workflowNavItems.forEach((button) =>
      button.addEventListener("click", () => {
        activateView("analysis");
        selectWorkflow(button.dataset.workflow);
      })
    );
    el.quickActions.forEach((button) => button.addEventListener("click", () => activateView(button.dataset.jump)));
    el.projectForm.addEventListener("submit", createProject);
    el.projectSelect.addEventListener("change", () => {
      state.projectId = el.projectSelect.value;
      refreshProjectData();
    });
    el.uploadForm.addEventListener("submit", uploadDataset);
    el.fileInput.addEventListener("change", fillDatasetNameFromFile);
    el.workflowSelect.addEventListener("change", renderWorkflowFields);
    el.workflowDataset.addEventListener("change", renderWorkflowFields);
    el.metadataDataset.addEventListener("change", loadMetadataColumns);
    el.groupColumn.addEventListener("change", renderGroupOptions);
    el.annotationDataset.addEventListener("change", renderAnnotationControls);
    el.annotationIdColumn.addEventListener("change", renderAnnotationControls);
    el.motifDataset.addEventListener("change", renderSequenceControls);
    el.homologyEngine.addEventListener("change", renderHomologyControls);
    el.workflowForm.addEventListener("submit", submitWorkflow);
    el.previewSelect.addEventListener("change", previewDataset);
    el.jobList.addEventListener("click", handleJobClick);
    el.jobListDashboard.addEventListener("click", handleJobClick);
    el.userForm.addEventListener("submit", createUser);
  }

  async function boot() {
    try {
      const me = await api("/api/me");
      state.user = me.user;
      showApp();
      await refreshAll();
    } catch (error) {
      showLogin();
    }
  }

  async function api(path, options = {}) {
    const response = await fetch(path, {
      method: options.method || "GET",
      headers: options.body ? { "Content-Type": "application/json" } : undefined,
      body: options.body ? JSON.stringify(options.body) : undefined,
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(payload.error || `HTTP ${response.status}`);
    }
    return payload;
  }

  async function login(event) {
    event.preventDefault();
    try {
      const payload = await api("/api/auth/login", {
        method: "POST",
        body: {
          username: el.loginUsername.value.trim(),
          password: el.loginPassword.value,
        },
      });
      state.user = payload.user;
      showApp();
      await refreshAll();
      toast("登录成功，欢迎进入平台。");
    } catch (error) {
      toast(error.message);
    }
  }

  async function logout() {
    await api("/api/auth/logout", { method: "POST", body: {} }).catch(() => {});
    state.user = null;
    stopPolling();
    stopWeChatLogin();
    showLogin();
  }

  function showLogin() {
    el.loginPanel.classList.remove("hidden");
    el.appPanel.classList.add("hidden");
  }

  function showApp() {
    el.loginPanel.classList.add("hidden");
    el.appPanel.classList.remove("hidden");
    el.currentUser.textContent = `${state.user.display_name || state.user.username} · ${state.user.role}`;
    el.adminPanel.classList.toggle("hidden", state.user.role !== "admin");
  }

  async function startWeChatLogin() {
    stopWeChatLogin(false);
    el.wechatLoginPanel.classList.remove("hidden");
    el.wechatLoginTitle.textContent = "正在准备微信扫码";
    el.wechatLoginStatus.textContent = "正在生成登录状态...";
    try {
      const payload = await api("/api/auth/wechat/start", { method: "POST", body: {} });
      state.wechatToken = payload.token;
      if (payload.mode === "wechat_open") {
        el.wechatLoginTitle.textContent = "微信开放平台扫码";
        el.wechatLoginStatus.textContent = "请在新窗口中使用微信扫码确认登录。";
        el.wechatLoginLink.href = payload.auth_url;
        el.wechatLoginLink.textContent = "打开微信官方扫码页";
        window.open(payload.auth_url, "_blank", "noopener,noreferrer");
      } else {
        el.wechatLoginTitle.textContent = "本地扫码演示模式";
        el.wechatLoginStatus.textContent = "用手机打开同一局域网地址，或点击下方确认页模拟微信扫码。";
        el.wechatLoginLink.href = payload.scan_url;
        el.wechatLoginLink.textContent = "打开扫码确认页";
      }
      state.wechatPollTimer = window.setInterval(pollWeChatStatus, 1800);
    } catch (error) {
      el.wechatLoginTitle.textContent = "微信登录不可用";
      el.wechatLoginStatus.textContent = error.message;
    }
  }

  function stopWeChatLogin(hide = true) {
    if (state.wechatPollTimer) window.clearInterval(state.wechatPollTimer);
    state.wechatPollTimer = null;
    state.wechatToken = "";
    if (hide) el.wechatLoginPanel.classList.add("hidden");
  }

  async function pollWeChatStatus() {
    if (!state.wechatToken) return;
    try {
      const payload = await api(`/api/auth/wechat/status?token=${encodeURIComponent(state.wechatToken)}`);
      if (payload.status === "confirmed" && payload.user) {
        state.user = payload.user;
        stopWeChatLogin();
        showApp();
        await refreshAll();
        toast("微信登录成功，数据空间已按当前用户隔离。");
      } else if (payload.status === "expired") {
        el.wechatLoginStatus.textContent = "二维码已过期，请重新发起扫码登录。";
        stopWeChatLogin(false);
      } else {
        el.wechatLoginStatus.textContent = "等待扫码确认中...";
      }
    } catch (error) {
      el.wechatLoginStatus.textContent = error.message;
      stopWeChatLogin(false);
    }
  }

  function activateView(viewName) {
    if (!viewName) return;
    el.navItems.forEach((button) => button.classList.toggle("active", button.dataset.view === viewName));
    el.views.forEach((view) => view.classList.toggle("active", view.id === `view-${viewName}`));
    if (viewName !== "analysis") {
      setActiveWorkflowNav("");
    } else {
      setActiveWorkflowNav(el.workflowSelect.value);
    }
  }

  function selectWorkflow(workflowId) {
    if (!workflowId) return;
    state.pendingWorkflow = workflowId;
    const exists = Array.from(el.workflowSelect.options).some((option) => option.value === workflowId);
    if (exists) {
      el.workflowSelect.value = workflowId;
      state.pendingWorkflow = "";
      renderWorkflowFields();
    } else {
      setActiveWorkflowNav(workflowId);
    }
  }

  function setActiveWorkflowNav(workflowId) {
    el.workflowNavItems.forEach((button) => button.classList.toggle("active", button.dataset.workflow === workflowId));
  }

  async function refreshAll() {
    await Promise.all([loadProjects(), loadWorkflows(), state.user.role === "admin" ? loadUsers() : Promise.resolve()]);
    await refreshProjectData();
    startPolling();
  }

  async function loadProjects() {
    const payload = await api("/api/projects");
    state.projects = payload.projects;
    if (!state.projectId && state.projects[0]) {
      state.projectId = state.projects[0].id;
    }
    if (state.projectId && !state.projects.some((project) => project.id === state.projectId)) {
      state.projectId = state.projects[0] ? state.projects[0].id : "";
    }
    renderProjects();
  }

  function renderProjects() {
    el.projectSelect.innerHTML = state.projects.length
      ? state.projects.map((project) => `<option value="${esc(project.id)}">${esc(project.name)}</option>`).join("")
      : `<option value="">暂无项目</option>`;
    el.projectSelect.value = state.projectId;
    const project = activeProject();
    if (!project) {
      el.projectSummary.classList.add("empty-state");
      el.projectSummary.textContent = "暂无项目。请先创建一个项目，然后上传数据集。";
      updateMetrics();
      return;
    }
    el.projectSummary.classList.remove("empty-state");
    el.projectSummary.innerHTML = `
      <div class="project-summary-card">
        <strong>${esc(project.name)}</strong>
        <p>${esc(project.organism || "未填写物种")}</p>
        <p class="muted">${esc(project.description || "暂无说明")}</p>
        <p class="muted">创建：${localTime(project.created_at)}；更新：${localTime(project.updated_at)}</p>
      </div>
    `;
    updateMetrics();
  }

  function activeProject() {
    return state.projects.find((project) => project.id === state.projectId) || null;
  }

  async function createProject(event) {
    event.preventDefault();
    try {
      const payload = await api("/api/projects", {
        method: "POST",
        body: {
          name: el.projectName.value.trim(),
          organism: el.projectOrganism.value.trim(),
          description: el.projectDescription.value.trim(),
        },
      });
      state.projectId = payload.project.id;
      el.projectForm.reset();
      await loadProjects();
      await refreshProjectData();
      toast("项目已创建并写入数据库。");
      activateView("datasets");
    } catch (error) {
      toast(error.message);
    }
  }

  async function refreshProjectData() {
    if (!state.projectId) {
      state.datasets = [];
      state.jobs = [];
      renderDatasets();
      renderJobs();
      updateMetrics();
      return;
    }
    await Promise.all([loadDatasets(), loadJobs()]);
    updateMetrics();
  }

  async function loadDatasets() {
    const payload = await api(`/api/projects/${state.projectId}/datasets`);
    state.datasets = payload.datasets;
    renderDatasets();
  }

  function renderDatasets() {
    const options = state.datasets.length
      ? state.datasets.map((dataset) => `<option value="${esc(dataset.id)}">${esc(dataset.name)} · ${label(dataset.omics_type)}</option>`).join("")
      : `<option value="">暂无数据集</option>`;
    el.workflowDataset.innerHTML = options;
    el.previewSelect.innerHTML = options;
    el.metadataDataset.innerHTML = state.datasets
      .filter((dataset) => dataset.data_type === "metadata")
      .map((dataset) => `<option value="${esc(dataset.id)}">${esc(dataset.name)}</option>`)
      .join("") || `<option value="">暂无样本信息表</option>`;
    el.annotationDataset.innerHTML = state.datasets.length
      ? state.datasets.map((dataset) => `<option value="${esc(dataset.id)}">${esc(dataset.name)} · ${label(dataset.data_type)}</option>`).join("")
      : `<option value="">暂无注释表</option>`;
    el.motifDataset.innerHTML = `<option value="">只使用内置 motif 规则</option>${
      state.datasets
        .filter((dataset) => dataset.data_type === "annotation")
        .map((dataset) => `<option value="${esc(dataset.id)}">${esc(dataset.name)}</option>`)
        .join("")
    }`;
    renderWorkflowFields();
    previewDataset();
    updateMetrics();
  }

  function fillDatasetNameFromFile() {
    const file = el.fileInput.files[0];
    if (file && !el.datasetName.value.trim()) {
      el.datasetName.value = file.name.replace(/\.[^.]+$/, "");
    }
    if (file && /\.(fa|fasta|fna|faa)$/i.test(file.name)) {
      el.dataType.value = "sequence";
    }
  }

  async function uploadDataset(event) {
    event.preventDefault();
    if (!state.projectId) {
      toast("请先创建或选择项目。");
      return;
    }
    const file = el.fileInput.files[0];
    if (!file) {
      toast("请选择文件。");
      return;
    }
    try {
      const text = await file.text();
      await api(`/api/projects/${state.projectId}/datasets`, {
        method: "POST",
        body: {
          name: el.datasetName.value.trim() || file.name,
          source_file: file.name,
          omics_type: el.omicsType.value,
          data_type: el.dataType.value,
          text,
        },
      });
      el.uploadForm.reset();
      await loadDatasets();
      toast("数据集已上传并写入 SQLite。");
    } catch (error) {
      toast(error.message);
    }
  }

  async function loadWorkflows() {
    const payload = await api("/api/workflows");
    state.workflows = payload.workflows;
    el.workflowSelect.innerHTML = state.workflows
      .map((workflow) => `<option value="${esc(workflow.id)}">${esc(workflow.name)}</option>`)
      .join("");
    if (state.pendingWorkflow && state.workflows.some((workflow) => workflow.id === state.pendingWorkflow)) {
      el.workflowSelect.value = state.pendingWorkflow;
      state.pendingWorkflow = "";
    }
    renderWorkflowFields();
  }

  function renderWorkflowFields() {
    const workflow = el.workflowSelect.value;
    const analysisVisible = qs("#view-analysis").classList.contains("active");
    setActiveWorkflowNav(analysisVisible ? workflow : "");
    toggleField(el.groupDiffFields, workflow === "group_differential");
    toggleField(el.thresholdFields, workflow === "significant_filter");
    toggleField(el.annotationFields, workflow === "gene_annotation");
    toggleField(el.sequenceFields, workflow === "sequence_function_annotation");
    toggleField(el.homologyFields, workflow === "homology_search_annotation");
    toggleField(el.variantFields, workflow === "variant_filter");
    if (workflow === "group_differential") loadMetadataColumns();
    if (workflow === "gene_annotation") renderAnnotationControls();
    if (workflow === "sequence_function_annotation") renderSequenceControls();
    if (workflow === "homology_search_annotation") renderHomologyControls();
  }

  function toggleField(node, visible) {
    if (node) node.classList.toggle("hidden", !visible);
  }

  function renderAnnotationControls() {
    const inputDataset = datasetById(el.workflowDataset.value);
    const annotationDataset = datasetById(el.annotationDataset.value);
    renderColumnSelect(el.inputIdColumn, inputDataset, preferredIdColumn(inputDataset));
    renderColumnSelect(el.annotationIdColumn, annotationDataset, preferredIdColumn(annotationDataset));
    const selectedIdColumn = el.annotationIdColumn.value;
    const columns = annotationDataset ? annotationDataset.columns.filter((column) => column !== selectedIdColumn) : [];
    el.annotationColumns.innerHTML = columns.map((column) => `<option value="${esc(column)}" selected>${esc(column)}</option>`).join("");
  }

  function renderSequenceControls() {
    const inputDataset = datasetById(el.workflowDataset.value);
    renderColumnSelect(el.sequenceIdColumn, inputDataset, preferredIdColumn(inputDataset));
    renderColumnSelect(el.sequenceColumn, inputDataset, inputDataset ? inputDataset.profile.sequence_column || "sequence" : "");
  }

  function renderHomologyControls() {
    const inputDataset = datasetById(el.workflowDataset.value);
    renderColumnSelect(el.homologyIdColumn, inputDataset, preferredIdColumn(inputDataset));
    renderColumnSelect(el.homologySequenceColumn, inputDataset, inputDataset ? inputDataset.profile.sequence_column || "sequence" : "");
    const engine = el.homologyEngine.value;
    const programs = engine === "diamond" ? ["blastp", "blastx"] : ["blastn", "blastp", "blastx", "tblastn"];
    const current = el.homologyProgram.value;
    el.homologyProgram.innerHTML = programs.map((program) => `<option value="${program}">${program}</option>`).join("");
    el.homologyProgram.value = programs.includes(current) ? current : programs[0];
    el.diamondSensitivityRow.classList.toggle("hidden", engine !== "diamond");
  }

  function renderColumnSelect(select, dataset, preferred) {
    const current = select.value;
    const columns = dataset ? dataset.columns : [];
    select.innerHTML = columns.map((column) => `<option value="${esc(column)}">${esc(column)}</option>`).join("") || `<option value="">无列</option>`;
    if (current && columns.includes(current)) {
      select.value = current;
    } else if (preferred && columns.includes(preferred)) {
      select.value = preferred;
    }
  }

  function preferredIdColumn(dataset) {
    if (!dataset) return "";
    return dataset.profile.gene_column || dataset.profile.id_column || dataset.columns[0] || "";
  }

  function datasetById(datasetId) {
    return state.datasets.find((dataset) => dataset.id === datasetId) || null;
  }

  async function loadMetadataColumns() {
    const datasetId = el.metadataDataset.value;
    state.metadata = null;
    if (!datasetId) {
      renderMetadataControls();
      return;
    }
    try {
      const payload = await api(`/api/datasets/${datasetId}?limit=5000`);
      state.metadata = payload.dataset;
      renderMetadataControls();
    } catch (error) {
      toast(error.message);
    }
  }

  function renderMetadataControls() {
    const columns = state.metadata ? state.metadata.columns : [];
    const options = columns.map((column) => `<option value="${esc(column)}">${esc(column)}</option>`).join("");
    el.sampleColumn.innerHTML = options || `<option value="">无列</option>`;
    el.groupColumn.innerHTML = options || `<option value="">无列</option>`;
    if (state.metadata) {
      const sample = state.metadata.profile.sample_column;
      const group = state.metadata.profile.group_column;
      if (sample) el.sampleColumn.value = sample;
      if (group) el.groupColumn.value = group;
    }
    renderGroupOptions();
  }

  function renderGroupOptions() {
    const groupColumn = el.groupColumn.value;
    const groups = state.metadata && groupColumn ? Array.from(new Set(state.metadata.rows.map((row) => row[groupColumn]).filter(Boolean))) : [];
    const options = groups.map((group) => `<option value="${esc(group)}">${esc(group)}</option>`).join("");
    el.controlGroup.innerHTML = options || `<option value="">无分组</option>`;
    el.caseGroup.innerHTML = options || `<option value="">无分组</option>`;
    if (groups[1]) el.caseGroup.value = groups[1];
  }

  async function submitWorkflow(event) {
    event.preventDefault();
    if (!state.projectId) {
      toast("请先选择项目。");
      return;
    }
    const workflow = el.workflowSelect.value;
    const params = { dataset_id: el.workflowDataset.value };
    if (workflow === "group_differential") {
      Object.assign(params, {
        metadata_dataset_id: el.metadataDataset.value,
        sample_column: el.sampleColumn.value,
        group_column: el.groupColumn.value,
        control_group: el.controlGroup.value,
        case_group: el.caseGroup.value,
        pseudocount: Number(el.pseudocount.value || 1),
      });
    }
    if (workflow === "significant_filter") {
      Object.assign(params, {
        fc_threshold: Number(el.fcThreshold.value || 1),
        p_threshold: Number(el.pThreshold.value || 0.05),
      });
    }
    if (workflow === "gene_annotation") {
      Object.assign(params, {
        annotation_dataset_id: el.annotationDataset.value,
        input_id_column: el.inputIdColumn.value,
        annotation_id_column: el.annotationIdColumn.value,
        annotation_columns: Array.from(el.annotationColumns.selectedOptions).map((option) => option.value),
      });
    }
    if (workflow === "sequence_function_annotation") {
      Object.assign(params, {
        id_column: el.sequenceIdColumn.value,
        sequence_column: el.sequenceColumn.value,
        motif_dataset_id: el.motifDataset.value,
      });
    }
    if (workflow === "homology_search_annotation") {
      Object.assign(params, {
        search_engine: el.homologyEngine.value,
        program: el.homologyProgram.value,
        id_column: el.homologyIdColumn.value,
        sequence_column: el.homologySequenceColumn.value,
        database_path: el.homologyDbPath.value.trim(),
        executable: el.homologyExecutable.value.trim(),
        evalue: el.homologyEvalue.value.trim() || "1e-5",
        max_target_seqs: Number(el.homologyMaxTargets.value || 5),
        threads: Number(el.homologyThreads.value || 1),
        diamond_sensitivity: el.diamondSensitivity.value,
      });
    }
    if (workflow === "variant_filter") {
      Object.assign(params, {
        min_quality: Number(el.minQuality.value || 0),
        impact_terms: el.impactTerms.value.trim(),
        gene_query: el.geneQuery.value.trim(),
      });
    }
    try {
      await api("/api/jobs", {
        method: "POST",
        body: { project_id: state.projectId, workflow, params },
      });
      await loadJobs();
      startPolling();
      toast("任务已进入队列。");
      activateView("jobs");
    } catch (error) {
      toast(error.message);
    }
  }

  async function loadJobs() {
    if (!state.projectId) return;
    const payload = await api(`/api/jobs?project_id=${encodeURIComponent(state.projectId)}`);
    state.jobs = payload.jobs;
    renderJobs();
    updateMetrics();
    if (state.jobs.some((job) => job.status === "queued" || job.status === "running")) {
      await loadDatasets();
    }
  }

  function renderJobs() {
    const html = buildJobTable(state.jobs);
    el.jobList.innerHTML = html;
    el.jobListDashboard.innerHTML = html;
    el.jobList.classList.toggle("empty-state", !state.jobs.length);
    el.jobListDashboard.classList.toggle("empty-state", !state.jobs.length);
  }

  function buildJobTable(jobs) {
    if (!jobs.length) return "暂无任务。";
    return `
      <table>
        <thead>
          <tr><th>状态</th><th>流程</th><th>创建时间</th><th>结果</th><th>信息</th></tr>
        </thead>
        <tbody>
          ${jobs
            .map(
              (job) => `
                <tr>
                  <td><span class="status status-${esc(job.status)}">${esc(job.status)}</span></td>
                  <td>${esc(workflowName(job.workflow))}</td>
                  <td>${localTime(job.created_at)}</td>
                  <td>${job.result_dataset_id ? `<button class="inline-action" type="button" data-preview-dataset="${esc(job.result_dataset_id)}">查看结果</button>` : "-"}</td>
                  <td>${esc(job.message || "")}</td>
                </tr>
              `
            )
            .join("")}
        </tbody>
      </table>
    `;
  }

  function workflowName(id) {
    const workflow = state.workflows.find((item) => item.id === id);
    return workflow ? workflow.name : id;
  }

  function startPolling() {
    stopPolling();
    state.pollTimer = window.setInterval(async () => {
      if (!state.projectId) return;
      await loadJobs().catch(() => {});
    }, 2500);
  }

  function stopPolling() {
    if (state.pollTimer) window.clearInterval(state.pollTimer);
    state.pollTimer = null;
  }

  function handleJobClick(event) {
    const button = event.target.closest("[data-preview-dataset]");
    if (!button) return;
    activateView("datasets");
    el.previewSelect.value = button.dataset.previewDataset;
    previewDataset();
  }

  async function previewDataset() {
    const datasetId = el.previewSelect.value;
    if (!datasetId) {
      el.tablePreview.classList.add("empty-state");
      el.tablePreview.textContent = "请选择项目和数据集。";
      return;
    }
    try {
      const payload = await api(`/api/datasets/${datasetId}?limit=80`);
      renderTable(payload.dataset);
    } catch (error) {
      el.tablePreview.classList.add("empty-state");
      el.tablePreview.textContent = error.message;
    }
  }

  function renderTable(dataset) {
    if (!dataset.rows.length) {
      el.tablePreview.classList.add("empty-state");
      el.tablePreview.textContent = "该数据集没有数据行。";
      return;
    }
    el.tablePreview.classList.remove("empty-state");
    const header = dataset.columns.map((column) => `<th>${esc(column)}</th>`).join("");
    const rows = dataset.rows
      .map((row) => `<tr>${dataset.columns.map((column) => `<td title="${esc(row[column] || "")}">${esc(row[column] || "")}</td>`).join("")}</tr>`)
      .join("");
    el.tablePreview.innerHTML = `<table><thead><tr>${header}</tr></thead><tbody>${rows}</tbody></table>`;
  }

  async function loadUsers() {
    const payload = await api("/api/users");
    el.userList.classList.remove("empty-state");
    el.userList.innerHTML = `
      <table>
        <thead><tr><th>用户名</th><th>显示名</th><th>登录方式</th><th>角色</th><th>创建时间</th></tr></thead>
        <tbody>${payload.users
          .map((user) => `<tr><td>${esc(user.username)}</td><td>${esc(user.display_name || user.username)}</td><td>${esc(user.auth_provider || "password")}</td><td>${esc(user.role)}</td><td>${localTime(user.created_at)}</td></tr>`)
          .join("")}</tbody>
      </table>
    `;
  }

  async function createUser(event) {
    event.preventDefault();
    try {
      await api("/api/users", {
        method: "POST",
        body: {
          username: el.newUsername.value.trim(),
          password: el.newPassword.value,
          role: el.newRole.value,
        },
      });
      el.userForm.reset();
      await loadUsers();
      toast("用户已创建。");
    } catch (error) {
      toast(error.message);
    }
  }

  function updateMetrics() {
    el.metrics.projects.textContent = state.projects.length;
    el.metrics.datasets.textContent = state.datasets.length;
    el.metrics.jobs.textContent = state.jobs.length;
    el.metrics.finished.textContent = state.jobs.filter((job) => job.status === "succeeded").length;
  }

  function toast(message) {
    el.toast.textContent = message;
    el.toast.classList.add("show");
    window.clearTimeout(toast.timer);
    toast.timer = window.setTimeout(() => el.toast.classList.remove("show"), 2600);
  }

  function esc(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  function localTime(value) {
    if (!value) return "";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN", { hour12: false });
  }

  function label(value) {
    return (
      {
        transcriptome: "转录组",
        metabolome: "代谢组",
        proteome: "蛋白组",
        genome: "基因组",
        custom: "其他",
        expression: "表达/定量矩阵",
        differential: "差异分析结果",
        metadata: "样本信息",
        annotation: "注释/通用表格",
        sequence: "FASTA 序列",
      }[value] || value
    );
  }
})();
