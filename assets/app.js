(function () {
  "use strict";

  const STORAGE_KEY = "bioinfo-platform-stage1-v1";
  const MAX_PREVIEW_ROWS = 80;
  const MAX_SEARCH_ROWS = 200;
  const palette = ["#0f766e", "#b45309", "#4338ca", "#9f1239", "#047857", "#7c3aed", "#be123c", "#0369a1"];

  const el = {
    projectForm: qs("#project-form"),
    projectName: qs("#project-name"),
    projectOrganism: qs("#project-organism"),
    projectDescription: qs("#project-description"),
    projectList: qs("#project-list"),
    seedDemo: qs("#seed-demo"),
    activeTitle: qs("#active-project-title"),
    activeSubtitle: qs("#active-project-subtitle"),
    exportProject: qs("#export-project"),
    importProjectJson: qs("#import-project-json"),
    deleteProject: qs("#delete-project"),
    uploadForm: qs("#upload-form"),
    uploadSubmit: qs("#upload-submit"),
    datasetName: qs("#dataset-name"),
    omicsType: qs("#omics-type"),
    datasetType: qs("#dataset-type"),
    dataFile: qs("#data-file"),
    dropzone: qs(".dropzone"),
    datasetList: qs("#dataset-list"),
    deleteDataset: qs("#delete-dataset"),
    tabs: qsa(".tab"),
    tabPanels: qsa(".tab-panel"),
    metrics: {
      datasets: qs("#metric-datasets"),
      samples: qs("#metric-samples"),
      features: qs("#metric-features"),
      shortlist: qs("#metric-shortlist"),
    },
    globalSearch: qs("#global-search"),
    runSearch: qs("#run-search"),
    searchResults: qs("#search-results"),
    addFirstSearch: qs("#add-first-search"),
    previewDataset: qs("#preview-dataset"),
    tableFilter: qs("#table-filter"),
    tablePreview: qs("#table-preview"),
    exportCurrentTable: qs("#export-current-table"),
    shortlist: qs("#shortlist"),
    clearShortlist: qs("#clear-shortlist"),
    visualDataset: qs("#visual-dataset"),
    renderVisual: qs("#render-visual"),
    visualOutput: qs("#visual-output"),
    featureFocus: qs("#feature-focus"),
    fcThreshold: qs("#fc-threshold"),
    pThreshold: qs("#p-threshold"),
    reportNotes: qs("#report-notes"),
    downloadReport: qs("#download-report"),
    copySummary: qs("#copy-summary"),
    reportPreview: qs("#report-preview"),
    toast: qs("#toast"),
  };

  let state = loadState();
  let selectedDatasetId = null;
  let searchHits = [];
  let toastTimer = null;

  bindEvents();
  ensureInitialState();
  render();

  function qs(selector, root = document) {
    return root.querySelector(selector);
  }

  function qsa(selector, root = document) {
    return Array.from(root.querySelectorAll(selector));
  }

  function bindEvents() {
    el.projectForm.addEventListener("submit", handleCreateProject);
    el.seedDemo.addEventListener("click", seedDemoProject);
    el.exportProject.addEventListener("click", exportActiveProject);
    el.importProjectJson.addEventListener("change", importProjectJson);
    el.deleteProject.addEventListener("click", deleteActiveProject);
    el.uploadForm.addEventListener("submit", handleUpload);
    el.dataFile.addEventListener("change", handleFileSelection);
    el.datasetList.addEventListener("click", handleDatasetListClick);
    el.deleteDataset.addEventListener("click", deleteSelectedDataset);
    el.tabs.forEach((tab) => tab.addEventListener("click", () => activateTab(tab.dataset.tab)));
    el.runSearch.addEventListener("click", runSearch);
    el.globalSearch.addEventListener("keydown", (event) => {
      if (event.key === "Enter") runSearch();
    });
    el.searchResults.addEventListener("click", handleSearchAction);
    el.addFirstSearch.addEventListener("click", () => {
      if (searchHits[0]) addToShortlist(searchHits[0]);
    });
    el.previewDataset.addEventListener("change", () => {
      selectedDatasetId = el.previewDataset.value || selectedDatasetId;
      render();
    });
    el.tableFilter.addEventListener("input", renderTablePreview);
    el.exportCurrentTable.addEventListener("click", exportCurrentTable);
    el.shortlist.addEventListener("click", handleShortlistAction);
    el.clearShortlist.addEventListener("click", clearShortlist);
    el.visualDataset.addEventListener("change", () => {
      selectedDatasetId = el.visualDataset.value || selectedDatasetId;
      render();
    });
    el.renderVisual.addEventListener("click", renderVisual);
    el.featureFocus.addEventListener("keydown", (event) => {
      if (event.key === "Enter") renderVisual();
    });
    el.reportNotes.addEventListener("input", () => {
      const project = getActiveProject();
      if (!project) return;
      project.reportNotes = el.reportNotes.value;
      touchProject(project);
      saveState();
      renderReportPreview();
    });
    el.downloadReport.addEventListener("click", downloadReport);
    el.copySummary.addEventListener("click", copySummary);
  }

  function ensureInitialState() {
    if (!state || !Array.isArray(state.projects)) {
      state = { projects: [], activeProjectId: null };
    }
    if (!state.activeProjectId && state.projects.length) {
      state.activeProjectId = state.projects[0].id;
    }
    const project = getActiveProject();
    if (project && project.datasets.length && !selectedDatasetId) {
      selectedDatasetId = project.datasets[0].id;
    }
  }

  function loadState() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      return raw ? JSON.parse(raw) : { projects: [], activeProjectId: null };
    } catch (error) {
      return { projects: [], activeProjectId: null };
    }
  }

  function saveState() {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  }

  function handleCreateProject(event) {
    event.preventDefault();
    const name = el.projectName.value.trim();
    if (!name) return;
    const project = {
      id: createId("project"),
      name,
      organism: el.projectOrganism.value.trim(),
      description: el.projectDescription.value.trim(),
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
      samples: [],
      datasets: [],
      shortlist: [],
      reportNotes: "",
    };
    state.projects.unshift(project);
    state.activeProjectId = project.id;
    selectedDatasetId = null;
    saveState();
    el.projectForm.reset();
    toast("项目已创建。");
    render();
  }

  function getActiveProject() {
    return state.projects.find((project) => project.id === state.activeProjectId) || null;
  }

  function touchProject(project) {
    project.updatedAt = new Date().toISOString();
  }

  function createId(prefix) {
    const random = typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`;
    return `${prefix}-${random}`;
  }

  function handleFileSelection() {
    const file = el.dataFile.files[0];
    el.uploadSubmit.disabled = !getActiveProject() || !file;
    el.dropzone.classList.toggle("has-file", Boolean(file));
    el.dropzone.querySelector("span").textContent = file ? file.name : "选择 CSV、TSV 或 TXT 文件";
    if (file && !el.datasetName.value.trim()) {
      el.datasetName.value = file.name.replace(/\.[^.]+$/, "");
    }
  }

  async function handleUpload(event) {
    event.preventDefault();
    const project = getActiveProject();
    const file = el.dataFile.files[0];
    if (!project || !file) {
      toast("请先创建项目并选择文件。");
      return;
    }

    try {
      const text = await readTextFile(file);
      const parsed = parseDelimited(text);
      if (!parsed.rows.length) {
        toast("文件中没有可导入的数据行。");
        return;
      }
      const dataset = createDataset({
        name: el.datasetName.value.trim() || file.name,
        omicsType: el.omicsType.value,
        dataType: el.datasetType.value,
        sourceFile: file.name,
        columns: parsed.columns,
        rows: parsed.rows,
        delimiter: parsed.delimiter,
      });

      project.datasets.unshift(dataset);
      if (dataset.type === "metadata") {
        project.samples = parsed.rows;
      }
      touchProject(project);
      state.activeProjectId = project.id;
      selectedDatasetId = dataset.id;
      saveState();
      el.uploadForm.reset();
      handleFileSelection();
      toast(`已导入 ${dataset.rows.length} 行数据。`);
      render();
      activateTab("explore");
    } catch (error) {
      toast(`导入失败：${error.message}`);
    }
  }

  function readTextFile(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("文件读取失败"));
      reader.readAsText(file, "utf-8");
    });
  }

  function createDataset(input) {
    const profile = detectProfile(input.dataType, input.columns, input.rows);
    return {
      id: createId("dataset"),
      name: input.name,
      omicsType: input.omicsType,
      type: input.dataType,
      sourceFile: input.sourceFile,
      importedAt: new Date().toISOString(),
      delimiter: input.delimiter,
      columns: input.columns,
      rows: input.rows,
      profile,
    };
  }

  function parseDelimited(text) {
    const clean = text.replace(/^\uFEFF/, "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
    const delimiter = detectDelimiter(clean);
    const matrix = csvParse(clean, delimiter)
      .map((row) => row.map((cell) => cell.trim()))
      .filter((row) => row.some((cell) => cell !== ""));
    if (!matrix.length) return { columns: [], rows: [], delimiter };
    const columns = uniqueHeaders(matrix[0]);
    const rows = matrix.slice(1).map((row) => {
      const item = {};
      columns.forEach((column, index) => {
        item[column] = row[index] || "";
      });
      return item;
    });
    return { columns, rows, delimiter };
  }

  function detectDelimiter(text) {
    const header = text.split(/\n/).find((line) => line.trim()) || "";
    const candidates = ["\t", ",", ";"];
    return candidates
      .map((delimiter) => ({ delimiter, count: header.split(delimiter).length - 1 }))
      .sort((a, b) => b.count - a.count)[0].delimiter;
  }

  function csvParse(text, delimiter) {
    const rows = [];
    let row = [];
    let cell = "";
    let inQuotes = false;

    for (let i = 0; i < text.length; i += 1) {
      const char = text[i];
      const next = text[i + 1];

      if (char === '"') {
        if (inQuotes && next === '"') {
          cell += '"';
          i += 1;
        } else {
          inQuotes = !inQuotes;
        }
      } else if (char === delimiter && !inQuotes) {
        row.push(cell);
        cell = "";
      } else if (char === "\n" && !inQuotes) {
        row.push(cell);
        rows.push(row);
        row = [];
        cell = "";
      } else {
        cell += char;
      }
    }

    if (cell !== "" || row.length) {
      row.push(cell);
      rows.push(row);
    }
    return rows;
  }

  function uniqueHeaders(headers) {
    const seen = new Map();
    return headers.map((header, index) => {
      const base = header.trim() || `column_${index + 1}`;
      const count = seen.get(base) || 0;
      seen.set(base, count + 1);
      return count ? `${base}_${count + 1}` : base;
    });
  }

  function detectProfile(type, columns, rows) {
    const idColumn = findColumn(columns, [
      "gene",
      "gene_id",
      "geneid",
      "symbol",
      "id",
      "name",
      "metabolite",
      "metabolite_id",
      "protein",
      "protein_id",
      "accession",
      "variant",
      "locus",
      "feature",
    ]) || columns[0];
    const numericColumns = columns.filter((column) => numericRatio(rows, column) >= 0.5);
    const logfcColumn = findColumn(columns, ["log2foldchange", "log2fc", "logfc", "lfc", "foldchange", "fc"]);
    const padjColumn = findColumn(columns, ["padj", "fdr", "qvalue", "q_value", "adjpvalue", "adjustedpvalue", "p_adjust"]);
    const pValueColumn = findColumn(columns, ["pvalue", "p_value", "p.value", "pval", "p"]);
    const symbolColumn = findColumn(columns, ["symbol", "gene_symbol", "name", "description", "compound", "metabolite"]);
    const sampleColumn = findColumn(columns, ["sample", "sampleid", "sample_id", "sample_name"]);
    const groupColumn = findColumn(columns, ["group", "condition", "treatment", "class", "phenotype"]);
    const sampleColumns =
      type === "expression"
        ? columns.filter((column) => column !== idColumn && numericColumns.includes(column))
        : numericColumns.filter((column) => ![logfcColumn, padjColumn, pValueColumn].includes(column));

    return {
      idColumn,
      symbolColumn,
      numericColumns,
      sampleColumns,
      logfcColumn,
      pValueColumn,
      padjColumn,
      sampleColumn,
      groupColumn,
    };
  }

  function findColumn(columns, candidates) {
    const normalizedCandidates = candidates.map(normalizeKey);
    return columns.find((column) => normalizedCandidates.includes(normalizeKey(column))) || null;
  }

  function normalizeKey(value) {
    return String(value || "")
      .toLowerCase()
      .replace(/[^a-z0-9]/g, "");
  }

  function numericRatio(rows, column) {
    if (!rows.length) return 0;
    const tested = rows.slice(0, Math.min(rows.length, 200));
    const numeric = tested.filter((row) => Number.isFinite(toNumber(row[column]))).length;
    return numeric / tested.length;
  }

  function toNumber(value) {
    if (value === null || value === undefined) return NaN;
    const text = String(value).trim();
    if (!text || /^(na|nan|null|none|inf|-inf)$/i.test(text)) return NaN;
    return Number(text.replace(/,/g, ""));
  }

  function render() {
    const project = getActiveProject();
    renderProjects(project);
    renderActiveProject(project);
    renderDatasets(project);
    renderDatasetSelectors(project);
    renderSearchResults();
    renderTablePreview();
    renderShortlist(project);
    renderReportPreview();
    updateControls(project);
  }

  function renderProjects(activeProject) {
    if (!state.projects.length) {
      el.projectList.innerHTML = `<div class="empty-state">暂无项目。</div>`;
      return;
    }
    el.projectList.innerHTML = state.projects
      .map(
        (project) => `
          <button class="project-item ${activeProject && activeProject.id === project.id ? "active" : ""}" type="button" data-project-id="${escapeAttr(project.id)}">
            <strong>${escapeHtml(project.name)}</strong>
            <span class="item-meta">
              <span>${escapeHtml(project.organism || "未填写物种")}</span>
              <span>${project.datasets.length} 个数据集</span>
            </span>
          </button>
        `
      )
      .join("");
    qsa(".project-item", el.projectList).forEach((item) => {
      item.addEventListener("click", () => {
        state.activeProjectId = item.dataset.projectId;
        const project = getActiveProject();
        selectedDatasetId = project && project.datasets[0] ? project.datasets[0].id : null;
        searchHits = [];
        saveState();
        render();
      });
    });
  }

  function renderActiveProject(project) {
    if (!project) {
      el.activeTitle.textContent = "请选择或创建项目";
      el.activeSubtitle.textContent = "项目、样本、数据表、图表和报告都会保存在当前浏览器。";
      setMetrics(0, 0, 0, 0);
      return;
    }
    el.activeTitle.textContent = project.name;
    const updated = formatDate(project.updatedAt);
    el.activeSubtitle.textContent = `${project.organism || "未填写物种"} · ${project.description || "暂无研究说明"} · 更新于 ${updated}`;
    const features = project.datasets.reduce((sum, dataset) => sum + dataset.rows.length, 0);
    setMetrics(project.datasets.length, project.samples.length, features, project.shortlist.length);
  }

  function setMetrics(datasets, samples, features, shortlist) {
    el.metrics.datasets.textContent = datasets;
    el.metrics.samples.textContent = samples;
    el.metrics.features.textContent = features;
    el.metrics.shortlist.textContent = shortlist;
  }

  function renderDatasets(project) {
    if (!project || !project.datasets.length) {
      el.datasetList.classList.add("empty-state");
      el.datasetList.innerHTML = "还没有导入数据。";
      return;
    }
    el.datasetList.classList.remove("empty-state");
    el.datasetList.innerHTML = project.datasets
      .map(
        (dataset) => `
          <button class="dataset-item ${dataset.id === selectedDatasetId ? "active" : ""}" type="button" data-dataset-id="${escapeAttr(dataset.id)}">
            <strong>${escapeHtml(dataset.name)}</strong>
            <span class="item-meta">
              <span class="tag">${omicsLabel(dataset.omicsType)}</span>
              <span class="tag alt">${typeLabel(dataset.type)}</span>
              <span>${dataset.rows.length} 行</span>
              <span>${dataset.columns.length} 列</span>
            </span>
            <span class="item-meta">${escapeHtml(dataset.sourceFile || "")}</span>
          </button>
        `
      )
      .join("");
  }

  function handleDatasetListClick(event) {
    const item = event.target.closest("[data-dataset-id]");
    if (!item) return;
    selectedDatasetId = item.dataset.datasetId;
    render();
  }

  function renderDatasetSelectors(project) {
    const options =
      project && project.datasets.length
        ? project.datasets.map((dataset) => `<option value="${escapeAttr(dataset.id)}">${escapeHtml(dataset.name)}</option>`).join("")
        : `<option value="">暂无数据集</option>`;
    el.previewDataset.innerHTML = options;
    el.visualDataset.innerHTML = options;
    if (selectedDatasetId) {
      el.previewDataset.value = selectedDatasetId;
      el.visualDataset.value = selectedDatasetId;
    }
  }

  function updateControls(project) {
    const hasProject = Boolean(project);
    const hasDataset = Boolean(project && project.datasets.length);
    const hasSelected = Boolean(getSelectedDataset());
    el.uploadSubmit.disabled = !hasProject || !el.dataFile.files[0];
    el.exportProject.disabled = !hasProject;
    el.deleteProject.disabled = !hasProject;
    el.deleteDataset.disabled = !hasSelected;
    el.exportCurrentTable.disabled = !hasSelected;
    el.renderVisual.disabled = !hasSelected;
    el.downloadReport.disabled = !hasProject;
    el.copySummary.disabled = !hasProject;
    el.addFirstSearch.disabled = !searchHits.length;
    el.reportNotes.value = project ? project.reportNotes || "" : "";
    el.globalSearch.disabled = !hasDataset;
    el.runSearch.disabled = !hasDataset;
  }

  function getSelectedDataset() {
    const project = getActiveProject();
    if (!project) return null;
    return project.datasets.find((dataset) => dataset.id === selectedDatasetId) || project.datasets[0] || null;
  }

  function deleteSelectedDataset() {
    const project = getActiveProject();
    const dataset = getSelectedDataset();
    if (!project || !dataset) return;
    project.datasets = project.datasets.filter((item) => item.id !== dataset.id);
    if (dataset.type === "metadata") {
      const nextMetadata = project.datasets.find((item) => item.type === "metadata");
      project.samples = nextMetadata ? nextMetadata.rows : [];
    }
    selectedDatasetId = project.datasets[0] ? project.datasets[0].id : null;
    touchProject(project);
    saveState();
    toast("数据集已删除。");
    render();
  }

  function runSearch() {
    const project = getActiveProject();
    const query = el.globalSearch.value.trim().toLowerCase();
    if (!project || !query) {
      searchHits = [];
      renderSearchResults();
      updateControls(project);
      return;
    }

    const hits = [];
    for (const dataset of project.datasets) {
      for (const row of dataset.rows) {
        const values = Object.values(row).map((value) => String(value || ""));
        const matchedColumn = dataset.columns.find((column) => String(row[column] || "").toLowerCase().includes(query));
        if (matchedColumn) {
          hits.push({
            datasetId: dataset.id,
            datasetName: dataset.name,
            omicsType: dataset.omicsType,
            type: dataset.type,
            id: row[dataset.profile.idColumn] || values[0] || "",
            label: row[dataset.profile.symbolColumn] || row[dataset.profile.idColumn] || values[0] || "",
            matchedColumn,
            matchedValue: row[matchedColumn],
            row,
          });
        }
        if (hits.length >= MAX_SEARCH_ROWS) break;
      }
      if (hits.length >= MAX_SEARCH_ROWS) break;
    }
    searchHits = hits;
    renderSearchResults();
    updateControls(project);
  }

  function renderSearchResults() {
    if (!searchHits.length) {
      el.searchResults.classList.add("empty-state");
      el.searchResults.innerHTML = el.globalSearch.value.trim() ? "没有找到匹配结果。" : "输入关键词后开始检索。";
      return;
    }
    el.searchResults.classList.remove("empty-state");
    const rows = searchHits
      .map(
        (hit, index) => `
          <tr>
            <td><button class="inline-action" type="button" data-add-hit="${index}">加入候选</button></td>
            <td>${escapeHtml(hit.id)}</td>
            <td>${escapeHtml(hit.label)}</td>
            <td>${escapeHtml(hit.datasetName)}</td>
            <td>${omicsLabel(hit.omicsType)}</td>
            <td>${typeLabel(hit.type)}</td>
            <td>${escapeHtml(hit.matchedColumn)}</td>
            <td>${escapeHtml(hit.matchedValue)}</td>
          </tr>
        `
      )
      .join("");
    el.searchResults.innerHTML = `
      <table>
        <thead>
          <tr>
            <th>操作</th>
            <th>ID</th>
            <th>名称</th>
            <th>数据集</th>
            <th>组学</th>
            <th>类型</th>
            <th>匹配字段</th>
            <th>匹配内容</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    `;
  }

  function handleSearchAction(event) {
    const button = event.target.closest("[data-add-hit]");
    if (!button) return;
    addToShortlist(searchHits[Number(button.dataset.addHit)]);
  }

  function addToShortlist(hit) {
    const project = getActiveProject();
    if (!project || !hit) return;
    const key = `${hit.datasetId}:${hit.id}:${hit.label}`;
    if (project.shortlist.some((item) => item.key === key)) {
      toast("候选对象已存在。");
      return;
    }
    project.shortlist.unshift({
      key,
      id: hit.id,
      label: hit.label,
      datasetId: hit.datasetId,
      datasetName: hit.datasetName,
      omicsType: hit.omicsType,
      type: hit.type,
      addedAt: new Date().toISOString(),
      row: hit.row,
    });
    touchProject(project);
    saveState();
    toast("已加入候选对象篮。");
    render();
  }

  function renderShortlist(project) {
    if (!project || !project.shortlist.length) {
      el.shortlist.classList.add("empty-state");
      el.shortlist.innerHTML = "暂无候选对象。";
      return;
    }
    el.shortlist.classList.remove("empty-state");
    el.shortlist.innerHTML = project.shortlist
      .map(
        (item, index) => `
          <div class="shortlist-item">
            <div>
              <strong>${escapeHtml(item.label || item.id)}</strong>
              <div class="item-meta">
                <span>${escapeHtml(item.id)}</span>
                <span class="tag">${omicsLabel(item.omicsType)}</span>
                <span>${escapeHtml(item.datasetName)}</span>
              </div>
            </div>
            <button class="ghost compact" type="button" data-remove-shortlist="${index}">移除</button>
          </div>
        `
      )
      .join("");
  }

  function handleShortlistAction(event) {
    const button = event.target.closest("[data-remove-shortlist]");
    if (!button) return;
    const project = getActiveProject();
    if (!project) return;
    project.shortlist.splice(Number(button.dataset.removeShortlist), 1);
    touchProject(project);
    saveState();
    render();
  }

  function clearShortlist() {
    const project = getActiveProject();
    if (!project) return;
    project.shortlist = [];
    touchProject(project);
    saveState();
    render();
  }

  function renderTablePreview() {
    const dataset = getSelectedDataset();
    if (!dataset) {
      el.tablePreview.classList.add("empty-state");
      el.tablePreview.innerHTML = "请选择数据集。";
      return;
    }
    const filter = el.tableFilter.value.trim().toLowerCase();
    const rows = dataset.rows
      .filter((row) => !filter || dataset.columns.some((column) => String(row[column] || "").toLowerCase().includes(filter)))
      .slice(0, MAX_PREVIEW_ROWS);
    if (!rows.length) {
      el.tablePreview.classList.add("empty-state");
      el.tablePreview.innerHTML = "没有符合条件的数据行。";
      return;
    }
    el.tablePreview.classList.remove("empty-state");
    el.tablePreview.innerHTML = buildTable(dataset.columns, rows);
  }

  function buildTable(columns, rows) {
    const header = columns.map((column) => `<th>${escapeHtml(column)}</th>`).join("");
    const body = rows
      .map((row) => `<tr>${columns.map((column) => `<td title="${escapeAttr(row[column])}">${escapeHtml(row[column])}</td>`).join("")}</tr>`)
      .join("");
    return `<table><thead><tr>${header}</tr></thead><tbody>${body}</tbody></table>`;
  }

  function exportCurrentTable() {
    const dataset = getSelectedDataset();
    if (!dataset) return;
    const csv = toCsv(dataset.columns, dataset.rows);
    downloadBlob(csv, `${safeFileName(dataset.name)}.csv`, "text/csv;charset=utf-8");
  }

  function toCsv(columns, rows) {
    const quote = (value) => `"${String(value ?? "").replace(/"/g, '""')}"`;
    return [columns.map(quote).join(","), ...rows.map((row) => columns.map((column) => quote(row[column])).join(","))].join("\n");
  }

  function renderVisual() {
    const dataset = getSelectedDataset();
    const project = getActiveProject();
    if (!dataset || !project) {
      el.visualOutput.classList.add("empty-state");
      el.visualOutput.innerHTML = "选择数据集后生成图表。";
      return;
    }

    el.visualOutput.classList.remove("empty-state");
    if (dataset.type === "differential") {
      el.visualOutput.innerHTML = renderDifferentialVisual(dataset);
    } else if (dataset.type === "expression") {
      el.visualOutput.innerHTML = renderExpressionVisual(dataset, project);
    } else if (dataset.type === "metadata") {
      el.visualOutput.innerHTML = renderMetadataVisual(dataset);
    } else {
      el.visualOutput.innerHTML = renderAnnotationVisual(dataset);
    }
  }

  function renderDifferentialVisual(dataset) {
    const fc = Number(el.fcThreshold.value) || 1;
    const p = Number(el.pThreshold.value) || 0.05;
    const profile = dataset.profile;
    if (!profile.logfcColumn || !(profile.padjColumn || profile.pValueColumn)) {
      return `<div class="empty-state">该数据集未识别到 log2FC 与 P/FDR 字段，无法生成火山图。</div>`;
    }
    const pColumn = profile.padjColumn || profile.pValueColumn;
    const points = dataset.rows
      .map((row) => {
        const x = toNumber(row[profile.logfcColumn]);
        const rawP = toNumber(row[pColumn]);
        const y = rawP > 0 ? -Math.log10(rawP) : NaN;
        return { x, y, rawP, row, label: row[profile.symbolColumn] || row[profile.idColumn] || "" };
      })
      .filter((point) => Number.isFinite(point.x) && Number.isFinite(point.y));
    if (!points.length) {
      return `<div class="empty-state">没有可用于火山图的数值行。</div>`;
    }
    const up = points.filter((point) => point.x >= fc && point.rawP <= p).length;
    const down = points.filter((point) => point.x <= -fc && point.rawP <= p).length;
    const svg = volcanoSvg(points, fc, p);
    const topRows = points
      .slice()
      .sort((a, b) => a.rawP - b.rawP)
      .slice(0, 12)
      .map((point) => point.row);
    return `
      <div class="chart-grid">
        <section class="chart-card">
          <h3>火山图：${escapeHtml(dataset.name)}</h3>
          ${svg}
          <p class="chart-note">显著上调 ${up} 个，显著下调 ${down} 个；阈值为 |log2FC| >= ${fc}，P/FDR <= ${p}。</p>
        </section>
        <section class="chart-card">
          <h3>显著性排序前 12 行</h3>
          ${buildTable(dataset.columns, topRows)}
        </section>
      </div>
    `;
  }

  function volcanoSvg(points, fcThreshold, pThreshold) {
    const width = 940;
    const height = 500;
    const margin = { top: 26, right: 28, bottom: 56, left: 64 };
    const plotW = width - margin.left - margin.right;
    const plotH = height - margin.top - margin.bottom;
    const maxAbsX = Math.max(1, ...points.map((point) => Math.abs(point.x)));
    const maxY = Math.max(2, ...points.map((point) => point.y));
    const xMin = -maxAbsX * 1.08;
    const xMax = maxAbsX * 1.08;
    const yMax = maxY * 1.08;
    const xScale = (x) => margin.left + ((x - xMin) / (xMax - xMin)) * plotW;
    const yScale = (y) => margin.top + plotH - (y / yMax) * plotH;
    const yCut = -Math.log10(Math.max(pThreshold, 1e-300));
    const xTicks = [-Math.ceil(maxAbsX), 0, Math.ceil(maxAbsX)];
    const yTicks = [0, Math.round(yMax / 2), Math.round(yMax)];
    const labels = points
      .filter((point) => Math.abs(point.x) >= fcThreshold && point.rawP <= pThreshold)
      .sort((a, b) => b.y - a.y)
      .slice(0, 6);
    const circles = points
      .map((point) => {
        const color = point.rawP <= pThreshold && point.x >= fcThreshold ? "#9f1239" : point.rawP <= pThreshold && point.x <= -fcThreshold ? "#0f766e" : "#9ca3af";
        return `<circle cx="${xScale(point.x).toFixed(2)}" cy="${yScale(point.y).toFixed(2)}" r="3" fill="${color}" opacity="0.72" />`;
      })
      .join("");
    const labelText = labels
      .map(
        (point) =>
          `<text x="${xScale(point.x) + 6}" y="${yScale(point.y) - 6}" font-size="11" fill="#202124">${escapeSvg(truncate(point.label, 18))}</text>`
      )
      .join("");
    return `
      <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="差异分析火山图">
        <rect x="0" y="0" width="${width}" height="${height}" fill="#ffffff" />
        <line x1="${margin.left}" y1="${margin.top + plotH}" x2="${margin.left + plotW}" y2="${margin.top + plotH}" stroke="#475569" />
        <line x1="${margin.left}" y1="${margin.top}" x2="${margin.left}" y2="${margin.top + plotH}" stroke="#475569" />
        ${xTicks.map((tick) => `<text x="${xScale(tick)}" y="${height - 26}" text-anchor="middle" font-size="12" fill="#475569">${tick}</text>`).join("")}
        ${yTicks
          .map(
            (tick) =>
              `<line x1="${margin.left - 5}" x2="${margin.left}" y1="${yScale(tick)}" y2="${yScale(tick)}" stroke="#475569" /><text x="${margin.left - 10}" y="${yScale(tick) + 4}" text-anchor="end" font-size="12" fill="#475569">${tick}</text>`
          )
          .join("")}
        <line x1="${xScale(-fcThreshold)}" y1="${margin.top}" x2="${xScale(-fcThreshold)}" y2="${margin.top + plotH}" stroke="#b45309" stroke-dasharray="5 5" />
        <line x1="${xScale(fcThreshold)}" y1="${margin.top}" x2="${xScale(fcThreshold)}" y2="${margin.top + plotH}" stroke="#b45309" stroke-dasharray="5 5" />
        <line x1="${margin.left}" y1="${yScale(yCut)}" x2="${margin.left + plotW}" y2="${yScale(yCut)}" stroke="#b45309" stroke-dasharray="5 5" />
        ${circles}
        ${labelText}
        <text x="${margin.left + plotW / 2}" y="${height - 8}" text-anchor="middle" font-size="13" fill="#202124">log2FC</text>
        <text x="18" y="${margin.top + plotH / 2}" transform="rotate(-90 18 ${margin.top + plotH / 2})" text-anchor="middle" font-size="13" fill="#202124">-log10(P/FDR)</text>
      </svg>
    `;
  }

  function renderExpressionVisual(dataset, project) {
    const profile = dataset.profile;
    if (!profile.sampleColumns.length) {
      return `<div class="empty-state">该表达矩阵没有识别到样本数值列。</div>`;
    }
    const focus = el.featureFocus.value.trim();
    const featureRow =
      findFeatureRow(dataset, focus) ||
      dataset.rows.find((row) => profile.sampleColumns.some((column) => Number.isFinite(toNumber(row[column]))));
    return `
      <div class="chart-grid">
        <section class="chart-card">
          <h3>表达热图：${escapeHtml(dataset.name)}</h3>
          ${heatmapSvg(dataset)}
          <p class="chart-note">默认展示方差最高的前 30 个对象，按行进行 0-1 标准化。</p>
        </section>
        <section class="chart-card">
          <h3>目标对象表达量</h3>
          ${featureRow ? expressionBarSvg(dataset, project, featureRow) : `<div class="empty-state">未找到可绘制的目标对象。</div>`}
        </section>
      </div>
    `;
  }

  function findFeatureRow(dataset, focus) {
    if (!focus) return null;
    const query = focus.toLowerCase();
    const profile = dataset.profile;
    return dataset.rows.find((row) => {
      const id = String(row[profile.idColumn] || "").toLowerCase();
      const symbol = String(row[profile.symbolColumn] || "").toLowerCase();
      return id.includes(query) || symbol.includes(query);
    });
  }

  function heatmapSvg(dataset) {
    const profile = dataset.profile;
    const sampleColumns = profile.sampleColumns.slice(0, 16);
    const rows = dataset.rows
      .map((row) => ({
        row,
        id: row[profile.symbolColumn] || row[profile.idColumn] || "",
        values: sampleColumns.map((column) => toNumber(row[column])),
      }))
      .filter((item) => item.values.filter(Number.isFinite).length >= 2)
      .map((item) => ({ ...item, variance: variance(item.values) }))
      .sort((a, b) => b.variance - a.variance)
      .slice(0, 30);
    if (!rows.length) return `<div class="empty-state">没有足够的数值生成热图。</div>`;
    const cellW = 52;
    const cellH = 22;
    const left = 140;
    const top = 70;
    const width = left + sampleColumns.length * cellW + 30;
    const height = top + rows.length * cellH + 40;
    const rects = rows
      .map((item, rowIndex) => {
        const finite = item.values.filter(Number.isFinite);
        const min = Math.min(...finite);
        const max = Math.max(...finite);
        return item.values
          .map((value, colIndex) => {
            const ratio = Number.isFinite(value) && max !== min ? (value - min) / (max - min) : 0.5;
            return `<rect x="${left + colIndex * cellW}" y="${top + rowIndex * cellH}" width="${cellW}" height="${cellH}" fill="${heatColor(ratio)}"><title>${escapeHtml(sampleColumns[colIndex])}: ${escapeHtml(value)}</title></rect>`;
          })
          .join("");
      })
      .join("");
    const rowLabels = rows
      .map(
        (item, index) =>
          `<text x="${left - 8}" y="${top + index * cellH + 15}" text-anchor="end" font-size="11" fill="#202124">${escapeSvg(truncate(item.id, 20))}</text>`
      )
      .join("");
    const colLabels = sampleColumns
      .map(
        (sample, index) =>
          `<text x="${left + index * cellW + cellW / 2}" y="${top - 8}" transform="rotate(-45 ${left + index * cellW + cellW / 2} ${top - 8})" text-anchor="start" font-size="11" fill="#202124">${escapeSvg(truncate(sample, 16))}</text>`
      )
      .join("");
    return `
      <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="表达矩阵热图">
        <rect width="${width}" height="${height}" fill="#ffffff" />
        ${colLabels}
        ${rowLabels}
        ${rects}
        <rect x="${left}" y="${top}" width="${sampleColumns.length * cellW}" height="${rows.length * cellH}" fill="none" stroke="#d9dfd9" />
      </svg>
    `;
  }

  function expressionBarSvg(dataset, project, row) {
    const profile = dataset.profile;
    const values = profile.sampleColumns
      .map((sample) => ({ sample, value: toNumber(row[sample]) }))
      .filter((item) => Number.isFinite(item.value));
    if (!values.length) return `<div class="empty-state">该对象没有可绘制的样本数值。</div>`;
    const groupMap = buildSampleGroupMap(project);
    const width = 940;
    const height = 420;
    const margin = { top: 34, right: 28, bottom: 96, left: 68 };
    const plotW = width - margin.left - margin.right;
    const plotH = height - margin.top - margin.bottom;
    const maxValue = Math.max(...values.map((item) => item.value), 1);
    const minValue = Math.min(...values.map((item) => item.value), 0);
    const yMin = Math.min(0, minValue);
    const yMax = maxValue * 1.12;
    const barGap = 10;
    const barW = Math.max(12, (plotW - barGap * (values.length - 1)) / values.length);
    const yScale = (value) => margin.top + plotH - ((value - yMin) / (yMax - yMin || 1)) * plotH;
    const groups = new Map();
    values.forEach((item) => {
      const group = groupMap.get(item.sample) || "未分组";
      if (!groups.has(group)) groups.set(group, palette[groups.size % palette.length]);
    });
    const bars = values
      .map((item, index) => {
        const group = groupMap.get(item.sample) || "未分组";
        const color = groups.get(group);
        const x = margin.left + index * (barW + barGap);
        const y = yScale(Math.max(item.value, 0));
        const baseline = yScale(0);
        const heightValue = Math.abs(baseline - yScale(item.value));
        return `
          <rect x="${x}" y="${Math.min(y, baseline)}" width="${barW}" height="${heightValue}" fill="${color}" opacity="0.88">
            <title>${escapeHtml(item.sample)}: ${item.value}</title>
          </rect>
          <text x="${x + barW / 2}" y="${height - 34}" transform="rotate(-45 ${x + barW / 2} ${height - 34})" text-anchor="end" font-size="11" fill="#202124">${escapeSvg(truncate(item.sample, 18))}</text>
        `;
      })
      .join("");
    const legend = Array.from(groups.entries())
      .map(
        ([group, color], index) =>
          `<rect x="${margin.left + index * 120}" y="10" width="12" height="12" fill="${color}" /><text x="${margin.left + index * 120 + 18}" y="21" font-size="12" fill="#202124">${escapeSvg(group)}</text>`
      )
      .join("");
    const title = row[profile.symbolColumn] || row[profile.idColumn] || "目标对象";
    return `
      <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="目标对象表达量柱状图">
        <rect width="${width}" height="${height}" fill="#ffffff" />
        ${legend}
        <text x="${margin.left}" y="${margin.top - 8}" font-size="13" font-weight="700" fill="#202124">${escapeSvg(truncate(title, 60))}</text>
        <line x1="${margin.left}" x2="${margin.left + plotW}" y1="${yScale(0)}" y2="${yScale(0)}" stroke="#475569" />
        <line x1="${margin.left}" x2="${margin.left}" y1="${margin.top}" y2="${margin.top + plotH}" stroke="#475569" />
        ${bars}
        <text x="18" y="${margin.top + plotH / 2}" transform="rotate(-90 18 ${margin.top + plotH / 2})" text-anchor="middle" font-size="13" fill="#202124">表达/定量值</text>
      </svg>
    `;
  }

  function buildSampleGroupMap(project) {
    const map = new Map();
    const metadata = project.datasets.find((dataset) => dataset.type === "metadata");
    if (!metadata) return map;
    const sampleColumn = metadata.profile.sampleColumn || metadata.columns[0];
    const groupColumn = metadata.profile.groupColumn;
    if (!groupColumn) return map;
    metadata.rows.forEach((row) => {
      if (row[sampleColumn]) map.set(row[sampleColumn], row[groupColumn] || "未分组");
    });
    return map;
  }

  function renderMetadataVisual(dataset) {
    const profile = dataset.profile;
    const groupColumn = profile.groupColumn || dataset.columns[1] || dataset.columns[0];
    const counts = countBy(dataset.rows, groupColumn);
    return `
      <div class="chart-grid">
        <section class="chart-card">
          <h3>样本分组统计：${escapeHtml(groupColumn)}</h3>
          ${barCountSvg(counts, "样本数")}
        </section>
      </div>
    `;
  }

  function renderAnnotationVisual(dataset) {
    const categorical = dataset.columns.find((column) => numericRatio(dataset.rows, column) < 0.2) || dataset.columns[0];
    const counts = countBy(dataset.rows, categorical, 12);
    return `
      <div class="chart-grid">
        <section class="chart-card">
          <h3>分类统计：${escapeHtml(categorical)}</h3>
          ${barCountSvg(counts, "行数")}
        </section>
      </div>
    `;
  }

  function countBy(rows, column, limit = 20) {
    const counts = new Map();
    rows.forEach((row) => {
      const key = String(row[column] || "未填写").trim() || "未填写";
      counts.set(key, (counts.get(key) || 0) + 1);
    });
    return Array.from(counts.entries())
      .map(([label, value]) => ({ label, value }))
      .sort((a, b) => b.value - a.value)
      .slice(0, limit);
  }

  function barCountSvg(items, yLabel) {
    const width = 860;
    const height = 380;
    const margin = { top: 26, right: 20, bottom: 92, left: 66 };
    const plotW = width - margin.left - margin.right;
    const plotH = height - margin.top - margin.bottom;
    const maxValue = Math.max(...items.map((item) => item.value), 1);
    const barGap = 12;
    const barW = Math.max(18, (plotW - barGap * (items.length - 1)) / Math.max(items.length, 1));
    const bars = items
      .map((item, index) => {
        const x = margin.left + index * (barW + barGap);
        const h = (item.value / maxValue) * plotH;
        const y = margin.top + plotH - h;
        return `
          <rect x="${x}" y="${y}" width="${barW}" height="${h}" fill="${palette[index % palette.length]}" opacity="0.88" />
          <text x="${x + barW / 2}" y="${y - 6}" text-anchor="middle" font-size="12" fill="#202124">${item.value}</text>
          <text x="${x + barW / 2}" y="${height - 34}" transform="rotate(-45 ${x + barW / 2} ${height - 34})" text-anchor="end" font-size="11" fill="#202124">${escapeSvg(truncate(item.label, 18))}</text>
        `;
      })
      .join("");
    return `
      <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="分类柱状图">
        <rect width="${width}" height="${height}" fill="#ffffff" />
        <line x1="${margin.left}" x2="${margin.left + plotW}" y1="${margin.top + plotH}" y2="${margin.top + plotH}" stroke="#475569" />
        <line x1="${margin.left}" x2="${margin.left}" y1="${margin.top}" y2="${margin.top + plotH}" stroke="#475569" />
        ${bars}
        <text x="18" y="${margin.top + plotH / 2}" transform="rotate(-90 18 ${margin.top + plotH / 2})" text-anchor="middle" font-size="13" fill="#202124">${escapeSvg(yLabel)}</text>
      </svg>
    `;
  }

  function variance(values) {
    const finite = values.filter(Number.isFinite);
    if (finite.length < 2) return 0;
    const mean = finite.reduce((sum, value) => sum + value, 0) / finite.length;
    return finite.reduce((sum, value) => sum + (value - mean) ** 2, 0) / (finite.length - 1);
  }

  function heatColor(ratio) {
    const clamped = Math.max(0, Math.min(1, ratio));
    if (clamped < 0.5) return mixColor("#2563eb", "#f8fafc", clamped * 2);
    return mixColor("#f8fafc", "#be123c", (clamped - 0.5) * 2);
  }

  function mixColor(a, b, ratio) {
    const ca = hexToRgb(a);
    const cb = hexToRgb(b);
    const mixed = ca.map((value, index) => Math.round(value + (cb[index] - value) * ratio));
    return `rgb(${mixed[0]}, ${mixed[1]}, ${mixed[2]})`;
  }

  function hexToRgb(hex) {
    const value = hex.replace("#", "");
    return [0, 2, 4].map((start) => parseInt(value.slice(start, start + 2), 16));
  }

  function renderReportPreview() {
    const project = getActiveProject();
    if (!project) {
      el.reportPreview.classList.add("empty-state");
      el.reportPreview.innerHTML = "创建项目并导入数据后会生成预览。";
      return;
    }
    el.reportPreview.classList.remove("empty-state");
    el.reportPreview.innerHTML = reportBodyHtml(project, false);
  }

  function downloadReport() {
    const project = getActiveProject();
    if (!project) return;
    const html = `<!doctype html>
      <html lang="zh-CN">
        <head>
          <meta charset="utf-8" />
          <title>${escapeHtml(project.name)} - 分析报告</title>
          <style>
            body { font-family: Arial, "Microsoft YaHei", sans-serif; margin: 36px; color: #202124; line-height: 1.7; }
            h1, h2, h3 { line-height: 1.25; }
            table { border-collapse: collapse; width: 100%; margin: 12px 0 24px; font-size: 13px; }
            th, td { border: 1px solid #d9dfd9; padding: 8px; text-align: left; }
            th { background: #f1f5f3; }
            .muted { color: #66706a; }
          </style>
        </head>
        <body>
          <h1>${escapeHtml(project.name)}</h1>
          ${reportBodyHtml(project, true)}
        </body>
      </html>`;
    downloadBlob(html, `${safeFileName(project.name)}_analysis_report.html`, "text/html;charset=utf-8");
  }

  function reportBodyHtml(project, full) {
    const datasetRows = project.datasets
      .map(
        (dataset) =>
          `<tr><td>${escapeHtml(dataset.name)}</td><td>${omicsLabel(dataset.omicsType)}</td><td>${typeLabel(dataset.type)}</td><td>${dataset.rows.length}</td><td>${dataset.columns.length}</td><td>${formatDate(dataset.importedAt)}</td></tr>`
      )
      .join("");
    const shortlistItems = project.shortlist.length
      ? `<ul>${project.shortlist
          .map((item) => `<li><strong>${escapeHtml(item.label || item.id)}</strong> · ${escapeHtml(item.id)} · ${omicsLabel(item.omicsType)} · ${escapeHtml(item.datasetName)}</li>`)
          .join("")}</ul>`
      : `<p class="muted">暂无候选对象。</p>`;
    const notes = project.reportNotes ? `<p>${escapeHtml(project.reportNotes).replace(/\n/g, "<br>")}</p>` : `<p class="muted">暂无分析结论。</p>`;
    return `
      <h3>项目概况</h3>
      <p><strong>物种：</strong>${escapeHtml(project.organism || "未填写")}<br>
      <strong>研究说明：</strong>${escapeHtml(project.description || "未填写")}<br>
      <strong>更新时间：</strong>${formatDate(project.updatedAt)}</p>

      <h3>数据集概览</h3>
      ${
        project.datasets.length
          ? `<table>
              <thead><tr><th>名称</th><th>组学</th><th>类型</th><th>行数</th><th>列数</th><th>导入时间</th></tr></thead>
              <tbody>${datasetRows}</tbody>
            </table>`
          : `<p class="muted">暂无数据集。</p>`
      }

      <h3>候选对象</h3>
      ${shortlistItems}

      <h3>分析记录</h3>
      ${notes}

      ${full ? `<p class="muted">报告由课题组多组学分析平台第一阶段工作台导出。</p>` : ""}
    `;
  }

  async function copySummary() {
    const project = getActiveProject();
    if (!project) return;
    const summary = [
      `项目：${project.name}`,
      `物种：${project.organism || "未填写"}`,
      `数据集：${project.datasets.length}`,
      `样本：${project.samples.length}`,
      `候选对象：${project.shortlist.map((item) => item.label || item.id).join(", ") || "暂无"}`,
      `结论：${project.reportNotes || "暂无"}`,
    ].join("\n");
    try {
      await navigator.clipboard.writeText(summary);
      toast("摘要已复制。");
    } catch (error) {
      toast("当前浏览器不允许直接复制，可导出 HTML 报告。");
    }
  }

  function exportActiveProject() {
    const project = getActiveProject();
    if (!project) return;
    const json = JSON.stringify(project, null, 2);
    downloadBlob(json, `${safeFileName(project.name)}.json`, "application/json;charset=utf-8");
  }

  async function importProjectJson(event) {
    const file = event.target.files[0];
    if (!file) return;
    try {
      const text = await readTextFile(file);
      const project = JSON.parse(text);
      validateProject(project);
      project.id = createId("project");
      project.importedAt = new Date().toISOString();
      touchProject(project);
      state.projects.unshift(project);
      state.activeProjectId = project.id;
      selectedDatasetId = project.datasets[0] ? project.datasets[0].id : null;
      saveState();
      toast("项目 JSON 已导入。");
      render();
    } catch (error) {
      toast(`导入失败：${error.message}`);
    } finally {
      event.target.value = "";
    }
  }

  function deleteActiveProject() {
    const project = getActiveProject();
    if (!project) return;
    const ok = window.confirm(`删除项目“${project.name}”？该操作只会清除当前浏览器中的本地数据。`);
    if (!ok) return;
    state.projects = state.projects.filter((item) => item.id !== project.id);
    state.activeProjectId = state.projects[0] ? state.projects[0].id : null;
    const nextProject = getActiveProject();
    selectedDatasetId = nextProject && nextProject.datasets[0] ? nextProject.datasets[0].id : null;
    searchHits = [];
    saveState();
    toast("项目已删除。");
    render();
  }

  function validateProject(project) {
    if (!project || typeof project !== "object" || !project.name || !Array.isArray(project.datasets)) {
      throw new Error("JSON 不是有效项目文件");
    }
    project.samples = Array.isArray(project.samples) ? project.samples : [];
    project.shortlist = Array.isArray(project.shortlist) ? project.shortlist : [];
    project.reportNotes = project.reportNotes || "";
    project.datasets = project.datasets.map((dataset) => ({
      ...dataset,
      id: dataset.id || createId("dataset"),
      columns: Array.isArray(dataset.columns) ? dataset.columns : [],
      rows: Array.isArray(dataset.rows) ? dataset.rows : [],
      profile: dataset.profile || detectProfile(dataset.type, dataset.columns || [], dataset.rows || []),
    }));
  }

  function seedDemoProject() {
    const expression = parseDelimited(DEMO_EXPRESSION);
    const diff = parseDelimited(DEMO_DIFFERENTIAL);
    const metadata = parseDelimited(DEMO_METADATA);
    const project = {
      id: createId("project"),
      name: "示例项目：干旱胁迫多组学",
      organism: "Oryza sativa",
      description: "用于演示项目管理、表达矩阵、差异结果、检索、可视化和报告导出。",
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
      samples: metadata.rows,
      datasets: [
        createDataset({
          name: "RNA_expression_matrix",
          omicsType: "transcriptome",
          dataType: "expression",
          sourceFile: "demo_expression.tsv",
          columns: expression.columns,
          rows: expression.rows,
          delimiter: expression.delimiter,
        }),
        createDataset({
          name: "DEG_drought_vs_control",
          omicsType: "transcriptome",
          dataType: "differential",
          sourceFile: "demo_differential.tsv",
          columns: diff.columns,
          rows: diff.rows,
          delimiter: diff.delimiter,
        }),
        createDataset({
          name: "sample_metadata",
          omicsType: "custom",
          dataType: "metadata",
          sourceFile: "demo_metadata.tsv",
          columns: metadata.columns,
          rows: metadata.rows,
          delimiter: metadata.delimiter,
        }),
      ],
      shortlist: [],
      reportNotes: "示例记录：OsDREB2A 与 OsP5CS1 在干旱处理下上调，可作为后续 qPCR 与代谢通路联动分析候选对象。",
    };
    state.projects.unshift(project);
    state.activeProjectId = project.id;
    selectedDatasetId = project.datasets[0].id;
    saveState();
    toast("示例项目已载入。");
    render();
  }

  function activateTab(tabName) {
    el.tabs.forEach((tab) => tab.classList.toggle("active", tab.dataset.tab === tabName));
    el.tabPanels.forEach((panel) => panel.classList.toggle("active", panel.id === `tab-${tabName}`));
  }

  function downloadBlob(content, filename, type) {
    const blob = new Blob([content], { type });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  function toast(message) {
    el.toast.textContent = message;
    el.toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.toast.classList.remove("show"), 2600);
  }

  function safeFileName(name) {
    return String(name || "bioinfo_project")
      .replace(/[\\/:*?"<>|]+/g, "_")
      .replace(/\s+/g, "_")
      .slice(0, 80);
  }

  function formatDate(value) {
    if (!value) return "未知";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "未知";
    return date.toLocaleString("zh-CN", { hour12: false });
  }

  function omicsLabel(value) {
    return (
      {
        transcriptome: "转录组",
        metabolome: "代谢组",
        proteome: "蛋白组",
        genome: "基因组",
        custom: "其他",
      }[value] || value
    );
  }

  function typeLabel(value) {
    return (
      {
        expression: "表达/定量矩阵",
        differential: "差异结果",
        metadata: "样本信息",
        annotation: "注释/通用表格",
      }[value] || value
    );
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  function escapeAttr(value) {
    return escapeHtml(value).replace(/`/g, "&#096;");
  }

  function escapeSvg(value) {
    return escapeHtml(value);
  }

  function truncate(value, length) {
    const text = String(value ?? "");
    return text.length > length ? `${text.slice(0, length - 1)}...` : text;
  }

  const DEMO_METADATA = `sample\tgroup\tbatch
CK_1\tControl\tB1
CK_2\tControl\tB1
CK_3\tControl\tB2
DR_1\tDrought\tB1
DR_2\tDrought\tB2
DR_3\tDrought\tB2`;

  const DEMO_EXPRESSION = `gene_id\tsymbol\tCK_1\tCK_2\tCK_3\tDR_1\tDR_2\tDR_3
LOC_Os01g07120\tOsDREB2A\t12.4\t11.8\t13.1\t38.5\t41.2\t39.6
LOC_Os05g38150\tOsP5CS1\t8.2\t7.9\t8.5\t24.2\t27.1\t26.3
LOC_Os03g12340\tOsNAC6\t18.2\t17.5\t18.7\t31.4\t34.9\t33.8
LOC_Os02g43330\tOsbZIP23\t21.1\t20.9\t22.0\t35.2\t36.8\t37.4
LOC_Os06g06050\tOsSWEET13\t42.2\t44.1\t43.5\t39.1\t38.8\t40.2
LOC_Os04g59420\tOsAPX2\t6.2\t6.5\t6.8\t18.6\t20.1\t19.7
LOC_Os07g48830\tOsGSTU4\t14.0\t13.8\t14.5\t25.4\t28.2\t27.5
LOC_Os11g26790\tOsLEA3\t4.1\t4.4\t4.0\t17.2\t16.9\t18.4
LOC_Os08g39830\tOsCYP707A5\t32.1\t31.4\t33.8\t22.2\t21.7\t23.0
LOC_Os09g24440\tOsPP2C51\t55.2\t57.0\t54.6\t49.8\t48.5\t50.2
LOC_Os01g52050\tOsRAB16A\t5.5\t5.1\t5.7\t29.6\t31.8\t30.2
LOC_Os10g25100\tOsHKT1;5\t19.1\t20.3\t18.9\t16.2\t15.8\t16.7`;

  const DEMO_DIFFERENTIAL = `gene_id\tsymbol\tlog2FC\tpvalue\tpadj\tannotation
LOC_Os01g07120\tOsDREB2A\t1.68\t0.000002\t0.00008\tDrought-responsive transcription factor
LOC_Os05g38150\tOsP5CS1\t1.66\t0.00001\t0.0002\tProline biosynthesis enzyme
LOC_Os03g12340\tOsNAC6\t0.86\t0.0008\t0.008\tNAC transcription factor
LOC_Os02g43330\tOsbZIP23\t0.75\t0.001\t0.011\tABA signaling transcription factor
LOC_Os06g06050\tOsSWEET13\t-0.13\t0.18\t0.42\tSugar transporter
LOC_Os04g59420\tOsAPX2\t1.55\t0.00004\t0.0006\tAscorbate peroxidase
LOC_Os07g48830\tOsGSTU4\t0.95\t0.0005\t0.006\tGlutathione S-transferase
LOC_Os11g26790\tOsLEA3\t2.11\t0.000001\t0.00004\tLate embryogenesis abundant protein
LOC_Os08g39830\tOsCYP707A5\t-0.52\t0.004\t0.036\tABA catabolism enzyme
LOC_Os09g24440\tOsPP2C51\t-0.16\t0.09\t0.23\tProtein phosphatase 2C
LOC_Os01g52050\tOsRAB16A\t2.45\t0.0000004\t0.00002\tABA-inducible protein
LOC_Os10g25100\tOsHKT1;5\t-0.25\t0.03\t0.11\tSodium transporter`;
})();
