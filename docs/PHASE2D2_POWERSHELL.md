# Phase 2D.2 Windows PowerShell

## 安装 / Install

~~~powershell
# 在 PaperFigure-Collector 仓库根目录执行
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# 开发测试 / Development tests
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
~~~

如果机器原有 pytest 临时目录无法访问，使用新目录：

~~~powershell
$testTemp = Join-Path $env:TEMP ('pfc-2d2-' + [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -m pytest -q --basetemp $testTemp
~~~

## 离线查看 / Browse offline

打开 runs\RUN\gallery\index.html。语言选择支持中文、English、中英双语，默认双语。点击图件后可分别折叠中英文图注并缩放图片。语言切换保留图片节点和缩放，不请求翻译网络服务。

## 配置 / Configuration

未配置服务时保留原文，缺少译文的语言状态为 pending，图库预览继续生成。正式交付必须先通过 [有图与中文交付流程](FIGURE_DELIVERY_WORKFLOW.md) 补齐译文并验收；当前助手可填写本地文件译文，无需商业API。

本地模型配置：examples\translation.local.yaml。先把 model、model_version 改为实际安装模型和固定版本/摘要；程序不替用户下载模型。

~~~powershell
$env:PFC_TRANSLATION_CONFIG = (Resolve-Path '.\examples\translation.local.yaml').Path
.\.venv\Scripts\python.exe scripts\gallery_generator.py --input '.\path-to-existing-archives' --output '.\runs\bilingual-gallery' --translation-config $env:PFC_TRANSLATION_CONFIG
~~~

本地接口使用 http://localhost:11434/v1，也可配置其他回环地址或HTTPS服务。接口参考：[Ollama 官方兼容文档](https://docs.ollama.com/api/openai-compatibility)。

远程配置：examples\translation.remote.yaml。修改 base_url、model、model_version、api_key_env。凭据通过环境变量读取，不写入缓存或报告；原文将按用户配置发送给该服务。

~~~powershell
$env:PFC_TRANSLATION_API_KEY = '在本机设置实际密钥'
$env:PFC_TRANSLATION_CONFIG = (Resolve-Path '.\examples\translation.remote.yaml').Path
~~~

以下示例需要自行提供本地语料、译文目录和 YAML。参见[文件翻译配置](FIGURE_DELIVERY_WORKFLOW.md)。

~~~powershell
$env:PFC_TRANSLATION_CONFIG = (Resolve-Path '.\research\phase2d2\translation.file.yaml').Path
.\.venv\Scripts\python.exe scripts\translation_engine.py --input '.\research\phase2d2\real_caption_corpus.json' --output '.\runs\my-caption-translations.json' --config $env:PFC_TRANSLATION_CONFIG
~~~

文件provider使用目录中的确切原文，没有候选的内容保持pending。缓存位于 YAML 的 cache_path；同原文、目标语言、术语表和模型版本复用缓存；修改原文、术语表版本/内容或模型版本会生成新缓存键。

## 从已有采集记录重建图库 / Rebuild the previous collection

只读已有归档，不重新检索或采集图片，输出目录须为新的。

~~~powershell
$runRoot = (Resolve-Path '.\runs\RUN').Path
$collection = Get-Content -LiteralPath (Join-Path $runRoot 'collection_report.json') -Raw | ConvertFrom-Json
$galleryArguments = @('scripts\gallery_generator.py', '--output', '.\runs\my-bilingual-gallery')
foreach ($paper in $collection.papers) {
    $galleryArguments += @('--input', (Join-Path $runRoot $paper.manifest))
}
if ($env:PFC_TRANSLATION_CONFIG) {
    $galleryArguments += @('--translation-config', $env:PFC_TRANSLATION_CONFIG)
}
& .\.venv\Scripts\python.exe @galleryArguments
~~~

新双语内容记录在 gallery_data.json；原始论文文本和图片不覆盖。离线运行要保留整个图库目录，不能只复制 index.html。

## 补齐已有图库 / Complete an existing gallery

再次使用同一译文目录可复用现有结果；命令仅填充待译或失败的文本字段，保留原文及已完成语言，不重新下载或改写图片。

~~~powershell
.\.venv\Scripts\python.exe scripts\gallery_translate.py --gallery '.\runs\RUN\gallery' --config '.\research\phase2d2\translation.complete.yaml'
Invoke-Item -LiteralPath '.\runs\RUN\gallery\index.html'
~~~

完成记录保存在图库目录的 translation_completion.json。新论文的原文不在文件译文目录时，需配置对应翻译服务或新增候选，状态继续保持pending。

## 人工抽查 / Human review

~~~powershell
.\.venv\Scripts\python.exe scripts\translation_qc.py --input '.\research\phase2d2\translation_results.json' --output '.\runs\my-translation-qc'
Invoke-Item -LiteralPath '.\runs\my-translation-qc\caption_review.html'
~~~

实际审阅后编辑 human_review_template.csv：填写 reviewer、review_note；七项都通过的行填 pass，verdict=pass。其他行保持pending。不要修改原文/译文哈希。

~~~powershell
.\.venv\Scripts\python.exe scripts\translation_qc.py --input '.\research\phase2d2\translation_results.json' --output '.\runs\reviewed-qc' --apply-review '.\runs\my-translation-qc\human_review_template.csv'
~~~

生成新的 reviewed_translations.json，原始候选不变。人工批准不自动写回机器翻译缓存。

## 验证 / Verify

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
# 浏览器验收需另装 playwright；使用本机Edge，无需下载浏览器。
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe tests\bilingual_browser_smoke.py '.\runs\RUN\gallery' --artifacts '.\runs\browser-check'
~~~
