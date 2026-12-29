# HTML网页图件采集：Windows PowerShell

HTML采图独立于论文PDF下载。默认依次运行现有合法来源与HTML，每个来源的异常单独记录。支持Nature、Springer Nature Link的DOI和正式文章URL。

## 环境

沿用项目现有Python环境和依赖。HTML适配器使用requests、lxml和Pillow；图库使用现有图库依赖。断网浏览验收需要requirements-gallery-check.txt和本机Edge。

## DOI或文章URL

~~~powershell
# 在 PaperFigure-Collector 仓库根目录执行

python scripts/html_figure_workflow.py --id '10.1038/s41587-022-01471-3' --source-order 'existing,html' --output 'runs\my-html-collection'

python scripts/html_figure_workflow.py --id 'https://www.nature.com/articles/s41586-025-09261-y' --source-order 'html' --output 'runs\my-html-only'
~~~

输出sources.json、逐来源清单、原文图注、合法取得的图片及请求证据。html-only不会调用PMC或PDF采集。默认existing复用原有PMC适配；Python调用方可注入existing_collector以接入其他已有授权适配器。

遇到401/403/429、登录跳转、验证码、robots禁止或robots无法确认时停止相应访问，保留链接和具体原因。完整资源失败时仅尝试页面已经明示的预览地址，仍执行相同访问与许可检查。

## 已保存的公开HTML

正常访问已成功保存公开页面时，可以使用页面及来源收据进行离线解析，再获取许可和站点策略允许的资源。此模式不访问被禁止的Figure子页，不自动登录，也不把本地快照标为已独立核实的出版版本。

~~~powershell
python scripts/html_figure_workflow.py --id 'https://www.nature.com/articles/s41586-025-09261-y' --source-order 'html' --article-html 'saved\article.html' --snapshot-receipt 'saved\receipt.json' --output 'runs\my-saved-html'
~~~

receipt.json至少包含status=200、final_url、原HTML字节sha256和observed_at（带时区）。DOI、最终地址与SHA必须匹配。导入HTML不是图片使用许可；图片仍需许可和图级署名检查。

## 双语离线图库

~~~powershell
python scripts/gallery_generator.py --input 'runs\my-html-only\html\html.inventory.json' --translation-config 'examples\translation.local.yaml' --title '网页科研图件' --output 'runs\my-html-gallery'

python scripts/gallery_translate.py --gallery 'runs\my-html-gallery' --config 'examples\translation.local.yaml'

python scripts/figure_workflow.py finalize --gallery 'runs\my-html-gallery' --translation-config 'examples\translation.local.yaml'
~~~

默认直接链接原位图库和当前 delivery_report.json，不另建重复交付目录或复制现有材料；只有用户明确要求 ZIP 时，才为上述 finalize 命令添加 --package <ZIP路径>，并保留成员哈希核验。

同时使用原有来源时，把sources.json列出的对应manifest.json作为额外--input加入。不同ArticleRevision保留为独立版本。

也可给html_figure_workflow.py传--gallery和--translation-config。存在非空待译内容时会导出pending_translations.json，标为in_progress_translation并返回退出码2；补齐后执行finalize。

翻译可用本地文件目录或用户配置的模型，不强制商业API。原始标题、图注和图片保持不变，未经人工审核的译文保持machine_translated。

## 展示与权限

- publisher_html_full：页面明示的完整尺寸文件，保留来源字节和实际尺寸。
- publisher_html_preview：网页预览文件；图库不会将其标成完整原图。
- generated_preview：图库本地生成的显示缩略图。
- pdf_crop：既有PDF裁图的独立标记；新HTML采集不产生PDF裁图。
- 无权保存或无法获取：保留官方页面、可用资源地址和原因，不在线热链加载。
- F/G公开分享和再发表权限保持unknown，不根据URL可访问而自动授权。
- 选择清单为元数据导出，保留原有用途权限。
