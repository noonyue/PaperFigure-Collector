"use strict";
const data = JSON.parse(document.getElementById("gallery-data").textContent);
const byId = id => document.getElementById(id);
const categories = {
  graphical_abstract: "Graphical Abstract", toc_graphic: "TOC Graphic",
  visual_abstract: "Visual Abstract", main: "正文图", extended_data: "Extended Data",
  supplementary: "Supplementary Figures", unclassified: "未分类素材"
};
const states = {
  downloaded: "已核实文件", detected_not_accessible: "已发现 · 未获取",
  candidate_needs_review: "待核查", not_found_in_source: "来源中未发现",
  confirmed_not_provided: "已核查 · 未提供", unknown: "unknown",
  partial: "部分获取", missing: "缺失", published: "正式出版版",
  author_manuscript: "作者稿", reviewed_preprint: "已评审预印本",
  web_only: "网页版本", print_only: "印刷版本",
  matched: "已匹配", incomplete: "不完整", needs_review: "需复核", not_checked: "未核查"
};
const rightsLabels = {unknown: "权限未知", recorded: "权限已记录"};
const permissions = ["检索", "下载", "本地保存", "科研分析", "内部展示", "公开分享", "再发表"];
const selected = new Map();
const collection = byId("collection");
const detail = byId("detail");
const filters = {};
const figures = [];
const unknown = "unknown";
const display = value => (value === null || value === undefined || value === "" ||
  (Array.isArray(value) && !value.length)) ? unknown : Array.isArray(value) ?
  value.map(item => item && typeof item === "object" && !Array.isArray(item) ? display(item.name) : display(item)).join(" · ") :
  typeof value === "object" ? JSON.stringify(value) : String(value);
const lower = value => display(value).normalize("NFKC").toLowerCase();
const state = value => states[value] || display(value);

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) PFC.text(element, text);
  if (className) element.className = className;
  return element;
}
function scientificNode(tag, bilingual, original, className) {
  const element = document.createElement(tag);
  element.append(PFC.content(bilingual, original, className || ""));
  return element;
}
function button(label, handler, style) {
  const element = node("button", label, style);
  element.type = "button";
  element.addEventListener("click", handler);
  return element;
}
function link(text, href, className) {
  const element = node("a", text, className);
  element.href = href;
  element.rel = "noopener noreferrer";
  return element;
}
function badge(text, code) {
  const style = ["candidate_needs_review", "needs_review", "unknown", "missing", "incomplete"].includes(code)
    ? "badge warning" : code === "downloaded" || code === "matched" ? "badge positive" : "badge";
  return node("span", text, style);
}
function metaList(values) {
  const list = node("dl", undefined, "details");
  for (const [key, value] of values) list.append(node("dt", key), node("dd", display(value)));
  return list;
}
function sourceOf({asset, paper}) {
  return asset.record.acquisition_method || asset.record.source_version || paper.revision.source_id || unknown;
}
function facetedValue(value) {
  return value === null || value === undefined || value === "" ? unknown : String(value);
}

for (const paper of data.articles) {
  const parents = new Map(paper.figures.map(figure => [figure.record.figure_id, figure]));
  const rendered = new Set();
  for (const figure of paper.figures) {
    const record = figure.record;
    if (record.panel_id && parents.has(record.parent_figure_id)) continue;
    if (rendered.has(figure.presentation_key)) continue;
    rendered.add(figure.presentation_key);
    const children = paper.figures.filter(item => item.record.panel_id && item.record.parent_figure_id === record.figure_id);
    const peers = paper.figures.filter(item => item !== figure && item.presentation_key === figure.presentation_key);
    const all = [figure, ...children, ...peers];
    const assets = all.flatMap(part => part.assets.map(asset => ({asset, part, paper})));
    const sources = new Set(assets.map(item => sourceOf(item)));
    if (!sources.size) sources.add(paper.revision.source_id || unknown);
    const permissionStates = new Set(assets.map(({asset}) => asset.rights.permissions_unknown ? "unknown" : "recorded"));
    if (!permissionStates.size) permissionStates.add(figure.rights.permissions_unknown ? "unknown" : "recorded");
    figures.push({
      paper, figure, children, assets, sources, permissionStates,
      query: lower([paper.title, PFC.search(paper.bilingual && paper.bilingual.title), PFC.search(paper.bilingual && paper.bilingual.abstract), paper.revision.doi, paper.authors, paper.journal, paper.year,
        ...all.flatMap(f => [f.record.source_label, f.record.canonical_label, f.record.caption, PFC.search(f.bilingual && f.bilingual.title), PFC.search(f.bilingual && f.bilingual.caption)])]),
    });
  }
}

const facetValues = [
  ["category", "图件类别", Object.keys(categories), categories],
  ["status", "获取状态", ["downloaded", "detected_not_accessible", "candidate_needs_review", "not_found_in_source",
    "confirmed_not_provided", "unknown", "partial", "missing"], states],
  ["version", "出版版本", ["published", "author_manuscript", "reviewed_preprint", "unknown"], states],
  ["rights", "许可状态", ["unknown", "recorded"], rightsLabels],
  ["source", "图件来源", Array.from(new Set(figures.flatMap(f => [...f.sources]))).sort(), {}],
  ["journal", "期刊", Array.from(new Set(data.articles.map(a => facetedValue(a.journal)))).sort(), {}],
  ["year", "年份", Array.from(new Set(data.articles.map(a => facetedValue(a.year)))).sort().reverse(), {}],
];
for (const [key, label, values, labels] of facetValues) {
  const control = node("label", label);
  const select = node("select");
  select.id = "filter-" + key;
  const allOption = new Option("全部", ""); PFC.text(allOption, "全部"); select.append(allOption);
  for (const value of values) { const option = new Option(labels[value] || value, value); PFC.text(option, labels[value] || value); select.append(option); }
  control.append(select);
  byId("facets").append(control);
  filters[key] = select;
  select.addEventListener("change", render);
}
const stat = data.stats;
PFC.text(byId("build-time"), "生成于 " + new Date(data.generated_at).toLocaleString("zh-CN"));
for (const [label, value] of [
  ["论文", stat.papers], ["图件", stat.figures], ["Graphical Abstract", stat.categories.graphical_abstract],
  ["正文图", stat.categories.main], ["Extended Data", stat.categories.extended_data],
  ["Supplementary", stat.categories.supplementary], ["已核实素材", stat.downloaded],
  ["待复核", stat.review], ["权限未知", stat.unknown_rights]
]) {
  const el = node("div", undefined, "metric");
  el.append(node("b", value), node("span", label));
  byId("metrics").append(el);
}
if (data.errors.length) {
  const errors = node("details", undefined, "notice");
  errors.append(node("summary", "有 " + data.errors.length + " 项输入需要复核"));
  const list = node("ul");
  for (const issue of data.errors) { const entry=node("li",issue.input); entry.append(PFC.content(issue.bilingual,issue.error)); list.append(entry); }
  errors.append(list);
  byId("input-errors").append(errors);
}

function paperQuery(paper) {
  return lower([paper.title, PFC.search(paper.bilingual && paper.bilingual.title), PFC.search(paper.bilingual && paper.bilingual.abstract), paper.revision.doi, paper.authors, paper.journal, paper.year]);
}
function terms() {
  return byId("search").value.normalize("NFKC").toLowerCase().trim().split(/\s+/).filter(Boolean);
}
function same(key, value) {
  return !filters[key].value || filters[key].value === facetedValue(value);
}
function paperFilters(paper) {
  return same("journal", paper.journal) && same("year", paper.year) && same("version", paper.revision.version_kind);
}
function matches(entry, tokens) {
  const {paper, figure, sources, permissionStates} = entry;
  const desiredStatus = filters.status.value;
  const statuses = new Set([figure.status, figure.record.detection_status,
    ...entry.assets.map(({asset}) => asset.status)]);
  if (figure.record.category === "graphical_abstract") statuses.add(paper.ga_status);
  return paperFilters(paper) && same("category", figure.record.category) &&
    (!desiredStatus || statuses.has(desiredStatus) ||
      (desiredStatus === "candidate_needs_review" && figure.record.detection_status === "needs_review")) &&
    (!filters.rights.value || permissionStates.has(filters.rights.value)) &&
    (!filters.source.value || sources.has(filters.source.value)) &&
    tokens.every(token => entry.query.includes(token));
}

function syncSelection() {
  document.querySelectorAll("input[data-select-key]").forEach(control => {
    control.checked = selected.has(control.dataset.selectKey);
  });
  PFC.text(byId("export"), "导出选择清单 (" + selected.size + ")");
  byId("export").disabled = !selected.size;
  byId("clear-selection").disabled = !selected.size;
}
function choose(items) {
  for (const item of items) if (item.asset.verified) selected.set(item.asset.key, item);
  syncSelection();
}
function selectionControl(item) {
  const {asset} = item;
  if (!asset.verified) return node("span");
  const label = node("label", undefined, "pick");
  const control = node("input");
  control.type = "checkbox";
  control.dataset.selectKey = asset.key;
  control.addEventListener("change", () => {
    if (control.checked) selected.set(asset.key, item);
    else selected.delete(asset.key);
    syncSelection();
  });
  const pickText = document.createTextNode(""); PFC.bind(pickText, "选择"); label.append(control, pickText);
  return label;
}

function renditionLabel(file) {
  if (file.acquisition_method === "publisher_html_preview") return "出版社网页预览";
  if (file.acquisition_method === "publisher_html_full") return "出版社完整尺寸图件";
  if (file.acquisition_method === "publisher_html_link_only") return "仅保留官方链接";
  if (file.acquisition_method === "pdf_crop") return "PDF裁图 · pdf_crop";
  return "原始归档文件";
}
function officialLink(caption, value) {
  if (typeof value !== "string" || /[\\<>\u0000-\u0020]/.test(value)) return null;
  try {
    const url = new URL(value);
    if (url.protocol !== "https:" || url.username || url.password ||
        (url.port && url.port !== "443") ||
        !["www.nature.com", "nature.com", "link.springer.com", "link.springernature.com",
          "media.springernature.com", "static-content.springer.com"].includes(url.hostname)) return null;
    const result = link(caption, value, "button-link");
    result.target = "_blank";
    return result;
  } catch { return null; }
}
function htmlReason(code) {
  const reasons = {
    license_unknown_link_only: "缺少保存许可，保留官方链接",
    third_party_rights_need_review: "图件署名或第三方权限需核查",
    caption_not_available_rights_unreviewed: "完整图注不可用，图级权限未确认",
    robots_disallowed: "站点robots禁止自动访问",
    robots_unavailable: "站点robots暂不可用",
    full_resource_not_declared: "页面未明确提供完整图片资源",
    login_or_external_redirect: "登录或外部重定向已停止",
    challenge_page: "访问验证页面，已停止",
    image_pixel_limit: "图片尺寸超过处理上限"
  };
  return code ? (reasons[code] || "图片访问或解析失败") + " · " + code : null;
}
function showDetail(item, paper, fallback) {
  const {asset, part} = item || {asset: null, part: fallback};
  const figure = part.record;
  const rights = asset ? asset.rights : part.rights;
  const file = asset ? asset.record : {};
  const prov = file.provenance || {};
  const attachment = part.attachment || {};
  PFC.text(byId("detail-title"), display(figure.source_label || categories[figure.category]));
  const media = byId("detail-media");
  media.replaceChildren();
  if (asset && asset.preview) {
    const container = node("div", undefined, "zoom-stage");
    const img = node("img");
    img.src = asset.enlarge;
    img.alt = figure.source_label || categories[figure.category];
    const zoom = node("input");
    zoom.type = "range";
    zoom.min = "100";
    zoom.max = "300";
    zoom.step = "25";
    zoom.value = "100";
    const label = node("label", "缩放 100%");
    label.className = "zoom-label";
    const labelText = label.firstChild;
    label.append(zoom);
    zoom.addEventListener("input", () => {
      PFC.bind(labelText, "缩放 " + zoom.value + "%");
      img.style.width = zoom.value + "%";
    });
    container.append(img);
    media.append(label, container,
      node("small", asset.enlarge === asset.original ?
        (file.acquisition_method === "publisher_html_preview" ? "未改动的网页预览文件" : renditionLabel(file)) :
        "generated_preview · 派生预览"));
  } else {
    media.append(node("p", "预览不可用 · " + display(asset && asset.reason), "notice"));
  }
  const details = byId("detail-meta");
  details.replaceChildren(node("h3", "完整图注"), PFC.content(part.bilingual && part.bilingual.caption, figure.caption, "caption full"));
  if (rights.permissions_unknown) details.append(badge("权限未知 · 仅本地研究预览", "unknown"));
  details.append(metaList([
    ["归档类型", renditionLabel(file)],
    ["出版社图件页面", prov.page_url || figure.evidence_url],
    ["图注来源状态", file.acquisition_method && file.acquisition_method.startsWith("publisher_html") ? (prov.caption_status === "title_only" ? "当前HTML仅有图题" : "已取得当前HTML完整图注") : null],
    ["未获取原因", htmlReason(prov.reason_code)],
    ["来源", file.source_url || figure.evidence_url || paper.revision.source_url],
    ["原始文件名", asset && asset.name], ["原始格式", file.format || (asset && asset.detected_format)],
    ["宽 × 高", file.width != null && file.height != null ? file.width + " × " + file.height + " " + display(file.dimension_unit) : null],
    ["DPI", file.dpi], ["SHA-256", file.sha256], ["DOI", paper.revision.doi], ["期刊", paper.journal],
    ["出版版本", paper.revision.revision_id + " · " + state(paper.revision.version_kind)],
    ["PDF 页码", prov.page], ["Office 幻灯片或文件定位", prov.locator || file.source_reference || figure.source_locator],
    ["提取方式", file.acquisition_method], ["原始附件", attachment.original_filename],
    ["附件 SHA-256", attachment.sha256 || prov.attachment_sha256], ["附件许可", attachment.license_ref],
    ["论文许可", rights.article_license], ["图件级许可", rights.asset_license],
    ["第三方署名", rights.credit_line || figure.attribution], ["第三方版权", rights.third_party],
    ["独立出版版核查", part.audit_status],
    ["图件获取", asset ? asset.status : part.status],
  ]));
  if (asset && asset.original) {
    const download = link("下载未改动的本地原文件", asset.original, "button-link");
    download.download = asset.original.endsWith(".bin") ? "original-" + (file.sha256 || "asset") + ".bin" :
      (asset.name || "original-" + file.sha256);
    details.append(download);
  }
  const official = [
    ["出版社图件页面 ↗", prov.page_url || figure.evidence_url],
    ...((Array.isArray(prov.full_resource_urls) ? prov.full_resource_urls : []).map(url => ["官方完整图片链接 ↗", url])),
    ...((Array.isArray(prov.preview_resource_urls) ? prov.preview_resource_urls : []).map(url => ["官方网页预览链接 ↗", url]))
  ];
  const shownLinks = new Set();
  for (const [label, url] of official) {
    if (shownLinks.has(url)) continue;
    const control = officialLink(label, url);
    if (control) { details.append(control); shownLinks.add(url); }
  }
  if (paper.doi_url) details.append(link("打开原论文 ↗", paper.doi_url, "button-link"));
  for (const finding of part.findings || []) {
    details.append(node("p", "独立证据 · " + display(finding.original_status) + " · " +
      display(finding.locator) + " · " + display(finding.evidence_url)));
  }
  details.append(node("h3", "A–G 使用权限"), metaList(permissions.map((label, i) => {
    const key = "ABCDEFG"[i];
    return [key + " · " + label, rights.permissions[key]];
  })));
  detail.showModal();
}

function figureCard(entry) {
  const {figure, paper, assets, children} = entry;
  const record = figure.record;
  const card = node("article", undefined, "figure-card");
  card.dataset.category = record.category;
  const heading = node("div", undefined, "figure-heading");
  heading.append(node("h4", record.source_label || categories[record.category]), badge(state(figure.status), figure.status));
  if (figure.audit_status !== "not_checked") heading.append(badge(state(figure.audit_status), figure.audit_status));
  if (figure.record.detection_status === "needs_review") heading.append(badge("图号或图件身份待核查", "needs_review"));
  card.append(heading);
  const view = assets.find(({asset}) => asset.preview);
  const hero = button(undefined, () => showDetail(view || assets[0], paper, figure), "figure-image");
  if (view) {
    const img = node("img");
    img.src = view.asset.preview;
    img.alt = record.source_label || categories[record.category];
    img.loading = "lazy";
    hero.append(img);
  } else {
    hero.append(node("span", "预览不可用 · 查看图件详情"));
  }
  card.append(hero);
  if (view) card.append(node("small", "generated_preview · 派生缩略图", "preview-label"));
  if (view) card.append(badge(renditionLabel(view.asset.record), "unknown"));
  if (record.caption_source === "publisher_html_title_only")
    card.append(node("p", "当前HTML仅有图题", "notice"));

  card.append(PFC.content(figure.bilingual && figure.bilingual.caption, record.caption, "caption brief"));
  if (children.length) card.append(node("p", "已登记面板 " + children.map(c => c.record.panel_id).join(" · "), "panel-note"));
  if (assets.length) {
    const list = node("ul", undefined, "renditions");
    for (const item of assets) {
      const li = node("li");
      const asset = item.asset;
      const label = display(asset.record.format || asset.detected_format) +
        (asset.record.edition === "unspecified" ? "" : " · " + state(asset.record.edition));
      li.append(button(label + (item.part.record.panel_id ? " · 面板 " + item.part.record.panel_id : ""),
        () => showDetail(item, paper, figure), "text-button"), badge(state(asset.status), asset.status));
      if (asset.rights.permissions_unknown) li.append(badge("权限未知", "unknown"));
      li.append(selectionControl(item));
      list.append(li);
    }
    card.append(list);
  }
  return card;
}

function paperCard(paper, entries, includeGA, includeAudit) {
  const card = node("section", undefined, "paper");
  card.dataset.revision = paper.revision.revision_id;
  const header = node("header", undefined, "paper-head");
  const meta = node("div");
  const eyebrow = node("div", undefined, "paper-tags");
  eyebrow.append(badge(state(paper.revision.version_kind), paper.revision.version_kind),
    badge(paper.revision.version_verified ? "版次已核实" : "版次待核实", paper.revision.version_verified ? "matched" : "needs_review"),
    badge("出版版核查 · " + state(paper.audit_status), paper.audit_status));
  meta.append(eyebrow, scientificNode("h2", paper.bilingual && paper.bilingual.title, paper.title || paper.revision.doi, "paper-title"),
    node("p", [display(paper.authors), display(paper.journal), display(paper.year)].join(" / "), "paper-byline"),
    node("p", "DOI " + display(paper.revision.doi) + " · PMID " + display(paper.revision.pmid) +
      " · PMCID " + display(paper.revision.pmcid), "paper-id"),
    node("p", "版次 " + display(paper.revision.revision_id) + " · 论文许可 " + display(paper.article_license), "paper-id"));
  const actions = node("div", undefined, "paper-actions");
  if (paper.doi_url) actions.append(link("原论文 ↗", paper.doi_url, "button-link"));
  actions.append(button("选择整篇论文", () => choose(figures.filter(e => e.paper === paper).flatMap(e => e.assets))));
  header.append(meta, actions);
  card.append(header);
  if (paper.abstract) {
    const abstract = node("details", undefined, "article-abstract");
    abstract.append(node("summary", "摘要"), PFC.content(paper.bilingual && paper.bilingual.abstract, paper.abstract));
    card.append(abstract);
  }
  if (paper.collection_reason) card.append(PFC.content(paper.bilingual && paper.bilingual.collection_reason, paper.collection_reason, "notice"));

  for (const [key, label] of Object.entries(categories)) {
    const group = entries.filter(entry => entry.figure.record.category === key);
    if (!group.length && !(includeGA && key === "graphical_abstract")) continue;
    const section = node("section", undefined, key === "graphical_abstract" ? "category ga" : "category");
    const heading = node("div", undefined, "category-head");
    heading.append(node("h3", label), node("span", group.length + " 项"));
    if (key === "graphical_abstract") heading.append(badge(state(paper.ga_status), paper.ga_status));
    section.append(heading);
    if (key === "graphical_abstract" && !group.length)
      section.append(PFC.content(paper.bilingual && paper.bilingual.graphical_abstract_description, paper.ga_reason || state(paper.ga_status), "empty-abstract"));
    if (group.length) {
      const grid = node("div", undefined, "figure-grid");
      for (const entry of group) grid.append(figureCard(entry));
      section.append(grid);
    }
    card.append(section);
  }
  if (includeAudit && paper.findings.length) {
    const audit = node("details", undefined, "audit");
    audit.append(node("summary", "独立出版版核查 · " + paper.findings.length + " 条"));
    for (const finding of paper.findings) {
      const row = node("div", undefined, "audit-row");
      row.append(badge(state(finding.status), finding.status),
        node("span", [display(finding.label), display(finding.original_status), display(finding.locator)].join(" · ")));
      if (finding.evidence_url) row.append(link("证据 ↗", finding.evidence_url));
      audit.append(row);
    }
    card.append(audit);
  }
  return card;
}

let current = [];
function render() {
  const tokens = terms();
  current = figures.filter(entry => matches(entry, tokens)).map(entry => {
    const assets = entry.assets.filter(item =>
      (!filters.source.value || filters.source.value === sourceOf(item)) &&
      (!filters.rights.value || filters.rights.value === (item.asset.rights.permissions_unknown ? "unknown" : "recorded")) &&
      (!filters.status.value || filters.status.value === item.asset.status ||
        filters.status.value === entry.figure.status ||
        (filters.status.value === "candidate_needs_review" && entry.figure.record.detection_status === "needs_review")));
    return {...entry, assets};
  }).filter(entry => {
    const needsAsset = filters.source.value || filters.rights.value;
    return !needsAsset || entry.assets.length || !entry.figure.assets.length && !entry.children.some(c => c.assets.length);
  });
  const lookup = new Map();
  for (const entry of current) {
    if (!lookup.has(entry.paper)) lookup.set(entry.paper, []);
    lookup.get(entry.paper).push(entry);
  }
  const activeFigureFilters = ["category", "source", "status", "rights"].some(key => filters[key].value);
  const parts = [];
  for (const paper of data.articles) {
    const list = lookup.get(paper) || [];
    const titleMatch = tokens.every(token => paperQuery(paper).includes(token));
    const showGA = titleMatch && paperFilters(paper) && same("category", "graphical_abstract") &&
      same("status", paper.ga_status) && !filters.source.value && !filters.rights.value;
    if (list.length || showGA || (!activeFigureFilters && titleMatch && paperFilters(paper))) {
      parts.push(paperCard(paper, list, showGA, !activeFigureFilters));
    }
  }
  collection.replaceChildren(...parts);
  PFC.prune();
  if (!parts.length) collection.append(node("div", "没有符合条件的图件或论文。", "empty"));
  PFC.text(byId("results"), parts.length + " 个论文版本 · " + current.length + " / " + figures.length + " 张图");
  byId("select-filtered").disabled = !current.some(entry => entry.assets.some(({asset}) => asset.verified));
  syncSelection();
}
let timer;
byId("search").addEventListener("input", () => {
  clearTimeout(timer);
  timer = setTimeout(render, 120);
});
byId("reset").addEventListener("click", () => {
  byId("search").value = "";
  for (const control of Object.values(filters)) control.value = "";
  render();
  byId("search").focus();
});
byId("select-filtered").addEventListener("click", () => choose(current.flatMap(entry => entry.assets)));
byId("clear-selection").addEventListener("click", () => { selected.clear(); syncSelection(); });
byId("close").addEventListener("click", () => detail.close());
byId("export").addEventListener("click", () => {
  const now = new Date().toISOString();
  const items = [...selected.values()].map(({asset, part, paper}) => ({
    figure_id: part.record.figure_id, asset_id: asset.record.asset_id, revision_id: paper.revision.revision_id,
    doi: paper.revision.doi, file_path: asset.original, sha256: asset.record.sha256,
    source_license: (part.attachment ? part.attachment.license_ref : asset.rights.article_license) || null,
    asset_license: asset.rights.asset_license || null, rights_status: asset.rights.permissions,
    export_selection_time: now,
  }));
  const manifest = {schema_version: "1.0", export_selection_time: now, items};
  const href = URL.createObjectURL(new Blob([JSON.stringify(manifest, null, 2) + "\n"], {type: "application/json"}));
  const download = link("selection.json", href);
  download.download = "selection.json";
  download.click();
  setTimeout(() => URL.revokeObjectURL(href), 1000);
});
document.querySelector("h1").replaceChildren(PFC.content(data.bilingual && data.bilingual.title, data.title, "topic-title"));
for (const id of ["reset","select-filtered","clear-selection","export","close"]) {
  const element=byId(id); if(element)element.dataset.ui=element.textContent;
}
document.querySelector(".mast-inner span").dataset.ui="私有离线图库";
const searchLabel=document.querySelector('label[for="search"]');searchLabel.dataset.ui="搜索论文或图件";
byId("search").dataset.uiPlaceholder="标题、DOI、作者、图号或图注";
PFC.boot();
render();
