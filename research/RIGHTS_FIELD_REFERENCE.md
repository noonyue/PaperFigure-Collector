# 图件权利字段

| 键 | 用途 |
| --- | --- |
| A | 检索 |
| B | 下载 |
| C | 本地保存 |
| D | 科研分析 |
| E | 内部 HTML 展示 |
| F | 公开分享 |
| G | 论文或综述再次发表 |

每个用途的值为 `allowed`、`restricted`、`prohibited` 或 `unknown`。默认七项都是 `unknown`。图件 ID 为必填。指定素材 ID 时，决定只适用于该素材。审计优先读取素材级决定，再读取该图件决定。

- `article_license` 与 `asset_license` 分别保留文献与图件的许可证据。`license_version` 保存明确核实的版本。`copyright_holder`、`credit_line` 和 `third_party` 保存拥有者、署名和第三方声明。
- `access_basis` 保存访问依据，`contract_scope` 和 `retention` 记录合同范围与保留期；`restrictions` 保存额外限制。
- `evidence_url`、`observed_at` 和 `decision_reason` 记录依据链接、观察时间及决定原因。迁移保留旧授权声明和素材许可原值。旧值需要图级复核后才能支持用途决定。

`rights.permits()` 根据填好的用途决定执行保守判定。允许执行需要显式 `allowed`、证据链接、时间和理由。F 和 G 还各自要求显式开启外部导出。已知或无法排除第三方权利时，需要独立图件许可证据。带 ND 条件的公开改编在当前入口中阻断。来源为 OA、请求成功或能够获取文件时，七项权利仍由各自记录决定。
