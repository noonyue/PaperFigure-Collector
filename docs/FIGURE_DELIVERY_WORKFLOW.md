# 有图、中文、离线：默认交付流程

## 默认行为

按主题检索文献并建库时，默认包含真实图件、完整中文翻译和离线图库。检索报告、CSV 和 RIS 是配套资料。正文图片内部文字保持原样，英文原文完全保留。用户明确要求只要文献清单时，才单独使用 search。

1. 确认题目、时间范围、原创研究和期刊偏好，保留检索及筛选证据。
2. 获取官方允许下载的 Graphical Abstract、正文 Figure 和 Extended Data；默认不取 Supplementary。逐篇记录无法获取的具体原因。
3. 翻译所有非空论文标题、摘要、图标题、完整图注和状态说明。保持数字、单位、面板、段落和实验条件。使用现有术语与原文保护检查。
4. 在真实浏览器中断网打开 file:// 图库，核对图片、三种语言、中文/英文搜索、筛选、完整图注、放大和缩放。
5. 以原位真实图库 `index.html` 为第一入口，提供当前 `delivery_report.json` 这一主要验收报告的路径；素材及其余核验凭据保持原有目录结构，不为交付重复复制或新建重复目录。交付时报告篇数、可见图数、访问缺口和机器翻译状态。

## Windows PowerShell

~~~powershell
# 在 PaperFigure-Collector 仓库根目录执行
python -m pip install -r requirements-gallery-check.txt
# Windows 上优先自动使用已安装 Edge；没有 Edge 时安装 Playwright Chromium
python -m playwright install chromium

python scripts/figure_workflow.py run --request '.\request.yaml' --output '.\runs' --yes --translation-config '.\translation.yaml'
# 对已筛选的任务续采集，不覆盖纳入/排除决定
python scripts/figure_workflow.py run --run-dir '.\runs\RUN' --yes --translation-config '.\translation.yaml'
~~~

--yes 对应用户已要求的公开图件下载。访问订阅内容仍须有效授权。时间范围和论文上限由 request.yaml 保存。已有 research_pipeline.py run 也执行最终交付检查；独立 search/collect 仍可作为中间步骤。

## 没有翻译 API 时

预览生成不会中断图片展示。没有译文时，主流程返回 in_progress 和退出码 2，输出 pending_translations.json。当前执行任务的助手应完成这些原文的翻译，不能以“未配置 API”为理由结束交付。

~~~powershell
python scripts/delivery_gate.py --gallery '.\runs\RUN\gallery' --export-pending '.\pending.json'
~~~

pending.json 中保存去重的原文、源 SHA-256、目标语言和空 translated_text。填写完整译文；将 translator_or_model 改成实际工具/模型及版本。human_reviewed 保持 false，人工审核须另走正式审校流程。图注原文不一致的条目不复用。

本地目录 translation.yaml：

~~~yaml
translation:
  provider: file
  path: completed_translations.json
cache_path: translation-cache.sqlite
~~~

也可配置用户选择的本地/HTTPS 兼容服务，参照 examples/translation.local.yaml 和已有 Phase 2D.2 PowerShell 指南。凭据放在环境变量中。无需绑定商业模型。

~~~powershell
python scripts/figure_workflow.py finalize --gallery '.\runs\RUN\gallery' --translation-config '.\translation.yaml'
~~~

补译仅更新文本、HTML 和报告；图片字节不变。保留已完成和人工审核的语言。翻译失败仍显示原文，但不得把该预览作为中文完整交付。

## 交付检查与状态

delivery_report.json 根据真实文件重新计算，不信任旧统计。验证原图 SHA-256、本地预览与放大文件解码、标题/摘要/图注伴随字段、原文绑定、非空双语状态、默认 Supplementary 范围以及离线浏览器证据。

offline_browser_report.json 与当时的 HTML、gallery_data.json、CSS/JS 及媒体哈希绑定。修改译文、页面、脚本或图片后必须重新检查。

- ready：检查通过，所有入库论文都有可显示图件。
- ready_with_access_gaps：检查通过，部分论文没有可获取图件，逐篇给出访问原因。
- in_progress：无可见图片、译文缺失、哈希错误或浏览器验收未通过。保留可浏览预览并继续修复。

这些状态评价交付物能否使用。出版版完整性仍须独立图件目录核查；机器翻译结构检查不代表人工语义审校。版权权限继续使用原有 A–G 证据，不因图库可浏览自动允许公开分享。

## 原位交付与可选归档

默认原位保留 index.html、gallery_data.json、assets 全目录、delivery_report.json、offline_browser_report.json 和配套采集报告，直接链接图库和主要验收报告。使用相对链接，离线打开 index.html；不生成额外压缩包，不为交付重复复制现有材料。只有用户明确要求 ZIP 时才添加 --package <ZIP路径>；仍须当前验收通过并逐个复验 ZIP 内成员 SHA-256，失败时保留上次交付包。已有科研成果和历史压缩包不得擅自删除、移动或重命名。第一入口不得指向仅文献清单的旧页面。

## 本次问题对应的回归

tests/test_delivery_gate.py 覆盖：零图片、中文 pending、英文冒充中文、缺失伴随字段、原文变化、原图被改、缩略图缺失、越界路径、过期浏览器结果、访问缺口、Supplementary 范围和补译批次去重。真实图库另执行浏览器验收，不以模拟数据代替真实交付验证。
