# PaperFigure-Collector v0.4 · Codex 文献图库助手

使用 `$paper-figure-collector` 提取指定图件、生成图注和来源 CSV，或按主题检索并建立中英双语离线图库。保留 v0.3 归档与出版版本核对命令。下载受来源授权限制，已保存的图件与缺口分开记录。

## 在其他设备安装

准备 Git 和 Python 3.10 或更高版本。推荐 Python 3.12 或 3.13。技能目录名为 `paper-figure-collector`。下面的命令用于首次安装。已有同名技能时先核对来源，保留本地修改和虚拟环境。若为本仓库的干净 Git 克隆，可在原目录执行 `git pull --ff-only`，再用原虚拟环境更新依赖。

### Windows PowerShell

~~~powershell
$base = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$root = Join-Path $base 'skills\paper-figure-collector'
if (Test-Path -LiteralPath $root) { throw "已有同名目录，请先核对本地修改。$root" }
git clone https://github.com/noonyue/PaperFigure-Collector.git $root
if ($LASTEXITCODE) { throw '克隆失败' }
Set-Location -LiteralPath $root
python -m venv .venv-pfc
$py = Join-Path $root '.venv-pfc\Scripts\python.exe'
& $py -m pip install -r requirements-codex.txt
if ($LASTEXITCODE) { throw '安装依赖失败' }
if (-not (Test-Path -LiteralPath "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe")) {
    & $py -m playwright install chromium
}
& $py -m pip check
~~~

### macOS 与 Linux

~~~bash
(
  set -e
  root="${CODEX_HOME:-$HOME/.codex}/skills/paper-figure-collector"
  test ! -e "$root" || { echo "已有同名目录 $root"; exit 1; }
  git clone https://github.com/noonyue/PaperFigure-Collector.git "$root"
  cd "$root"
  python3 -m venv .venv-pfc
  .venv-pfc/bin/python -m pip install -r requirements-codex.txt
  .venv-pfc/bin/python -m playwright install chromium
  .venv-pfc/bin/python -m pip check
)
~~~

`requirements-codex.txt` 安装图库、浏览器验收依赖和两个固定版本的取图命令 [figure-extractor](https://github.com/Sunrich-HT/figure-extractor) 与 [paperfig](https://github.com/Yun532/paper_figure_extractor)。无需另行安装这两款工具的技能说明。下文的 `python` 指该环境的解释器，可用 PowerShell 的 `& $py` 或 Unix 的 `.venv-pfc/bin/python` 替换。

## 在 Codex 中使用

安装后在下一轮对话使用，技能列表尚未刷新时重新打开 Codex。可以直接输入以下任意一条指令。

- `$paper-figure-collector 只从当前项目的 PDF 提取 Figure 2，保留完整分图、图注、页码和来源。`
- `只使用本地 PDF、HTML 和 JATS，收集结果图和图形摘要，生成带来源的 CSV，候选单列，不联网。`
- `检索近五年线粒体动态与神经元应激的原创论文，最多 10 篇。收集正文图、图形摘要和 Extended Data，建立中英双语离线图库。`
- `继续补齐这个图库的中文图注，保留英文、图片和已审校译文，完成断网验收。`

技能可独立匹配。仓库不包含个人 `paper_lab` 配置、其他本机技能、凭证、缓存和私有图库。在已有 `paper_lab` 的设备上，若它已引用该技能，沿用原设置。需要首次绑定时将以下指令交给目标设备上的 Codex。

> 保留现有技能、设置与规则。在个人 Codex 全局 AGENTS.md 和现有 paper_lab 的 developer_instructions 中按需补充文献图库调用规则。收集已有论文结果图、图形摘要、目录图、图注或建图库时，主对话自动调用一次 paper_lab，由它读取本机 skills/paper-figure-collector/SKILL.md 并执行，不递归委派。显式指定同名独立助手时只用该入口。仅画新图、查题录或解释图片时跳过取图。使用本机实际绝对路径。不要改项目文件。

## 从本地资料开始

以下命令在技能根目录执行。将 `$pdf` 和 `$article` 设为授权 PDF 和 HTML 的绝对路径，`$work` 设为新的项目输出目录。只选择对应材料的命令。离线处理 HTML 时应先确认外部引用已移除或替换为可信的本地文件。

~~~powershell
$bin = Join-Path $root '.venv-pfc\Scripts'
$py = Join-Path $bin 'python.exe'
$env:PYTHONUTF8 = '1'
& "$bin\figure-extractor.exe" extract $pdf --out "$work\pdf" --kinds 'figure,chart,scheme' --dpi 300
& "$bin\paperfig.exe" extract $article --out "$work\html" --strict
& $py scripts/catalog.py "$work\pdf\manifest.json" "$work\html\metadata.json" --out "$work\evidence.csv"
& $py scripts/gallery_generator.py --input "$work\pdf" --input "$work\html" --output "$work\gallery"
& $py scripts/delivery_gate.py --gallery "$work\gallery" --export-pending "$work\pending.json"
~~~

CSV 支持直接追加 JATS XML、v0.3 归档清单和 v0.4 inventory JSON 作为输入，输出路径须为新文件。图库支持直接导入上述 JSON。原始 JATS 配有本地媒体时，先按下文的 `--local-xml` 命令归档。只在本地清单范围内解析媒体。候选、缺失文件和原始证据保留在清单中。PDF 裁图标记为 `pdf_crop`。文件校验无法证明出版版本或再发表许可。没有论文题名时 `Source file` 标明来源文件名。

按[译文文件说明](docs/FIGURE_DELIVERY_WORKFLOW.md)补齐待译项，用 `figure_workflow.py finalize --gallery ... --translation-config ...` 完成验收。无需商业翻译 API。用 `index.html` 查看图库，用 `delivery_report.json` 查看图片、翻译、来源和断网验收结果。保留整个图库目录。

## 检索与建库

使用本助手检索文献并建库时，默认交付包含真实图片和完整中文译文的离线图库。主流程使用 scripts/figure_workflow.py run；research_pipeline.py search 只产生中间检索数据。没有可显示图片或仍有非空标题、摘要、图注待译时，交付状态为 in_progress，退出码为 2。

~~~powershell
python -m pip install -r requirements-gallery-check.txt
python scripts/figure_workflow.py run --request .\examples\requests\sample.yaml --output .\runs --yes --translation-config .\translation.yaml
# 没有翻译 API：导出原文批次，由当前助手完成科学翻译后通过 file provider 导入
python scripts/delivery_gate.py --gallery .\runs\RUN\gallery --export-pending .\pending.json
python scripts/figure_workflow.py finalize --gallery .\runs\RUN\gallery --translation-config .\translation.yaml
~~~

[默认交付流程、断网验收与 PowerShell 配置](docs/FIGURE_DELIVERY_WORKFLOW.md)。预览可随时打开；完成交付以 delivery_report.json 的 ready: true 为准。存在已记录的访问限制时状态为 ready_with_access_gaps，报告逐篇列出原因。

## 中英文展示 / Bilingual scientific presentation

HTML 图库默认中英双语，可即时切换中文、English、中英双语；支持中英文题名和图注联合搜索、完整图注折叠、状态与来源语言显示。原始论文文本和图片保持不变。翻译API可选，未配置时译文标为pending，预览继续显示原文；通过当前助手的文件译文补齐后再完成交付。

The offline gallery defaults to Chinese + English, with independent Chinese/English modes and joint title/caption search. Original text and image bytes are preserved. Translation providers are optional; unavailable translations remain pending in previews. Complete them through a file catalog or configured provider before final delivery.

- [PowerShell 使用说明 / Usage](docs/PHASE2D2_POWERSHELL.md)

- [可编辑术语表 / Glossary](config/scientific_glossary.yaml)

~~~powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
python scripts/gallery_generator.py --input '.\existing-archives' --output '.\runs\bilingual-gallery'
# 可选本地或远程模型 / Optional local or remote model
python scripts/gallery_generator.py --input '.\existing-archives' --output '.\runs\translated-gallery' --translation-config '.\examples\translation.local.yaml'
~~~

开发测试时可将环境变量 `PFC_QC_CORPUS` 设为包含至少 30 条原文及译文记录的 translation_results.json 绝对路径。未提供该私有语料时仅跳过对应检查。未经人工审核的翻译保持机器翻译标记。

## v0.3 acquisition compatibility

按 DOI、PMCID、PMID 或已有 JATS 归档论文图件。正文图、图形摘要、Extended Data 和补充图分别保存。输出记录源版本、图号、图注、网址、尺寸、已知分辨率等级、SHA-256 和缺失原因。

## 基础采集安装

在项目目录运行以下命令。

```bash
python -m pip install -r requirements.txt
```

## 归档和出版版核查

```bash
# 通过 PMCID 归档公开图件
python scripts/publisher_adapters.py --id PMC10009416 --provider pmc --output out

# 根据 DOI 先查询 PMC，再按出版社路由
python scripts/publisher_adapters.py --id 10.1038/s41467-025-55825-x --provider auto --output out

# 使用公开样本和随附的九篇出版版图件目录复跑核查
python scripts/publisher_adapters.py --csv examples/verification_papers.csv --column pmcid --provider pmc --vor-index examples/verification_index.json --output out

# 复核已有归档和实际文件，全程离线
python scripts/vor_audit.py --manifest out/PMC13046474/manifest.json --vor-index examples/verification_index.json

# 使用已有 JATS 和本地媒体
python scripts/publisher_adapters.py --local-xml examples/sample_article.xml --local-media examples/media --output out
```

用 `--include-supplementary` 纳入补充图。已有归档缺少 DOI 字段时，可给离线核查命令传 `--doi`，已有 DOI 时两者须一致。

## 图形摘要专项采集

[Graphical Abstract Acquisition Engine](docs/GRAPHICAL_ABSTRACT.md)提供独立取图、按版别记录和来源核查。常规采集的论文图库也按图形摘要、正文图与 Extended Data 分区。可从已有批量归档生成按论文排列的离线图库。

## 出版版图件目录

`--vor-index` 接受一个含多篇论文的 JSON。每篇填写 DOI、来源类型、HTTPS 证据链接、核读日期，以及已核读的类别和图号。类别可选 `main`、`graphical_abstract`、`extended_data`、`supplementary`。核读之后如确认某类别有零张，仍在 `categories` 声明该类别。`locator` 可填写 PDF 页码或出版页面位置。单图另有证据时可填该图的 `evidence_url`。

```json
{
  "articles": [
    {
      "doi": "10.1038/s41467-025-55825-x",
      "source": {
        "kind": "publisher_pdf",
        "url": "https://pmc-oa-opendata.s3.amazonaws.com/PMC11739661.1/PMC11739661.1.pdf",
        "checked_on": "2026-11-16"
      },
      "categories": ["main"],
      "figures": [
        {"category": "main", "label": "Fig. 1", "locator": "PDF page 3"},
        {"category": "main", "label": "Fig. 2", "locator": "PDF page 5"},
        {"category": "main", "label": "Fig. 3", "locator": "PDF page 7"},
        {"category": "main", "label": "Fig. 4", "locator": "PDF page 8"},
        {"category": "main", "label": "Fig. 5", "locator": "PDF page 10"},
        {"category": "main", "label": "Fig. 6", "locator": "PDF page 11"}
      ]
    }
  ]
}
```

来源类型还支持 `publisher_figure_index` 和 `publisher_page`。核查基于录入的目录，证据链接供回查。核查会读取归档文件并重算哈希。

| 字段或状态 | 含义 |
|---|---|
| `counts.complete` | 当前 JATS 或对象数据源内的采集状态 |
| `vor_audit.status=matched` | 已声明类别内图号一一匹配，归档文件通过哈希核验 |
| `incomplete` | 参考图号缺失，或匹配记录的媒体缺失、部分缺失或哈希异常 |
| `needs_review` | 有额外或重复图号、来源标签不明确、作者稿版本差异或采集错误 |
| `not_checked` | 缺少独立目录、论文 DOI 或对应 DOI 条目 |

带 `--vor-index` 的采集仅在每篇的采集状态完整、目录状态为 `matched` 时返回退出码 0。其余核查结果返回 2 并保留报告。图件内容版本和最高分辨率需要相应的出版商证据。旧归档缺少图号来源时，结果保留为待复核。

## 来源与凭证

| 来源 | 采集路径 |
|---|---|
| PMC Article Datasets | 支持公共 S3 元数据内的 `s3://pmc-oa-opendata/…` 与 HTTPS 地址，媒体按 PMC 开放集合及许可证标记获取 |
| Springer Nature | OA JATS 按文章 DOI 匹配，图片使用 XML 明示的官方绝对地址，相对路径记为未解析 |
| Elsevier / Cell Press | Object Retrieval META 提供候选附件与分辨率。FULL 的 JATS 或 XOCS locator 提供图号、角色和图注。优先获取高分辨率，已声明尺寸须与实际图像一致 |
| AAAS / Science | `--provider science` 使用 PMC 路径。出版图号可用独立目录比对 |
| 本地 JATS | 使用所给 XML 与媒体文件，读取 XML 中实际存在的 DOI 和许可声明 |

`--provider springer` 读取 `SPRINGER_NATURE_API_KEY`。`--provider elsevier` 读取 `ELSEVIER_API_KEY` 和适用的 `ELSEVIER_BEARER_TOKEN`、`ELSEVIER_INST_TOKEN`。在本机环境中配置凭证，内容访问范围以开发者账号的授权为准。

## 输出

- `manifest.json` 包括图件和媒体记录、源内采集状态，以及独立比对的 `vor_audit`。
- `figure_index.csv` 逐个归档文件记录图号、图注、尺寸、SHA-256、分辨率等级和错误。
- `audit.md` 记录已核查范围、缺失项、额外项、版本和授权状态。
- `captions.md`、`gallery.html` 供本地查看。Springer 路线另存媒体链接已脱敏的 `article.xml`。
- `batch_summary.json` 汇总本次运行的源内采集状态与出版版目录核查状态。

真实样本、证据来源和限制见[在线验收记录](LIVE_VALIDATION.md)。逐图数据见[验收明细](examples/verification_results.csv)。

## v0.4 Phase 2B local supplementary extraction

Provide a Phase 2A ArticleRevision JSON and a local attachment. Publisher API access is independent of this command.

```powershell
python scripts/supplementary_extractor.py --revision C:/archive/revision.json --attachment C:/archive/supplement.pdf --output C:/audit/supplement
```

Use `--sha256` to verify a known digest, `--jats` for explicit XML attachment labels, and `--crop PAGE X0 Y0 X1 Y1` for an independently identified region. Coordinates are rotated page coordinates in points. Add `--render-fallback` to explicitly enable full-page rendering where source graphics are absent. `--expected-index` creates an attachment-scoped Phase 2A audit when the independent index contains the attachment ID. The command writes an inventory JSON and content-addressed objects in an independent directory. Candidate figure and caption matches retain review status. ZIP depth, entry count, expanded bytes, single-file bytes and expansion ratio are configurable. Inspect `--help` for limits.

## v0.4 Phase 2C offline gallery

From the repository root in Windows PowerShell, build into a new local directory.

```powershell
$archive = '.\runs\RUN\papers'
python scripts/gallery_generator.py --input $archive --title '线粒体论文图件库' --output .\runs\my_gallery
Start-Process .\runs\my_gallery\index.html
```

Repeat `--input` for additional archive folders or explicit files. Use `--source INVENTORY MEDIA_ROOT` when a migrated inventory lives outside its archive. Repeat `--audit AUDIT_JSON` for independently verified figure audits identified by DOI and revision. If the target already exists, choose another directory.

The gallery embeds its initial data and loads previews locally. Choose figures individually, select an entire paper, or select filtered results, then export `selection.json`. The exported paths are relative to the gallery root. `assets/originals` contains byte-verified local copies. Keep the gallery directory together and private. An accompanying `gallery_report.md` summarizes preview, rights and attachment issues.

## v0.4 Phase 2D 文献检索与期刊筛选

在仓库根目录运行以下 Windows PowerShell 命令。检索阶段只读取书目。

```powershell
python -m pip install -r requirements.txt
$run = python scripts/research_pipeline.py search --request examples/requests/sample.yaml --output runs
python scripts/research_pipeline.py screen --run-dir $run --strict-journal
python scripts/research_pipeline.py collect --run-dir $run --yes
Start-Process (Join-Path $run 'gallery/index.html')
```

使用 `--prompt '检索近五年线粒体动态和神经元应激的原创论文，优先 Nature 系列，最多 10 篇。'` 直接提供指令，或用 YAML 明确英文同义词、题目排除词、时间与期刊 ISSN。`prefer` 仍限制在明确期刊，启用 `allow_journal_expansion: true` 才允许补充其它期刊。默认最多收录 30 篇原创研究，未指定时间采用近五年。

```powershell
python scripts/research_pipeline.py run --request examples/requests/sleep-circadian.yaml --output runs --dry-run
python scripts/research_pipeline.py run --request examples/requests/sleep-circadian.yaml --output runs --yes
python scripts/research_pipeline.py run --run-dir $run --yes
```

`search` 保存题目、有效查询词和元数据。`screen` 输出入选论文及逐项筛选报告。`collect` 只处理已入选论文，既有成功结果会复用，失败或部分结果可重试并保留历史图库。`--force-refresh` 重新读取数据库响应，或创建新的采集尝试。未加 `--yes` 时采集前询问。恢复时读取 `collection_report.json` 的 `gallery` 字段打开最新版本。

可选环境变量为 `OPENALEX_API_KEY`、`NCBI_API_KEY` 和 `PFC_CONTACT_EMAIL`。未配置 OpenAlex key 时以接口允许的基础能力执行。采集默认限定已核实的 PMC OA 包。`--vor-index` 可传入版本化独立预期清单。`--attachments` 可传入 `{"attachments":[{"doi":"...","revision_id":"...","path":"C:/archive/additional.pdf","sha256":"...","source_url":"https://...","license":"..."}]}`，仅在请求包含 Supplementary 时处理精确版次的本地附件。

## HTML-First Figure Acquisition

新增Nature / Springer Nature结构化HTML采图层，支持DOI和正式文章URL，独立识别摘要图、正文Figure、Extended Data、图题与完整图注。采集不依赖论文PDF下载；可按既有来源与HTML顺序运行，各来源独立失败。

~~~powershell
python scripts/html_figure_workflow.py --id '10.1038/s41587-022-01471-3' --source-order 'existing,html' --output 'runs\my-html-collection'
~~~

网页预览、页面明示完整尺寸文件、图库派生缩略图与PDF裁图分别标记。无保存许可或受访问限制时保留官方链接和原因。源版本独立、原图和原文保持不变，F/G公开用途权限不自动放行。可使用已正常取得且具有URL/时间/SHA收据的公开HTML快照；本地快照不会自动标为已独立核实的出版版本。

[Windows PowerShell说明](docs/HTML_FIGURE_ACQUISITION_POWERSHELL.md)
