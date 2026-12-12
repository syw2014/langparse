# Excel 首次独立验收记录（2026-12-12）

[微软 Power BI 官方财务示例](https://learn.microsoft.com/en-us/power-bi/create-reports/sample-financial-download)
首轮通过 15 项门槛，失败 0 项。700 条明细的源范围全部匹配，没有重复输出。
这是微软提供的教学工作簿，覆盖单工作表、单层表头和原生 Excel 表格。它的结果不能推算复杂工作簿的准确率。

## 先标注，再解析

从[微软下载地址](https://go.microsoft.com/fwlink/?LinkID=521962)获取原始 xlsx，
保存为 `samples/private/independent-ms-20261212/financial.xlsx`。使用 openpyxl 直接读取源表，
核对表定义、首尾行、每行非空列数、公式与可见性后，独立写入同目录的 `holdout.json`。
原文件和清单只在本机保存。

- 唯一可见 Sheet 为 `Sheet1`，原生表格 `financials` 占 `A1:P701`。每行都有 16 个非空单元格。
- 第 1 行为表头。以 A 至 P 列首行文本去掉首尾空白后的结果为单层表头路径。原生表格列名保留原文，包括 J1 中 Sales 前的空格。
- 第 2 至 701 行按每行 A 至 P 的范围标为 data。无汇总行、公式、名称定义、绘图对象和跨表续接。
- 要求 14 项正向指标均为 1，fallback 比例为 0。清单冻结后只运行一次质量评测。

两份公开 tuning 清单与五份本机回归清单去重后共 25 个文件哈希，与本次文件无重合。
仓库内也未找到该示例名称的使用记录。哈希检查无法排除同源文件经编辑或另存的情况。
此后若用该样本调试，应将其纳入回归集。

## 首次运行结果

使用本地工作区（基于 `b1cc76a`，含未提交变更），包版本 0.1.1，指标 schema v3。命令退出码 0。

| 比对内容 | 结果 |
| --- | --- |
| 区块精确率、召回率 | 均为 1 |
| 表头路径准确率、行角色 F1 | 均为 1 |
| 业务行精确率、召回率 | 均为 1 |
| 源引用完整性、有效性、单元格覆盖率 | 均为 1 |
| 原生表格准确率、Sheet 可见性准确率 | 均为 1 |
| Bundle 来源完整性、结构召回率、往返稳定性 | 均为 1 |
| fallback 比例 | 0 |

本次没有逐格核对金额。覆盖率只衡量源单元格有没有被结构覆盖。
报告中公式、名称定义、依赖指标为 1，反映源表与输出都为空，不能用于证明公式解析能力。
表单、矩阵、对象与跨表续接未评分。

## 本机复核

以下命令依赖冻结清单与原始样本。对后续代码运行时需使用新的输出目录。

```bash
.venv/bin/python -m langparse.cli eval-workbook \
  samples/private/independent-ms-20261212/holdout.json \
  --exclude-manifest samples/workbook_quality/public-manifest.json \
  --exclude-manifest samples/workbook_ambiguity/public-manifest.json \
  --exclude-manifest samples/golden-acceptance.local.json \
  --exclude-manifest samples/golden-regression.local.json \
  --exclude-manifest samples/real-regression.local.json \
  --exclude-manifest samples/golden-gXF6T6B.local.json \
  --exclude-manifest samples/budget-golden-fixes.local.json \
  --output-dir reports/workbook-quality/independent-ms-20261212
```

| 证据 | SHA-256 |
| --- | --- |
| 原始工作簿 | `c3f17156ab7c192571ecfc742e88c16a4b7243a4d4b4a420fcb68dec44e10196` |
| 清单文件 | `fcc56b7b8b330b455bd896b9f85226ef52adc1b8a70bfef764d852240a43ea4e` |
| 排除集合摘要 | `579a86ad2f6c26970356c0756bd4f6799e2f19ef6dc32e6d83d956cdadff026b` |
| 本次运行摘要（输出子目录名） | `42fd2442baf37b36c20ec92f4c5c4fab35adce0121657417a1115d90a1169b37` |

## 美国人口普查局合并表头样本

从[美国人口普查局官方目录](https://www2.census.gov/programs-surveys/popest/tables/2020-2023/state/totals/)
下载 [NST-EST2023-POP.xlsx](https://www2.census.gov/programs-surveys/popest/tables/2020-2023/state/totals/NST-EST2023-POP.xlsx)。
该文件与上述 25 个哈希均不重合。使用 openpyxl 独立读取源表，在 LangParse 首次解析前固定 65 项语义断言。
本次采用局部断言工具，按工具约定使用 `split=regression`，未计入前面的整簿质量分数。

源表前两行为说明与标题。第 3–4 行为双层表头，A、B 各自纵向合并，C 至 F 共用一个横向合并的上层表头，
下层为 2020 至 2023 年。第 5–60 行为人口记录，第 61 行留空，第 62 行为波多黎各，第 63–68 行为脚注。
冻结断言覆盖 6 列表头路径、2 行表头角色、57 行数据角色。

**首轮失败。** 357 个非空单元格、11 个合并范围的事实对照无差异。
A1:F60 被识别为表单，其中 2020 被当作字段名、2021 被当作值。A62:F68 未分类。
65 项人工断言全部失败。加上自动检查后，68 项共失败 66 项，通过的 2 项为无重复范围、无模型调用。
analysis 只有第 62 行范围匹配，其角色为 raw，实际 57 条数据均未形成逻辑表业务记录。
解析诊断仍为 success，覆盖率为 1。该例说明只看事实覆盖率和两套分块的内部一致性会漏掉整表误判。

- 工作簿 SHA-256 为 `aec49456a006a06bdaba1ec90f032e0412617da40cdda26709074fbc6bb528e6`。
- 冻结清单 `samples/private/independent-ms-20261212/census.json` 的 SHA-256 为 `ac2b181e6148037ee182b5c02c67cd99a256489c70073224806ed4ff78d70455`。
- 首轮结果保存在 `reports/real-samples/independent-census-20261212/summary.json`，命令退出码 1。

```bash
.venv/bin/python -m scripts.verify_real_samples run \
  --manifest samples/private/independent-ms-20261212/census.json \
  --output-dir reports/real-samples/independent-census-20261212
```

同一轮使用适配器文件 SHA-256 `fe73fc6e598d848e78acf3f4a4b9c4fb97d892e07cb2fc2d10cb2fc987dbeb8f`
复验微软样本，15 项门槛仍全部通过，产物在 `reports/workbook-quality/independent-ms-20261212-adapter/`。

## 修复后的复验

按原始清单复验，州级报表的 68 项检查全部通过，分析结果完整保留 57 条明细，
包括空行后的波多黎各。说明和标题分别保留，说明在 Markdown 中只显示一次。
表格范围为 A1:F62，末尾脚注独立保留。复验报告位于
`reports/real-samples/census-fix-2/index.html`。该文件已参与修复，后续按回归样本使用。

## 加州县级人口报表

另从[美国人口普查局县级数据目录](https://www2.census.gov/programs-surveys/popest/tables/2020-2023/counties/totals/)
下载 [co-est2023-pop-06.xlsx](https://www2.census.gov/programs-surveys/popest/tables/2020-2023/counties/totals/co-est2023-pop-06.xlsx)。
此文件与州级报表属同一模板系列，正文与脚注之间没有空行。先用 openpyxl 检查源工作簿、
对比已有公开与本机清单的哈希，再冻结 67 项标注。首次运行共 70 项检查，全部通过。
第 5 至 63 行为加州和各县的数据，第 64 至 69 行的脚注独立保留。

- 工作簿 SHA-256 为 `122c9117a35338fc181f8e368b76b458ed0f6d356fd7224865a83995c7d5c1d4`。
- 清单 `samples/private/independent-ca-20261212/ca.json` 的 SHA-256 为 `791487a034dc965daca3a437d035e18f32f54833eeda28447b3dc9ef4c1ac208`。
- 首次结果在 `reports/real-samples/ca-independent/index.html`。

## 逐格核对分析结果

补充复核以 openpyxl 的 data_only 视图为源，日期和时间转 ISO 字符串，其余值转字符串。
逐行核对 analysis records 的 data 行号、工作表名称、完整行范围和每个值。
微软财务表 700 × 16、州级表 57 × 6、县级表 59 × 6，共 816 行、11,896 个值，差异 0。
核对结果在 `reports/excel-speed/value-check.json`。这些样本只覆盖两类布局。

## 大表性能对照

使用本轮优化前保留的源码和本轮最终源码。两版在独立进程读取相同的 10 万行、5 列合成表，
每行带一个乘法公式。计时范围为 `ExcelParser.parse_result`，不含生成、分块和事后核对。
每次逐行检查 10 万条数据、10 万个公式及 50 万个来源坐标，均通过。

| 顺序 | 代码 | 耗时（秒） | 进程 CPU 时间（秒） | 峰值常驻内存（MiB） |
| --- | --- | ---: | ---: | ---: |
| 正向 1 | 优化前 | 19.908 | 18.629 | 1009.36 |
| 正向 2 | 优化后 | 23.479 | 21.708 | 544.92 |
| 反向 1 | 优化后 | 22.229 | 21.477 | 540.89 |
| 反向 2 | 优化前 | 60.345 | 43.886 | 608.02 |

两轮对照的优化版内存峰值均较低，耗时一轮慢、一轮快，本机负载波动明显。
另一次高负载运行中，优化版 5 万行耗时 34.249 秒，10 万行耗时 90.268 秒。
两次对照的原始结果保存在 `reports/excel-speed/compare-100000.json` 和
`reports/excel-speed/compare-100000-reverse.json`，不可将单轮耗时当作服务承诺。

范围引用的循环依赖检测改用行列索引，减少逐条扫描。上述合成表只包含单格乘法引用，
范围公式的收益应单独评估。原有 7 份回归文件 10,971 项语义检查全部通过，
报告位于 `reports/golden-acceptance/2026-12-12/optimized-excel/index.html`。
