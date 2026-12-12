# Workbook Quality Seed

这个目录保存面向**整份工作簿最终解析结果**的公开 tuning seed。它与
`samples/workbook_ambiguity/` 的职责不同：后者只评估模型对歧义区域类型的选择，
这里评估 Block 范围与类型、表头路径、行角色、表单字段、矩阵轴、跨 Sheet 续接、
来源引用、fallback 和工作簿对象事实。

公开 seed 包含 13 份人工构造、无敏感数据的 `.xlsx`：

- 简单逻辑表与同 Sheet 多表
- 无空白列的相邻原生 Excel Table 与视觉样式分区
- 表单与紧邻说明文字的确定性分离
- 表单、矩阵、文本和显式 `unclassified` fallback
- 跨 Sheet 续接与重复打印片段
- 图表对象事实
- 公式、命名区域与隐藏 Sheet

v2 数据集在原有公式/命名区域/隐藏 Sheet fixture 中增加人工事实与依赖真值；指标 schema v2 对这些事实及依赖关系评分，未提供 `facts` 真值的样本保持未评分。图表语义覆盖门已从 0 提升到 1。原始 fixture 文件与哈希保持不变。

运行：

```bash
langparse benchmark-workbook-quality \
  samples/workbook_quality/public-manifest.json \
  --output-dir reports/workbook-quality
```

质量门通过时 CLI 返回 `0`，指标低于 `minimum` 或高于 `maximum` 时返回 `1`，
manifest/文件/执行错误返回 `2`。报告按 manifest 真值、样本哈希、解析器版本、指标和
产物选项计算 digest；同 digest 只能重放完全一致的产物。

汇总值采用“仅对适用样本做 macro average”：例如只有包含矩阵真值或矩阵预测的样本
参与 `matrix_axis_accuracy`，没有相关真值和预测的样本记为 `null`，不会被冒充为满分。

`public-manifest.json` 是受控的 tuning seed，不是生产效果证明。真实业务验收应另建
`split: holdout` 的私有 manifest，原始工作簿不进入仓库；公开报告只包含 sample ID、
文件哈希和聚合/逐样本指标，不写入单元格值或标注内容。

如需修改公开 fixture，请编辑 `build_seed.py` 中的人工真值并重新生成：

```bash
uv run python samples/workbook_quality/build_seed.py
```

不要从 LangParse 当前输出反向生成真值；这样会把现有错误固化为满分答案。

## 业务行和独立样本验收

指标 schema v3 和公开数据集 v3 新增 `business_row_precision`、`business_row_recall`。
两个指标按 Sheet 名和源范围匹配 data、total 行，重复输出降低精确率，遗漏降低召回率。
data 与 total 互相误判由 `row_role_f1` 计分。公开样本要求两项均为 1。
私有样本使用这两项指标时，应先标全业务行。

`holdout` 清单内有相同 SHA-256 的工作簿时，验收返回 2。可重复传入
`--exclude-manifest`，在解析前对比已有 tuning 和 regression 清单中的文件哈希。
命中已知文件、排除清单缺少有效哈希时返回 2。检查只读取清单，无需访问历史源文件。

```bash
langparse eval-workbook samples/private/holdout.json \
  --exclude-manifest samples/workbook_quality/public-manifest.json \
  --exclude-manifest samples/golden-acceptance.local.json \
  --output-dir reports/workbook-quality/holdout
```

汇总中的 `exclusion_check` 记录是否执行比对、去重后的历史文件数量和哈希集合摘要。
未传入排除清单时 `checked=false`。哈希只能判断文件内容完全相同，另存或修改过的同源工作簿
仍需按来源分组，避免进入不同集合。
