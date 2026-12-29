# Phase 2A 数据模型和使用方法

## 记录与关联

- `ArticleRevision` 以 `revision_id` 标识版本，并保留 DOI、PMID、PMCID、版本种类、上游来源、XML/PDF SHA-256 和观察时间。可识别的 PMC 正式版本使用 `pmc:PMC11739661.1`，作者稿另外带有作者稿标识。缺乏版次证据的旧清单得到独立、可复现的 `legacy:` ID，审计时进入复核。
- `FigureRecord` 保留原始标签、标准标签和来源 ID。图形摘要、TOC 图、Visual Abstract、正文图、Extended Data 和补充图各自独立。同图号可能有多个图件，单独保留各自身份。明确的面板可通过 `panel_id` 和 `parent_figure_id` 连接主图。
- `AssetRendition` 选择图件 ID，记录格式、尺寸、原尺寸单位、文件路径、出处、版别及 SHA-256。相同 SHA-256 在 `content_groups` 中共用内容键，图件关系和素材记录各自保留。文件扩展名不提供质量等级证据。
- `AttachmentRecord` 的父级是论文版本，补充图可用 `attachment_id` 指向附件。当前记录附件关系和处理状态。
- `RightsDecision` 绑定图件或具体素材。许可原文与 A–G 用途决定分别保存。详见 [权利字段](RIGHTS_FIELD_REFERENCE.md)。
- `AuditResult` 保留期望与实际版本、每条记录的证据定位、文件哈希、需复核原因，以及分类与总计。

## 运行

在分支检出目录运行。迁移命令输出新 JSON 的路径。将审计命令中的示例路径换成相应本地归档。

```powershell
python scripts/migrate_manifest.py --manifest C:/archive/paper/manifest.json --output-dir C:/audit/migrations
python scripts/figure_audit.py --index examples/verification_index.json --inventory C:/audit/migrations/inventory-SHA256.json --asset-root C:/archive/paper --output C:/audit/paper-audit.json
```

`--asset-root` 使用原 manifest 所在目录。已迁移的媒体相对路径仍从该目录解析。迁移文件名基于原 manifest 的 SHA-256，重复运行命中相同结果。项目原有 `scripts/vor_audit.py` 入口和 JSON 格式继续适用。

## 建立独立参照与解读结果

按 `schemas/verification_index.schema.json` 记录每篇论文的修订、取证渠道和核读日期。每个已检查类别写出 `scope` 的状态、证据和定位。`complete` 对应该类别已核读的范围，`partial` 对应已核对的子集。只有核实出版版、证据和明确理由的空类别才能标记为 `confirmed_not_provided`。每个预期图件记录图号及位置，图注已核实才填写。示例同时保留旧读取器需要的 `categories`。独立参照可以为一个 DOI 登记多个版本，使用 `--expected-revision` 选择版次。

`matched_count` 计结构身份匹配，因此文件缺失或图注冲突仍可出现在已匹配行。 `verified_asset_count` 计通过哈希检查的素材条目。 `missing_count` 计缺图件记录或找不到可核验文件的预期行，每行最多计一次。 `rights_unknown_count` 计已定位图件或范围内额外图件中仍有用途未知的行。图注比较触发复核，身份比对使用版次、类别、图号及结构证据。分类状态限定于声明的核查范围，其他类别显示 `not_checked`。
