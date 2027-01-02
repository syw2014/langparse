# 更新日志

本文档记录项目的显著变更。版本区段遵循
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) 与
[语义化版本](https://semver.org/lang/zh-CN/)；下方按日期分组的内容保留发布前开发历史。

## [未发布]

- CLI 会报告不完整的解析和 OCR 问题页。`--strict` 保留输出并在结果不完整时返回 1。
- 增加 `python -m langparse`，按用途整理帮助。单文件 `--output file.json` 默认写 JSON，显式格式优先。误用批量参数或分块配置会在解析前报错。
- 新增 `iter_logical_tables(result)`，保留工作簿源范围并默认合并已确认的跨 Sheet 续表。统一缺依赖时的安装提示。
- 批量 JSON 输出为数组，新增 JSONL。单文件和批量输出防止覆盖源文件，按文件原子写入。
- 批量报告区分部分成功，未采集指标为 null。`--skip-existing` 仅复用上次报告中校验通过的完整结果。
- 新增 `iter_table_views`，支持带类型和源范围的明细记录、DataFrame 与 CSV 导出。
- 新增离线环境检查 `langparse doctor`、文档质量摘要 `result.summary()` 和 CLI `--summary`。
- 批量处理支持递归、包含和排除规则，以及可选的临时错误重试。报告增加质量摘要和尝试次数。
- 批量新增 `--list` 预检选中文件；`doctor` 提示扫描件 OCR 安装方案；`LANGPARSE_CONFIG` 支持指定项目级配置文件。
- 不支持格式与引擎不可用改为按异常类型分类。文档文本中引用的超时字样不再触发重试判定。
- 新增零依赖的 `langparse completion bash|zsh`，按当前 CLI 参数和取值自动生成补全脚本。
- CI 的 Python 3.12 任务增加 67% 最低覆盖率门槛（仅 dev 依赖环境实测 68%）。
- 新增引擎接入契约文档：注册、页与 metadata 义务、类型化错误和接入测试清单。
- Paddle 在本机 DT-OCR 权重与 llama-server 就绪时默认启用区域复核，`--ocr-fallback off` 可关闭。依据为两族样本的召回、误改与清洁页误触发测量。

## [0.1.3] - 2026-12-27

### 调整

- Paddle 默认将缺失的模型下载到 `~/.cache/langparse/paddle`，缓存完整后可离线复用。通过 `--model-dir`、Python 参数 `model_dir`、`LANGPARSE_PADDLE_MODEL_DIR` 或 `engines.paddle.model_dir` 指定目录时，只补齐缺失或为空的文件，保留已有非空文件。可用 `--model-policy require_existing` 禁用下载。

- 0.1.3 的 Python 3.12 发布审计仅放行 Pillow 13.0.0 的 [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)。该问题涉及 ImageMath，发布时尚无修复版本。

## [0.1.2] - 2026-12-27

### 新增

- 新增可选的 Paddle CPU 后端，使用 PP-StructureV3 和 PP-OCRv6 Small 解析本地 PDF。单独安装 `langparse[paddle]` 并指定本地模型目录，默认仍使用 Simple。
- 支持解析和批处理进度回调，CLI 可用 `--progress` 将进度写入标准错误。
- Excel 支持静态 INDIRECT 引用，新增业务行精确率、召回率与验收样本去重检查。

### 修复和优化

- 改进 Excel 分组表头、空行后明细和合并脚注识别，复用样式与共享字符串，减少公式缓存读取和来源校验开销。
- Simple 为扫描表格恢复行列，对疑似错号和重复字形按证据复核，保留初次识别文本。
- DeepDoc 保留跨页来源，复核缺页、混行与缺号。数值冲突时保留原值并标记部分解析。

### 安全说明

- Python 3.12 发布审计仅对 Pillow 13.0.0 的 [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) 作本版例外。该问题涉及 ImageMath，发布时尚无修复版本。安装 `excel`、`all` 等可选依赖会引入 Pillow。Python 3.10 的兼容依赖另有已知风险，建议使用 Python 3.12。

## [0.1.1] - 2026-10-10

### 调整

- PyPI 使用独立简介，前置安装、可运行示例、Workbook Bundle 查询及绝对文档链接。
- 修正仓库 README 的过期发布措辞；解析行为保持不变。

## [0.1.0] - 2026-10-10

### 新增

- 公式、名称、原生 Table 和外部引用事实，保守依赖血缘查询及分析 chunks。
- 图表系列/轴/跨 Sheet 数据来源与图片对象进入结构、渲染和 chunks。
- Workbook Bundle v1、查询、Schema、冻结兼容样例与 `workbook-json` CLI。
- 固定词法/滑动窗口分块、注册表与 CLI；Agent Skill 和接入示例。
- 可选事实真值指标与 Bundle 来源/结构/往返稳定性指标。

- 新增可选 `progress_callback` 与不可变进度事件，覆盖 PDF 页/引擎进度、Excel
  阶段和并发批次完成数；CLI `--progress` 输出到 stderr。未知进度保持空值，
  普通回调异常不影响解析，不增加核心依赖。

### 修复

- 更新五项存在已知漏洞的可选依赖，pypdf 下限提高到 6.19.0。
- 超时类型与原因链分类，图表无法解析引用和读入丢失对象的部分解析诊断。
- 含单引号的 Sheet 引用、单格血缘平方级扫描及 Bundle 缺查询字段校验。
- 全仓 Ruff 与格式门禁统一。

发布范围与验收边界见 [v0.1.0 发布说明](docs/RELEASE_0.1.0.md)。

## [0.1.0rc2] - 2026-09-08

### 新增

- 新增可选 `progress_callback` 与不可变进度事件，覆盖 PDF 页/引擎进度、Excel
  阶段和并发批次完成数；CLI `--progress` 输出到 stderr。未知进度保持空值，
  普通回调异常不影响解析，不增加核心依赖。

- 新增真实样本本地回归脚本：固定源文件 hash，独立核对源事实、分块值与来源引用，
  执行显式语义标注和本地 OCR 检查，并生成源文件与解析结果对照报告。私有数据保持
  Git 忽略；语义差异返回非零退出码，不自动宣称生产就绪。
- 通过 `langparse.__version__` 和 `langparse --version` 统一暴露已安装版本，
  版本号以包元数据为唯一事实源。
- 新增原创 LangParse 标识，提供可缩放 SVG 和 PNG 版本。

### 变更

- 将产品定位明确为两条互补主线：易用的通用文档解析工具集，以及精确、可追溯的
  Excel 结构理解。
- 中英文 README 改为优先介绍安装、快速使用和丰富工作簿结果，不再以引擎对比为主线。

### 修复

- Excel 区域分类、表头边界和行角色识别支持层级编号，子项值及来源引用完整进入分析
  records；显式标注的项目上下文和标题不再混入列名，单个打印页码前可保留多条上下文。
- DeepDoc 表格单元格文字纳入纯文本输出和 OCR 字符数，合并单元格不重复计数。
  本地回归脚本支持使用已有本地权重，显式对照 Simple OCR 与 DeepDoc。

## [0.1.0rc1] - 2026-08-31

### 新增
- 首个公开候选版本：提供零依赖核心解析/分块、复杂多 Sheet Excel 结构重建、PDF 引擎
  路由、批处理、质量 benchmark，以及统一的原文/分块输出。
- Python、CLI 与环境变量均可配置外部 MinerU 拓扑，包括独立的
  `vlm-http-client` server URL 与请求超时。

### 修复
- 兼容 MinerU 3.x 的 `results.<file>.md_content` 与 JSON 字符串形式
  `content_list`，并归一化为页、元素、表格和图片。
- MinerU 请求会显式要求返回 `content_list`，远程调用成功时不再退化为只有 Markdown
  的单个合成页。

### 安全
- 发布流程验证并发布同一份构建制品；DeepDoc 下载固定到不可变的上游模型 revision，
  全部必需权重均按随版本固定的 SHA-256 校验。

## [2026-08-29]

### 修复（Fixed）
- 零依赖核心安装执行 `import langparse` 和 `langparse --help` 时，不再经由工作簿导出或
  歧义评测命令提前导入 `openpyxl`；Excel 和 provider 依赖只在显式选择对应能力时加载。
- GitHub 测试任务改用 uv 项目虚拟环境，不再写入受外部管理的系统 Python；PyPI 工作流
  在发布前强制执行全量测试、lint、format 与构建门。

### 验证（Verification）
- 全量测试 649 passed；130 个 Python 文件的 Ruff lint/format、workflow YAML 与 diff
  whitespace 检查全部通过，锁定依赖的 CI 安装命令成功。
- 全新 wheel 分别通过零依赖 import/CLI 冒烟，以及安装 `excel,model` extras 后对 15-Sheet
  预算工作簿的真实解析。该工作簿重建成功、warning/error 均为 0，并生成 39 个 retrieval
  chunks 与 20 个 analysis chunks，全部保留完整来源引用。

## [2026-08-28]

### 新增（Added）
- 新增显式启用的 Phase 4B OpenAI SDK 工作簿 Adapter、基于环境变量的配置、严格 JSON
  Schema 响应契约、进入 benchmark digest 的 provider identity，以及
  `benchmark-workbook-ambiguity` 评估命令。
- 新增 fail-closed token/cost 熔断器，以及校验完整 artifact 集的、按内容寻址的不可变
  benchmark 报告。

### 变更（Changed）
- Batch 解析不再把模型 credential 混入 engine options，只在工作簿消歧边界传递；CLI
  进程参数不再接受 API Key，secret 统一从环境配置读取。
- 真实模型评估改为对生产严格 decode 后的最终 audit outcome 计分，不再宽松解析原始
  reply。checksum 错误、缺失 usage、缺少显式版本化成本费率、负 usage 和付费无效 retry
  均 fail closed。
- `production_ready` 额外要求 holdout split、至少 30 个 ambiguous cases 和独立的
  operational staging evidence；仓库内置 tuning seed 永远不能完成生产认证。
- 报告重放会比较全部 regular artifacts，`source_root` 必须是相对路径，报告目录名兼容
  跨平台，模型 identity 参与 run digest。
- OpenAI-compatible provider 现在会收到明确的 choice 语义与精确 status 指令，并使用
  零 temperature 和固定 seed。prompt contract 升级为 `region-choice-v2`；包含 `/` 的
  路由模型名仍可审计，全部模型契约版本都参与 benchmark digest。

### 已知限制
- usage 预算是响应后的熔断器，不是账单硬保证：第一次 provider 调用仍可能超过配置预算。
  真实生产放行仍需私有 holdout、staging、隐私、延迟、成本和回滚证据。

### 验证（Verification）
- 全量测试 648 passed；129 个 Python 文件的 Ruff lint 与 format 检查通过，lockfile 与
  whitespace 检查干净，默认离线 CLI 的模型调用数为 0，sdist 与 wheel 均构建成功。
- 使用 OpenAI-compatible 真实服务运行公开 tuning seed：所有响应均 1 次尝试通过严格
  契约，2/2 case 正确，修复 1 个基线错误，引入错误 0，clear sample 误调用 0。由于仍
  缺少 holdout、最低样本数和 operational evidence，系统按预期保持非 production-ready。

## [2026-08-26]

### 新增（Added）
- 新增 Phase 4A 的 typed、调用方显式注入工作簿消歧 Interface：
  `WorkbookDisambiguation.off()`、`.auto(adapter)`、`.required(adapter)`，以及
  `WorkbookStructureModelAdapter` provider port、有界 policy、typed errors、严格
  choice-only 请求/响应契约和进程内 memory cache。
- 新增候选范围内的 region-kind assessment 与模型调用 diagnostics，包含稳定 case/choice
  ID、request/response checksum、cache/attempt/size/outcome，完整的本地
  schema/prompt/rule/validator/privacy provenance、fallback rule confidence 与 validation
  codes；除实测 `elapsed_ms` 外，重复运行的 diagnostics 与真实 ParseService JSON 输出
  保持确定性。
- 新增 `ExcelParser(disambiguation=...)` 和 ParseService/Batch
  `workbook_disambiguation=...` 两条显式注入路径，required typed failure 穿透 service
  边界。

### 变更（Changed）
- 工作簿消歧默认保持 `off`；只有调用方以 `auto` 或 `required` 注入 Adapter 后才会发生
  Adapter、provider 配置、cache 或模型网络工作。默认/off 的 WorkbookIR、Markdown、
  chunks、diagnostics 与非 Excel 路由保持 Phase 3 兼容行为。
- 模型只能提供建议性的 region-kind choice。所有事实仍从 `WorkbookSnapshot` 物化，
  provider confidence 不具备裁决权，coverage、reconstruction、row conservation、
  continuation 与 source-ref validation 仍是强制门。`auto` 本地回退，`required` 对未解决
  的合法歧义抛 typed error。
- 任一 candidate envelope 只要包含公式——包括 candidate refs 未列出的公式单元格或 merged
  child——就在本地判定 unavailable。模型选择按工作簿原子应用：任何选择物化或 tentative
  validation 失败都会回滚所有尝试过的选择，并重新运行 validators。
- 启用配置在 parser/service/batch 间复用私有、线程安全、进程内 cache；`off` 不构造 cache。
  policy 类型严格校验，`max_calls` 约束包括 retry 在内的真实 Adapter 调用，cache hit 零
  调用；Adapter/reply 边界保持 total、错误净化，并递归拒绝重复 JSON member。
- privacy 版本参与 fact 和 request/cache key；canonical 结构特征摘要参与 choice ID。
  package 只导出已文档化的 policy、typed data/error 和 Adapter-facing API，编排 helper
  保持内部使用。

### 已知限制
- Phase 4A 没有内置 production provider Adapter、provider CLI/env 配置、图片/VLM
  路径或第二个领域契约。它证明的是可审计 Seam 的安全性与兼容性，不证明真实模型提高
  了解析准确率；production provider 的效果验收仍属于 Phase 4B。

### 验证（Verification）
- Phase 4A/service focused 门为 236 passed；项目全量为 579 passed。Ruff lint 为
  `All checks passed!`，format 为 `111 files already formatted`，diff whitespace check
  无异常。
- 只读私有工作簿保持 retrieval 39、analysis 20、logical data/total rows 228、accepted
  continuation 0 与 quality `(1.0, True, 1.0)`；`auto` 零 Adapter 请求，structure 和
  Markdown 与 `off` 相同，源文件完整 stat 前后不变。

## [2026-08-25]

### 新增（Added）
- 新增带类型的 OOXML 事实层与基线 `WorkbookIR`，保留原始/显示值、公式与
  缓存值、合并关系、样式指纹、可见性、行列尺寸、打印区域、批注、超链接和
  对象锚点。
- 新增解析覆盖率/重建诊断，以及保持完整源行并携带精确 Sheet/范围 metadata
  的 raw-grid workbook chunks。
- 新增 Sheet 内确定性逻辑表：空白带候选区域、重复打印片段、多行合并表头路径、
  行角色、板块、合计，以及稳定且可追溯到源坐标的标识。
- 新增 Excel 语义 Markdown 与 `table_rows` chunks，携带表格/板块/表头、行、
  物理片段和精确源范围 metadata。
- 新增逻辑表、表单、矩阵、展示文本和明确未分类 raw grid 的确定性区域分类，
  携带可解释置信度/reason codes 与 source-ref validity diagnostics。
- 新增 mixed Sheet 的完整渲染与结构化 chunks（`form_fields`、`matrix_rows`、
  `text_block` 和候选范围内的 `raw_grid_rows`），不再跳过同 Sheet 的其他 Block。
- 新增保守的跨 Sheet 表格续接：高置信相邻表格暴露确定性聚合逻辑视图，
  模糊/拒绝候选仍保持独立并携带可解释诊断。Markdown 和 chunks 仍按源
  Sheet 输出，chunks 携带可重新分组的 metadata。
- 新增公开端到端续接覆盖和只读 15-Sheet 私有工作簿回归：14 个
  LogicalTable + 1 个 TextBlock、零 accepted 续接、质量比率
  `1.0` / `true` / `1.0`，以及 39 个无重复 chunks 与精确的 data/total `row_id` 守恒。
  完整测试套件为 365 个测试全部通过。
- 新增 library、Batch 和 CLI 的 `chunk_profile="retrieval" | "analysis"` API；
  chunks 携带版本化 profile/visibility metadata，analysis 额外提供规范化、可回查
  源坐标的 records。
- 新增 chunk 失败时保留已成功解析结果的行为；只读私有工作簿回归同时证明两套
  profiles 均守恒全部 228 个 data/total `row_id`，且 analysis 的表格 chunks 数
  不多于 retrieval。

### 变更（Changed）
- Excel 结果改为非分页。Sheet 序号仅作为兼容标识，不再注入虚构页码标记。
- OOXML Markdown 与兼容表改用工作表坐标列，不再由 pandas 推断表头，因此
  不会生成 `Unnamed:*`。
- `ParsedDocumentResult` 可直接携带 `structure`、`chunks`、`diagnostics`，JSON
  输出可安全序列化 Excel 原生日期等值。

### 已知限制
- summary/index chunks、图片/图表语义 Block、模型 fallback、富信息 `.xls`/`.xlsb`
  adapter、标准 bundle 输出和生产加固仍属于后续阶段。

## [2026-08-04]

### 新增（Added）
- 基于内容的文件类型路由（`langparse/parsers/sniff.py`）：PDF 和
  OOXML（DOCX/XLSX）文件通过实际字节内容识别，不再只依赖扩展名——
  被改错或重新导出的文件不会再静默路由到错误的解析器。
- 两份 README 新增架构图，并明确"引擎中立编排层"定位：通用引擎和
  垂直/自托管引擎（MinerU，DeepDoc/PaddleOCR 规划中）是平等的可插拔
  对等选项，而不是一个旗舰引擎外挂几个第三方引擎。

### 变更（Changed）
- 文件类型路由改为内容嗅探优先、扩展名兜底，此前是纯按扩展名判定；
  `ExcelParser` 的 csv/workbook 分支同步处理。

## [2026-07-30]

### 新增（Added）
- 语义分块支持按尺寸感知，并端到端接入解析管线。
- `simple` 引擎的扫描件 OCR 兜底（整页图片覆盖 + 文本层稀疏的双重检测），
  以及 benchmark 的保真度评分——文本用词级编辑距离，表格用 TEDS；
  样本没有提供参考输出时报告为"未评分"，而不是默认满分。
- 测试 CI 覆盖 Python 3.10–3.13 并附 coverage，配合 ruff lint/format。

### 变更（Changed）
- 批处理解析统一为单一实现——此前 CLI 的批处理和非批处理路径各自独立。
- 去掉最后一个必需的第三方依赖：`loguru` 替换为标准库 `logging` 模块
  （配合 `NullHandler`）。

### 修复（Fixed）
- 修复分块相关的选项误泄漏进引擎配置的问题；修正表格 token/字符
  预算的度量方式。
- 修复 OCR 识别器在批处理引擎的并发 worker 间共享时的线程安全问题。

## [2026-07-29]

### 变更（Changed）
- 全部解析器统一到同一个 `ParsedDocumentResult` 结构。

### 修复（Fixed）
- 批处理输出文件名冲突（同名但来自不同目录或不同扩展名）、引擎重复
  实例化、以及各条目指标的数据来源问题。
- CLI 和目录展开现在对所有支持的格式生效，而不仅仅是 PDF。
- CSV 单元格渲染（空单元格不再渲染成字面量字符串 `"nan"`）与一处
  metadata 别名问题。

## [2026-06-02] – [2026-06-04]

### 新增（Added）
- `ParseMetrics` 解析指标与 `errors.py` 错误分类，服务于批处理/
  基准测试结果。
- 批处理解析服务（`BatchParseService`）：并发执行、跳过已存在文件、
  JSONL + 汇总输出。
- PDF 质检（`services/quality.py`）。
- 基准测试服务：manifest 驱动的样本执行，产出 JSONL + 汇总报告。
- CLI：`parse --batch/--max-workers/--skip-existing/--metrics` 与
  `benchmark` 子命令。
- `simple` 引擎的 PDF 质量 metadata 与基础表格提取。
- MinerU 运行时自动安装支持。

## [2026-04-16] – [2026-04-18]

### 新增（Added）
- MinerU 引擎集成：远程 API 模式、本地服务生命周期管理、模型目录/
  下载策略控制。
- CLI 与 `AutoParser` 入口；`ParseService` 与 PDF 引擎适配器。

## [2025-11-23]

### 新增（Added）
- 第一个可用版本的库：Markdown、DOCX、Excel、PDF 解析器；第一版语义
  分块器；示例脚本；第一版测试套件。

## [2025-11-03]

### 新增（Added）
- 项目脚手架：README（中英文）、Apache 2.0 许可证、`pyproject.toml`
  打包元数据，以及发布到 PyPI 的 GitHub Actions 工作流。

[2026-08-04]: https://github.com/syw2014/langparse/commits/main
