/* Local-only presentation; scientific strings are always DOM text nodes. */
"use strict";
window.PFC = (() => {
  let mode = "bilingual";
  const bindings = new Map();
  const pairs = {
    "出版社网页预览":"Publisher web preview",
    "出版社完整尺寸图件":"Publisher full-size figure",
    "仅保留官方链接":"Official links only",
    "PDF裁图":"PDF crop",
    "原始归档文件":"Original archived file",
    "未改动的网页预览文件":"Unchanged web preview file",
    "归档类型":"Archived rendition type",
    "出版社图件页面":"Publisher figure page",
    "图注来源状态":"Caption source status",
    "未获取原因":"Acquisition failure reason",
    "当前HTML仅有图题":"Only a figure title is available in this HTML",
    "已取得当前HTML完整图注":"Full caption obtained from this HTML",
    "出版社图件页面 ↗":"Publisher figure page ↗",
    "官方完整图片链接 ↗":"Official full-size image link ↗",
    "官方网页预览链接 ↗":"Official web preview link ↗",
    "缺少保存许可，保留官方链接":"No saving permission established; official link retained",
    "图件署名或第三方权限需核查":"Credit line or third-party rights need review",
    "完整图注不可用，图级权限未确认":"Full caption unavailable; figure rights unconfirmed",
    "站点robots禁止自动访问":"Automated access disallowed by robots",
    "站点robots暂不可用":"Robots currently unavailable",
    "页面未明确提供完整图片资源":"No explicit full-size resource in the page",
    "登录或外部重定向已停止":"Login or external redirect stopped",
    "访问验证页面，已停止":"Access challenge detected; stopped",
    "图片尺寸超过处理上限":"Image exceeds the processing pixel limit",
    "图片访问或解析失败":"Image access or parsing failed",
    "私有离线图库":"Private offline gallery","搜索论文或图件":"Search papers or figures",
    "标题、DOI、作者、图号或图注":"Title, DOI, author, figure label or caption",
    "筛选图库":"Filter gallery","清空筛选":"Reset filters","选择筛选结果":"Select filtered results",
    "清除已选":"Clear selection","关闭":"Close","全部":"All",
    "图件类别":"Figure category","获取状态":"Acquisition status","出版版本":"Publication version",
    "许可状态":"Rights status","图件来源":"Figure source","期刊":"Journal","年份":"Year",
    "正文图":"Main figures","已核实文件":"Verified file","已发现 · 未获取":"Detected, not accessible",
    "待核查":"Needs review","来源中未发现":"Not found in source","已核查 · 未提供":"Confirmed not provided",
    "部分获取":"Partially acquired","缺失":"Missing","正式出版版":"Published version",
    "作者稿":"Author manuscript","已评审预印本":"Reviewed preprint","网页版本":"Web-only edition",
    "印刷版本":"Print-only edition","已匹配":"Matched","不完整":"Incomplete",
    "需复核":"Needs review","未核查":"Not checked","权限未知":"Rights unknown",
    "权限已记录":"Rights recorded","unknown":"Unknown","检索":"Search","下载":"Download",
    "本地保存":"Local storage","科研分析":"Research analysis","内部展示":"Internal display",
    "公开分享":"Public sharing","再发表":"Republication","论文":"Papers","图件":"Figures",
    "已核实素材":"Verified assets","待复核":"Needs review","来源":"Source","原始文件名":"Original filename",
    "原始格式":"Original format","宽 × 高":"Width × height","PDF 页码":"PDF page",
    "Office 幻灯片或文件定位":"Office slide or locator","提取方式":"Acquisition method",
    "原始附件":"Original attachment","附件 SHA-256":"Attachment SHA-256","附件许可":"Attachment license",
    "论文许可":"Article license","图件级许可":"Figure-level license","第三方署名":"Credit line",
    "第三方版权":"Third-party copyright","独立出版版核查":"Independent publication audit",
    "图件获取":"Figure acquisition","完整图注":"Full caption","A–G 使用权限":"A–G usage permissions",
    "原始文件":"Original file","generated_preview · 派生预览":"generated_preview · Derived preview",
    "generated_preview · 派生缩略图":"generated_preview · Derived thumbnail",
    "权限未知 · 仅本地研究预览":"Rights unknown · Local research preview",
    "下载未改动的本地原文件":"Download unchanged local original",
    "打开原论文 ↗":"Open original paper ↗","原论文 ↗":"Original paper ↗",
    "选择整篇论文":"Select all figures in paper","选择":"Select","版次已核实":"Revision identified",
    "版次待核实":"Revision needs review","出版版核查":"Publication audit","版次":"Revision",
    "采集记录":"Acquisition log","独立证据":"Independent evidence","证据 ↗":"Evidence ↗",
    "预览不可用":"Preview unavailable","预览不可用 · 查看图件详情":"Preview unavailable · View figure details",
    "图号或图件身份待核查":"Figure label or identity needs review",
    "没有符合条件的图件或论文。":"No matching figures or papers.",
    "原始语言":"Source language","原文":"Original","中文译文":"Chinese translation",
    "英文译文":"English translation","机器翻译":"Machine translated","人工已审核":"Human reviewed",
    "待翻译":"Translation pending","翻译失败":"Translation failed","不适用":"Not applicable",
    "摘要":"Abstract","语言":"Language","保持原文显示":"Showing the unchanged source",
    "source_original":"Source original","machine_translated":"Machine translated",
    "human_reviewed":"Human reviewed","pending":"Pending","failed":"Failed","not_applicable":"Not applicable",
    "allowed":"Allowed","restricted":"Restricted","prohibited":"Prohibited"
  };
  const zhStatuses={source_original:"原文",machine_translated:"机器翻译",human_reviewed:"人工已审核",
    pending:"待翻译",failed:"翻译失败",not_applicable:"不适用"};
  function english(text) {
    const s=String(text);
    if (Object.hasOwn(pairs,s)) return pairs[s];
    let m;
    if ((m=s.match(/^(\d+) 个论文版本 · (\d+) \/ (\d+) 张图$/))) return m[1]+" paper versions · "+m[2]+" / "+m[3]+" figures";
    if ((m=s.match(/^导出选择清单 \((\d+)\)$/))) return "Export selection ("+m[1]+")";
    if ((m=s.match(/^缩放 (\d+)%$/))) return "Zoom "+m[1]+"%";
    if ((m=s.match(/^(\d+) 项$/))) return m[1]+" items";
    if ((m=s.match(/^有 (\d+) 项输入需要复核$/))) return m[1]+" inputs need review";
    if ((m=s.match(/^独立出版版核查 · (\d+) 条$/))) return "Independent publication audit · "+m[1]+" entries";
    if ((m=s.match(/^已登记面板 (.*)$/))) return "Recorded panels "+m[1];
    if (s.startsWith("生成于 ")) return "Generated "+s.slice(4);
    if (s.includes(" · ")) return s.split(" · ").map(english).join(" · ");
    if (s.startsWith("版次 ")) return "Revision "+s.slice(3);
    return s;
  }
  const zhAliases={"unknown":"未知","Graphical Abstract":"图形摘要","Extended Data":"扩展数据",
    "Supplementary Figures":"补充图","Supplementary":"补充材料","TOC Graphic":"目录图","Visual Abstract":"可视摘要",
    "allowed":"允许","restricted":"受限","prohibited":"禁止","pending":"待处理","failed":"失败"};
  function label(zh,en) {
    en=en===undefined?english(zh):en;
    zh=zhAliases[zh]||zh;
    return mode==="zh-CN"?zh:mode==="en"?en:zh===en?zh:zh+" / "+en;
  }
  function bind(textNode,zh,en) {
    const value=[String(zh),en===undefined?english(zh):String(en)];
    bindings.set(textNode,value);textNode.nodeValue=label(...value);
  }
  function text(element,value,en) {
    const child=document.createTextNode("");element.replaceChildren(child);bind(child,value,en);return element;
  }
  function scan() {
    document.querySelectorAll("[data-ui]").forEach(el=>{
      if(el.dataset.bound)return;
      const child=[...el.childNodes].find(n=>n.nodeType===Node.TEXT_NODE&&n.nodeValue.trim());
      if(child)bind(child,el.dataset.ui||child.nodeValue,el.dataset.en);
      el.dataset.bound="1";
    });
  }
  function setMode(value) {
    mode=["zh-CN","en","bilingual"].includes(value)?value:"bilingual";
    document.documentElement.lang=mode==="en"?"en":"zh-CN";
    document.documentElement.dataset.language=mode;
    for (const [node,words] of bindings) {
      if(node.isConnected)node.nodeValue=label(...words);else bindings.delete(node);
    }
    document.querySelectorAll("[data-ui-placeholder]").forEach(el=>{el.placeholder=label(el.dataset.uiPlaceholder);});
    const control=document.getElementById("language-mode");if(control)control.value=mode;
  }
  function search(record) {
    if(!record)return "";
    return [record.original_text,record.zh_text,record.en_text].filter(x=>typeof x==="string").join(" ");
  }
  function content(record,original,className="") {
    const compact=className.includes("title");
    const box=document.createElement(compact?"span":"div");box.className="bilingual-text "+className;
    record=record||{original_text:original||"",source_language:"und"};
    box.dataset.sourceLanguage=record.source_language||"und";
    const note=document.createElement("small");note.className="translation-source";
    text(note,"原始语言","Source language");note.append(document.createTextNode(" · "+(record.source_language||"und")));box.append(note);
    for(const [lang,key] of [["zh-CN","zh"],["en","en"]]) {
      const section=document.createElement(compact?"span":"details");if(!compact)section.open=true;section.className="language-block";section.dataset.language=lang;section.lang=lang;
      const status=record[key+"_status"]||"pending";
      const summary=document.createElement(compact?"small":"summary");
      text(summary,(lang==="zh-CN"?"中文译文":"英文译文")+" · "+(zhStatuses[status]||status),
        (lang==="zh-CN"?"Chinese":"English")+" · "+(pairs[status]||status));
      const source=key==="en"&&record.source_language==="en"||key==="zh"&&record.source_language==="zh-CN";
      if(source)text(summary,(lang==="zh-CN"?"中文":"English")+" · 原文",(lang==="zh-CN"?"Chinese":"English")+" · Original");
      const p=document.createElement(compact?"span":"div");p.className="translated-text";
      p.textContent=record[key+"_text"]||record.original_text||original||"";
      if(!record[key+"_text"]&&record.original_text) {
        const pending=document.createElement("small");text(pending,"待翻译 · 保持原文显示","Translation pending · Showing unchanged source");section.append(pending);
      }
      section.prepend(summary);section.append(p);box.append(section);
    }
    return box;
  }
  function boot() {
    const control=document.getElementById("language-mode");
    if(control)control.addEventListener("change",()=>setMode(control.value));
    scan();setMode("bilingual");
  }
  function prune(){for(const [node] of bindings)if(!node.isConnected)bindings.delete(node);}
  return {text,bind,content,search,label,boot,setMode,english,prune};
})();
