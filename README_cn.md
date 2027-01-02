<p align="center">
  <img src="https://raw.githubusercontent.com/syw2014/langparse/main/assets/langparse-mark-512.png" alt="LangParse Logo" width="128">
</p>

<h1 align="center">LangParse</h1>

<p align="center"><strong>文档进，结构出。</strong></p>

<p align="center">
  <a href="README.md">English</a>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-blue.svg" alt="Apache 2.0 license"></a>
  <a href="https://pypi.org/project/langparse/"><img src="https://img.shields.io/pypi/v/langparse?include_prereleases" alt="PyPI version"></a>
  <a href="https://github.com/syw2014/langparse/actions"><img src="https://github.com/syw2014/langparse/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
</p>

LangParse 是一个面向开发者的 Python 文档解析工具集，把文档转换为程序、Agent
和数据管道可以直接消费的结构化结果。

项目有两条产品主线：

- **易用的通用文档解析**：用一套可预测的接口处理 PDF、DOCX、Excel、CSV、
  Markdown 和文本，并按需提供分块、批处理、质量检查及可插拔 PDF 后端。
- **更精确、更丰富的 Excel 理解**：保留工作簿事实，识别逻辑表、表单、矩阵、
  文本区域和跨 Sheet 关系，而不是把工作簿直接压平成普通文本。

PDF 和 Word 能力让 LangParse 覆盖完整文档管道；Excel 是项目主动做深、
形成差异化的方向。

---

## 安装

Python 3.10 及以上。按文件类型选一条命令，扫描件的 `ocr` 已包含 PDF 解析依赖。

```bash
python -m pip install langparse                    # TXT、Markdown
python -m pip install "langparse[docx]"            # Word .docx
python -m pip install "langparse[pdf]"             # 可选中文字的 PDF
python -m pip install "langparse[ocr]"             # 扫描版 PDF
python -m pip install "langparse[excel]"           # Excel、CSV
python -m pip install "langparse[excel,docx,ocr]"  # 同时处理以上格式
```

## 快速开始

只装核心包就能运行。示例会创建临时文件，输出 `# 预算` 和一段正文。

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from langparse import AutoParser

with TemporaryDirectory() as folder:
    path = Path(folder) / "notes.md"
    path.write_text("# 预算\n\n核对本季度支出。", encoding="utf-8")
    result = AutoParser.parse_result(path)
    print(result.markdown_content)
```

装好对应依赖后，把 `path` 换成自己的文件路径即可。扫描件也用默认入口，检查
`result.diagnostics.status` 和 `result.metadata.get("ocr_issues", {})` 可以定位漏读页。

> 以下的 `--strict`、输出格式推断、`iter_logical_tables`、`iter_table_views`、批处理改进和 DT-OCR 属于当前源码。
> 使用这些功能请在仓库根目录执行 `python -m pip install -e ".[excel,docx,ocr]"`，按需调整依赖。DT-OCR 另需[本地运行环境](docs/DT_OCR_CPU_2026-12-30.md#使用方法)。

### 离线检查环境与解析质量

在当前源码环境中运行以下命令。默认列出全部检查项，指定格式或引擎后，缺少对应模块或本地模型时返回 1。
检查只读取本地模块和文件信息，不下载模型、不运行推理、不连接远端服务。

```bash
langparse doctor
langparse doctor --format ocr --json
langparse doctor --engine paddle --model-dir ./models
langparse parse scan.pdf --summary --strict --output scan.json
```

Python 用 `result.summary()` 读取字典。CLI 的 `--summary` 将相同内容以 JSON 写到标准错误，
正文保持原格式。查看 `status`、`ocr_issues` 和 `suggestions` 可定位扫描件问题。
Excel 的 `logical_table_count` 按合并续表后的逻辑表计数。无法确定的页数和未测覆盖率返回 `null`。

### 使用 CLI

```bash
langparse parse report.docx
langparse parse scan.pdf --strict --output scan.json
langparse parse budget.xlsx --format workbook-json --output budget.json
langparse parse docs/ --batch --chunk --metrics --output-dir out
```

单文件用 `--output`，批量用 `--batch --output-dir`。默认输出 Markdown，单文件输出名以
`.json` 结尾时自动输出通用 JSON，显式 `--format` 优先。工作簿专用 JSON 需指定 `workbook-json`。
解析不完整时，CLI 在标准错误中提示原因，保留可用内容。`--strict` 让这类任务以状态码 1 退出。
也可用 `python -m langparse parse --help` 查看分组参数。
在 `~/.bashrc` 中加入 `eval "$(langparse completion bash)"` 启用 Tab 补全。zsh 用户把
`langparse completion zsh` 的输出保存为 `fpath` 目录下的 `_langparse` 文件（如 `~/.zfunc/_langparse`）。

### 读取 Excel 逻辑表

对 `.xlsx` 和 `.xlsm`，用下面的方式读取每张逻辑表。同一 Sheet 上的并列表会分别返回，
已确认的跨 Sheet 续表默认只返回一次。要逐个查看原表，传入 `merge_continuations=False`。

```python
from langparse import AutoParser
from langparse.workbooks import iter_logical_tables

result = AutoParser.parse_result("budget.xlsx")
for table in iter_logical_tables(result):
    print([ref.key for ref in table.source_refs], table.confidence)
    print([column.path for column in table.columns])
    for row in table.rows:
        if row.role == "data":
            print(row.source_ref.key, row.values)
```

表单、矩阵和文本区域可在 `result.structure.sheets` 的各个 `sheet.blocks` 中查看。

### 将 Excel 明细导出为记录、DataFrame 或 CSV

`iter_table_views` 只导出明细行，保留空列的位置。多级表头用 ` / ` 连接，重名列自动加序号。
`include_source=True` 添加每行的 `_source_range`，例如 `Styled!C2:D2`。

```python
from langparse import AutoParser
from langparse.workbooks import iter_table_views

result = AutoParser.parse_result("budget.xlsx")
for index, view in enumerate(iter_table_views(result), 1):
    records = view.to_records(include_source=True)
    frame = view.to_dataframe()
    view.to_csv(f"out/table-{index}.csv", include_source=True)
```

默认 `values="typed"` 保留数字等类型，公式读取缓存，缺少缓存时返回 `None`，不重算。
`values="raw"` 保留公式原文，`values="display"` 读取快照显示文本。大表可逐行调用
`view.iter_records()`。用 `view.iter_rows()` 查看源单元格，用 `view.table` 查看表头和合计行。

### 批量处理和增量更新

```bash
langparse parse docs/ --batch --format json > documents.json
langparse parse docs/ --batch --format jsonl > documents.jsonl
langparse parse docs/ --batch --output-dir out --skip-existing --metrics
```

批量输出到终端时，`json` 和 `workbook-json` 返回数组，`jsonl` 每行一个文档。
目录默认只读取当前层，未匹配文件时 CLI 提示并返回 1。单文件和批量解析都会检查源文件冲突，每个文件单独原子写入。

使用 `--output-dir` 时，每份文档单独保存。`batch-results.jsonl` 逐项记录 `success`、
`partial`、`failed` 或 `skipped`，`batch-summary.json` 按状态计数。未收集的指标为 `null`。
`--skip-existing` 依据上一次报告核验源文件内容、参数、LangParse 版本和输出内容。
缺少有效记录、上次结果不完整或输出被修改时会重新解析。更换同路径的模型文件后，去掉该选项强制刷新。

```bash
langparse parse docs/ --batch --recursive --include '*.pdf' --include '*.xlsx' --exclude 'archive/**' --retries 2 --output-dir out
```

`--recursive` 遍历子目录，跳过嵌套的输出目录和目录软链接。`--include` 和 `--exclude` 可重复使用，
不含斜线时匹配文件名，含斜线时匹配相对路径，排除优先。`--retries` 默认为 0，示例最多额外尝试两次，
仅适用于解析时的超时、连接异常和部分临时 HTTP 错误。远端解析可能再次发出请求。
单项报告中的 `attempts` 记录实际解析次数，`quality` 保存已输出文档的质量摘要。
加上 `--list` 只打印选中的文件，不执行解析。

### 更多可选依赖

用 `langparse[excel,model]` 启用可选的模型消歧依赖，用 `langparse[deepdoc]` 安装 DeepDoc。
连接已有远程 MinerU API 只需要核心包。只有需要当前 Python 环境提供并启动本地
`mineru-api` 编排服务时，才安装 `langparse[mineru]`。

### 配置文件

配置按优先级生效：运行时参数、`LANGPARSE_*` 环境变量、JSON 配置文件、默认值。
配置文件默认位于 `~/.langparse/config.json`；设置 `LANGPARSE_CONFIG` 可改用项目级文件。
显式指定的文件不存在时会记录警告并保持默认值。

```json
{
  "default_pdf_engine": "paddle",
  "engines": {"paddle": {"model_dir": "./models", "model_policy": "require_existing"}}
}
```

## 项目状态

当前 GitHub 正式版本为 `0.1.3`。多格式解析、OOXML 工作簿结构化、语义分块、
批处理、质量检查和 CI 已可用。项目仍处于 pre-1.0；各模块的真实完成度和已知缺口
以 [docs/PROGRESS.md](docs/PROGRESS.md) 为准。正式发布范围见 [发布说明](https://github.com/syw2014/langparse/releases/tag/v0.1.3)。

## 为什么选择 LangParse？

多数文档处理业务并不需要又一个复杂平台，而是需要一套容易安装、容易调用，
并且对自身解析边界足够诚实的工具。

Excel 不能沿用 PDF 和 Word 的文本抽取思路。真实工作簿可能包含公式、合并表头、
重复打印片段、表单、矩阵、隐藏行列、批注、链接以及跨 Sheet 延续的表格。直接转成
Markdown 会丢失后续分析无法恢复的信息。

因此 LangParse 把三层信息明确分开：

```mermaid
flowchart LR
    A["文档<br/>PDF · DOCX · XLSX · CSV · MD · TXT"] --> B["简单统一的解析接口"]
    B --> C["可消费结果<br/>Markdown · JSON · chunks"]
    X["Excel / OOXML"] --> F["工作簿事实<br/>单元格 · 公式 · 样式 · 可见性"]
    F --> S["工作簿结构<br/>逻辑表 · 表单 · 矩阵 · 关系"]
    S --> C
    C --> D["业务应用<br/>RAG · Agent · 数据管道"]
```

丰富结构是事实源；Markdown 和检索分块是从结构派生出的视图，而不是结构的替代品。

## 核心能力

- **统一入口**：`AutoParser.parse_result(...)` 为支持的格式提供一致的结果契约。
- **丰富的 Excel IR**：`.xlsx` 和 `.xlsm` 保留坐标、原始值和显示值、公式、
  缓存值、合并关系、样式指纹、可见性、行列尺寸、打印区域、批注、超链接和对象锚点。
- **工作簿语义结构重建**：确定性地区分逻辑表、表单、矩阵、文本和未分类区域，
  同时保留源范围、置信度和诊断信息。
- **通用文档覆盖**：支持 Markdown、DOCX、旧版 DOC、CSV、文本和 PDF；PDF
  默认使用 `simple`，另支持 MinerU、DeepDoc 和可选的 [Paddle CPU 后端](docs/CPU_OCR_CHECK_2026-12-26.md#使用本地-paddle-引擎)。
  单独安装 `langparse[paddle]` 后，用 `--engine paddle` 解析时默认将缺失的模型下载到 `~/.cache/langparse/paddle`，缓存完整后可离线复用。
  可通过 `--model-dir`、Python 参数 `model_dir`、环境变量 `LANGPARSE_PADDLE_MODEL_DIR` 或配置项 `engines.paddle.model_dir`
  指定目录。自定义目录只补齐缺失或为空的文件，保留已有非空文件。若要禁用下载，使用 `--model-policy require_existing`。
  [DT-OCR 本地 CPU 模式](docs/DT_OCR_CPU_2026-12-30.md#使用方法)支持复核 Paddle 疑难区域，也可用 `--engine dtocr` 识别整张表格。本机 DT-OCR 权重与 llama-server 就绪时区域复核默认启用；`--ocr-fallback off` 关闭，`--ocr-fallback dtocr` 强制启用。召回、误改与清洁页误触发证据见[两族测量报告](docs/DT_OCR_AUTO_REVIEW_2027-01-01.md)。
- **下游可直接消费**：统一 Markdown/JSON、带来源引用的 chunks、批处理、指标和质量检查。
- **可选模型辅助**：工作簿消歧必须显式启用；默认路径保持离线、确定性。

### 分块

分块在遵循 Markdown 结构的同时受尺寸预算约束：标题决定分节，节内的块按 `max_chunk_size` 装箱。

```python
SemanticChunker(max_chunk_size=1000, overlap=0, length_function=len)
```

- **`length_function`** 决定尺寸如何计量。默认按字符数，不引入任何依赖；需要按 token 预算时传入分词器的编码函数：
  ```python
  import tiktoken

  encoder = tiktoken.get_encoding("cl100k_base")
  SemanticChunker(max_chunk_size=512, length_function=lambda t: len(encoder.encode(t)))
  ```
- **`overlap`** 默认关闭。它会让内容在向量库中重复存储，因此设计为按需开启。
- **表格**超出预算时按行切分，每一片都重复表头，保证每个 chunk 单独检索出来也可读。
- **代码块**永不切分——切开会留下未闭合的围栏。超长的代码块整块输出，metadata 标记 `oversized: True`。
- 代码围栏内的 `#` 不会被当作标题。

每个 chunk 携带 `header`、`header_level`、`header_path`、`page_numbers` 和 `chunk_index`。

CLI 侧用 `--chunk` 在 JSON 输出中加入 `chunks` 数组（Markdown 输出用 `---` 分隔），并激活 chunk 相关指标：

```bash
langparse parse paper.pdf --chunk --format json
langparse parse docs/ --batch --chunk --metrics --output-dir out
```

### Excel 结构深入

OOXML 工作簿不再被当作分页的 pandas 表格。每个 Sheet 只保留稳定的兼容序号，
结果设置 `paginated=False`，并从同一次解析中提供无损源事实、确定性逻辑表、
覆盖率诊断、语义 Markdown 和带源范围的逻辑表行 chunks：

```python
from langparse.services.parse_service import ParseService

parsed = ParseService().parse_result(
    "budget.xlsx",
    chunk=True,
    chunk_profile="retrieval",
)
analysis_chunks = ParseService().chunk_result(
    parsed,
    chunk_profile="analysis",
)
cell = parsed.structure.snapshot.sheets[0].cells.get("B2")
if cell is not None:
    print(cell.formula)
print(parsed.diagnostics.coverage_ratio)
print([block.kind for block in parsed.structure.sheets[0].blocks])
print(parsed.diagnostics.source_ref_validity_ratio)
for chunk in parsed.chunks[:1]:
    print(chunk.metadata.get("chunk_type"), chunk.metadata.get("source_ranges"))
for chunk in analysis_chunks[:1]:
    print((chunk.structured_payload or {}).get("records"))

cross_sheet_tables = [
    continuation.logical_table for continuation in parsed.structure.table_continuations
]
```

解析器现在可确定性地按空白行/列带拆分独立表格，合并重复打印片段，构造多级
表头路径，识别板块、数据行和合计行，并在不跨板块的前提下按完整逻辑行分块。
候选区域会保守地分类为逻辑表、表单、矩阵、文本或明确的未分类 raw grid，每种
Block 都有带源坐标的 Markdown 和 chunk 路径。`structure.snapshot` 与兼容表仍保留
原始单元格视图。高置信的相邻 Sheet 续表会通过
`structure.table_continuations` 暴露一个聚合逻辑表；证据不足时保持独立，并记录
模糊或拒绝诊断。Markdown 和 chunks 仍按源 Sheet 输出，不复制聚合表；源成员
chunks 可按 `continuation_id` 重新分组。retrieval/analysis 双 chunk profiles 已接入
library、批处理服务和 CLI：`retrieval` 是默认 profile，预算为 1000；`analysis` 的预算
为 4000。两者都保留完整行和精确 source refs；analysis chunks 额外提供规范化、可回查
源坐标的 `records`。同一个已解析结果可通过 `chunk_result()` 重复生成另一套 profile，
无需重新解析，也不会修改其 structure。精确的单元格/公式分析仍应读取
`structure.snapshot`，analysis chunks 不能替代事实层。analysis profile 仅支持 OOXML
workbook 结果；CSV、旧版 `.xls` 和非 workbook 输入继续走兼容路径。旧版 `.xls` 通过 pandas 和 xlrd
读取各工作表的表格数据，缺少完整工作簿事实，结果标记为 `diagnostics.status="partial"`。

```bash
langparse parse budget.xlsx --chunk --chunk-profile analysis --format json
```

#### 可选的工作簿模型消歧

工作簿模型消歧始终需要调用方显式启用。默认模式为 `off`：直接构造
`ExcelParser()`，或调用 `ParseService` 时不传 `workbook_disambiguation`，都不会构造
模型 Adapter/cache、读取 provider 配置或产生任何隐式模型网络请求。

```bash
pip install "langparse[excel,model]"
export OPENAI_API_KEY="..."
export OPENAI_MODEL="gpt-4o-mini"
# 使用 OpenAI-compatible endpoint 时可选：
export OPENAI_BASE_URL="https://example.invalid/v1"

langparse parse budget.xlsx --model --disambiguation auto --format json
```

CLI 故意不接受 API Key 参数，因为进程参数和 shell history 不是 secret store。只有
`--model` 或显式 `--disambiguation auto|required` 才会启用网络；仅设置环境变量不会
自动启用。紧急停用可设置 `LANGPARSE_DISABLE_MODEL=1`。library API 既可以使用内置的
`OpenAIWorkbookStructureAdapter`，也可以注入其他 `WorkbookStructureModelAdapter`。

```python
from langparse.parsers.excel_parser import ExcelParser
from langparse.services.parse_service import ParseService
from langparse.workbooks.modeling import WorkbookDisambiguation

# `adapter` 由调用方提供，并实现 WorkbookStructureModelAdapter。
direct = ExcelParser(disambiguation=WorkbookDisambiguation.auto(adapter)).parse_result(
    "budget.xlsx"
)

strict = ParseService().parse_result(
    "budget.xlsx",
    workbook_disambiguation=WorkbookDisambiguation.required(adapter),
)
```

Phase 4A 只处理 **choice-only 的 region-kind 消歧**：只有本地确定性结果为
unclassified、同时存在至少两个不同 kind 的兼容已登记 choice 时才允许调用。响应只能是
用该 case 已登记 `case_id + choice_id` 的 `selected`，或 `abstained`；不能表达 value、
formula、coordinate、range、header、row role、continuation 或任意结构补丁。provider
上报的 confidence 只进入审计，不能成为接受依据。选中的 kind 仍完全从保留的 workbook
snapshot 物化，并继续经过本地 materialization、coverage、reconstruction、row
conservation、continuation 和 source-reference 验证。

模型选择按整个工作簿原子应用：任何一次选择物化失败，或 tentative workbook 未通过
continuation/结构 validator，都会把所有尝试过的选择恢复为保留的确定性 Block，并重新
运行全部 validator；`required` 会把所有被恢复的 case 都报告为 unresolved。

`auto` 遇到 provider、cache、limit、响应契约、物化或最终验证失败，以及 provider
弃权时，保留确定性本地 fallback 并记录净化后的 diagnostics。`required` 对仍未解决的
合法歧义抛出 `RequiredWorkbookDisambiguationError`，该 typed error 会穿透
`ExcelParser` 与 `ParseService`；没有可调用歧义的工作簿在两种模式下都零调用并成功。

启用的 `WorkbookDisambiguation` 值持有私有、线程安全、进程内 runtime/cache；在
`ExcelParser`、`ParseService` 或 batch 调用间复用同一个值时，已验证 response 可成为
重新 decode 的 cache hit。`off` 不构造 runtime/cache。`max_cases` 限制被考虑的 case，
`max_calls` 则是整个工作簿内实际 Adapter 调用（包括 retry）的硬上限；cache hit 不消耗
调用数。timeout 必须是有限、正数、非 bool 的 real，count/byte limit 必须是精确正整数且
不能是 bool。

候选请求有严格的数据最小化边界：它可以携带目标 Sheet 名和 source range、可见单元格
坐标与 display text、value type、style fingerprint、merge geometry、本地标量特征和已登记
choices；不会携带隐藏 Sheet、公式及其缓存值、批注、超链接、图片、其他区域、credential
或 provider secret。只要完整 candidate envelope 内任一单元格含公式——包括未列入
`candidate.cell_refs` 的单元格或 merged child——整个 case 就在本地判定为 unavailable，
不会投影公式或缓存结果。单元格文本一律视为不可信的 Prompt Injection 数据：Adapter port 不
提供工具调用通道，严格响应字段、request checksum、case/choice membership、大小限制和
本地验证共同阻止单元格指令扩大操作范围；response 任意对象层级的重复 JSON member name
都会被拒绝。diagnostics 不保存 prompt、cell text、原始
reply 或 provider 异常正文。进程内、非持久化 cache 的契约不同且更窄：它只保留已经通过
严格 response decode 的 response envelope bytes，每次命中仍重新 decode 和 validation。
cache 不写磁盘，但 envelope 中由 provider 提供的字符串可能留在进程内存中，直到
持有它的 disambiguation 值及其私有 runtime 被释放。每条 model-call audit 都记录本地
schema、prompt、rule、validator、privacy 版本和确定性 fallback 的 rule confidence；这些
值不采信 provider 输入。

工作簿歧义评估可通过下面的显式命令运行：

```bash
langparse benchmark-workbook-ambiguity \
  samples/workbook_ambiguity/public-manifest.json \
  --output-dir reports/workbook-ambiguity

# 真实 provider evidence 仍需显式启用：
langparse benchmark-workbook-ambiguity private-manifest.json --model
```

报告按 digest 不可变发布，发现缺失或被修改的重放产物时会拒绝覆盖。`production_ready`
还要求 holdout 数据、至少 30 个 ambiguous cases 和独立的 operational staging evidence；
仓库内置的 tuning seed 本身永远不能满足发布门。截图/VLM 属于 Phase 4C，第二个领域契约
属于 Phase 4D。

整份工作簿结构质量使用独立的评测入口，不把模型消歧正确率冒充 Excel 最终精度：

```bash
langparse benchmark-workbook-quality \
  samples/workbook_quality/public-manifest.json \
  --output-dir reports/workbook-quality
```

当前公开 tuning seed 包含 13 份人工标注工作簿，覆盖逻辑表、多表 Sheet、相邻原生表、
无空白列的视觉分区、表单旁注、矩阵、文本、fallback、跨 Sheet 续接、重复打印片段、
图表事实、公式和隐藏 Sheet。报告同时给出
Block precision/recall、表头路径、行角色、表单/矩阵、续接、来源引用、fallback 以及对象
事实/语义覆盖；样本本身还包含命名区域。质量门失败时 CLI 返回 `1`。报告不写入单元格值或标注内容，并把完整真值
digest 纳入不可变 run digest。公开 seed 只用于防回归；生产认证仍需独立的私有 holdout。

成本熔断不会根据模型名猜测价格。library 调用方设置 `max_cost_usd_per_workbook` 时，必须
同时在 `WorkbookModelPolicy` 中提供 `input_cost_usd_per_million`、
`output_cost_usd_per_million` 和稳定的 `cost_pricing_version`。这些费率应来自实际部署的
provider 合同；OpenAI-compatible endpoint 也遵循同一规则。

Phase 4B 已提供可选的 OpenAI SDK Adapter、基于环境变量的 provider 配置、严格结构化
响应契约、基于已上报 usage/cost 的熔断，以及不可变评估报告管线。这是一条可用的
provider 路径，但本身不等于生产效果证据：放行仍需要有代表性的私有 holdout、staging
延迟/成本/故障模式证据和 provider 隐私审查。token/cost 预算会在已上报 usage 达到限制后
阻止 retry 或后续调用，但无法阻止第一次 provider 调用本身越界，因此它是熔断器，不是
账单硬保证。

summary/index chunks、富信息 `.xls`/`.xlsb` adapter、图片/图表语义 Block、标准 bundle
输出和进一步生产加固仍待后续实现；截图/VLM 属于 Phase 4C，第二个领域契约属于 Phase
4D，分隔文本和旧版输入目前继续走兼容 adapter。

### 扫描件

`simple` 引擎在识别出某页实为图片时会降级到 OCR。触发条件是**整页图片覆盖**与**文本稀疏**同时成立——扫描件往往带水印，而水印文本足以越过任何"低到不会误伤稀疏正文页"的阈值，因此单看文本长度不可靠。

```bash
pip install "langparse[ocr]"
```

```python
PDFParser(engine="simple", enable_ocr=True, ocr_min_chars=500)
```

走了兜底的页会在 metadata 里报告 `ocr_applied` 与 `ocr_text_chars`，并汇总进 `ParseMetrics`。未安装 `rapidocr_onnxruntime` 时解析不会失败，只是该页保留原有的文本层。

当扫描页没有原生表格时，Simple 会复用 OCR 坐标与可见表格线恢复连续、列边界一致的区域。
`page.tables` 中的 `source="ocr_grid"` 表示推断出的表格，`x_edges_px` 和
`y_edges_px` 记录相对于 `image_size_px` 的边界。跨列标题、签章等未归入表格的文字仍保留在正文。
`sequence_anomalies` 列出首列连续编号中可疑的跳号和空缺，行列从 1 开始。内置 RapidOCR
对每页最多 8 个可疑编号分别裁图识别两次。两次高置信度结果与邻行编号一致时，更新表格和
Markdown。原值、复读记录和修正值分别见 `observed`、`cell_ocr` 和 `corrected`。
缺号复读仍为空或仅得到低置信度的非数字片段时，可按双倍分辨率复查，记录在 `detail_ocr`。
对同页两个不同上下文中重复出现的疑似错字，内置 OCR 会比对标题字形、左侧偏旁和本机中文字体。
证据一致才更正，详情见页面 `metadata["glyph_checks"]`。缺少可用字体时跳过字形复核。
页面 `plain_text` 保留初次识别结果。自定义 OCR 不会被重复调用。
OCR 不可用或没有识别到文字时，`parse_result()` 会标记 `partial`，并在
`metadata["ocr_issues"]` 记录问题页码。显式关闭 OCR 时保留原有文本层。

DeepDoc 按源页保留跨页表格片段。缺页时会尝试提取原页文字或进行本地 OCR。
仅恢复文字的结果标记为 `partial`，可通过 `metadata["page_recovery"]` 查看页码、方法和失败原因。
对扫描件中疑似混行或末行缺号的三列表格，DeepDoc 会用原页 OCR 网格复核。
页面 `metadata["table_row_checks"]` 记录核对结果。数值冲突时保留 DeepDoc 原值并标记 `partial`。

### 度量解析保真度

质检度量的是结构：页数、有没有表格。它不回答内容是否**正确**。要度量后者，给 benchmark 样本提供参考输出：

```json
{
  "id": "report-01",
  "path": "samples/report.pdf",
  "expected_markdown": "samples/report.expected.md",
  "expected_tables": [[["Header A", "Header B"], ["1", "2"]]]
}
```

- **文本**按词级归一化编辑距离评分。用词而非字符，是因为重排的换行不算错误，而漏词算。
- **表格**按 TEDS 评分。单元格替换的代价取二者的字符级归一化距离，因此错字比错值得分高，而丢一整行比改一个单元格代价更大。

没有提供参考输出的样本会被报告为**未评分**，而不是满分。

### MinerU 运行时

LangParse 现在可以通过 `mineru-api` 调用 MinerU。你可以传入 `api_url` 连接已有服务，也可以省略 `api_url` 让 LangParse 尝试启动本地 `mineru-api` 并在当前解析任务结束后关闭。若该 API 通过独立 vLLM 服务完成推理，再传入 `backend="vlm-http-client"` 与 `server_url`；它们会作为 `/file_parse` 表单字段发送，这条远程路径不需要安装本地 `[mineru]` extra。

如果当前 Python 环境没有安装 `mineru-api`，可以传入 `--auto-install-runtime` 或 Python 参数 `auto_install_runtime=True`，LangParse 会先在当前环境中安装配置的 MinerU runtime 包，再启动本地服务。

第一阶段产品化重点是 PDF 解析质量和 RAG 可用性：表格 Markdown、页码引用、多列布局风险、OCR 指标、页眉页脚过滤统计、图像/图表 metadata，以及批量解析耗时和页数/秒。

使用形态如下：

```python
from langparse import AutoParser

doc = AutoParser.parse(
    "paper.pdf",
    engine="mineru",
    api_url="http://mineru.example:25820",
    backend="vlm-http-client",
    server_url="http://vlm.example:21670",
    request_timeout=900,
)
```

```python
from langparse import AutoParser

cpu_doc = AutoParser.parse(
    "paper.pdf",
    engine="mineru",
    device="cpu",
    download_dir="./downloads",
)
```

### CLI 示例

CLI 支持全部格式，不限于 PDF。`--engine` 仅对 PDF 生效，其他格式自动路由到对应解析器：

```bash
langparse parse report.docx --format json
langparse parse notes.md --output notes.out.md
langparse parse mixed_folder/ --batch --output-dir out --metrics
```

支持的扩展名：`.pdf`、`.docx`、`.doc`、`.xlsx`、`.xlsm`、`.xls`、`.csv`、`.md`、`.txt`。
批处理的目录展开会全部识别；不支持的文件以退出码 2 和单行错误信息结束。

PDF 出现缺页、重复页码、越界或乱序时，单文件 CLI 返回 2，保留已有输出文件。
批处理继续处理其他文件，任一文件失败时返回 1，并在 stderr 输出失败原因。
Python 调用方可以用 `parse_result()` 读取部分结果及 `metadata["page_integrity"]`。
无法读取源页数时，只能检查已返回的页码，末尾缺页可能无法发现。

单文件解析：

```bash
langparse parse paper.pdf --engine mineru \
  --api-url http://mineru.example:25820 \
  --mineru-backend vlm-http-client \
  --mineru-server-url http://vlm.example:21670 \
  --mineru-request-timeout 900 \
  --format json
```

本地缺少 MinerU runtime 时自动安装：

```bash
langparse parse paper.pdf --engine mineru --auto-install-runtime --device cpu --format json
```

批量解析：

```bash
langparse parse docs/ --engine mineru --batch --output-dir out --format json
```

带指标的批量解析：

```bash
langparse parse docs/ --engine mineru --batch --output-dir out --format json --max-workers 4 --skip-existing --metrics
```

产品可用性 benchmark：

```bash
langparse benchmark samples/public.example.json --engine mineru --output-dir reports --max-workers 2
```

benchmark 报告会记录成功率、耗时、页数/秒、表格数量、OCR 指标、多列顺序告警、页眉页脚过滤数量，以及图像/图表 metadata 覆盖情况。

### 解析进度（v0.1.0）

`AutoParser`、`ParseService` 和 `PDFParser` 的解析调用支持可选的
`progress_callback`。回调接收不可变的 `ProgressEvent`，默认不输出进度、不增加依赖。

```python
from langparse import AutoParser, ProgressEvent
from langparse.services.batch_service import BatchParseService


def on_progress(event: ProgressEvent):
    print(event.source, event.phase, event.state, event.percent)


result = AutoParser.parse_result("budget.xlsx", progress_callback=on_progress)
batch = BatchParseService().run(
    "docs/",
    output_dir="out",
    progress_callback=on_progress,
)
```

事件字段为 `source`、`phase`、`state`、`completed_units`、`total_units`、`unit`、
`percent` 和 `message`。`percent` 是当前阶段的 0–100 百分比，未知时为 `None`，
不表示剩余时间。文件结束以 `phase="file"` 且 `state="completed"/"failed"` 为准；
成功返回的结果仍可能带有 `partial` 质量诊断。`file` 完成涵盖解析及请求的分块，
不涵盖调用方后续导出/落盘。

- Simple PDF：报告 `parsing` 阶段已处理/总页数，`unit="pages"`。
- DeepDoc：转发内部解析进度；其百分比来自引擎阶段权重或页面批次，达到 100 后仍需
  渲染结果。首次模型准备、等待解析锁期间只报告准备状态。
- MinerU：报告服务准备、远程解析等待、结果组装阶段；远端内部进度未知。
- Excel：报告事实提取 `extracting`、结构装配 `assembling`（包含可选模型消歧）、
  渲染 `rendering`；CSV/旧版 Excel 为提取、渲染两阶段。
  直接调用 `ExcelParser.parse_result(..., progress_callback=...)` 也能获得这些阶段；
  统一的 `file` 生命周期由 `AutoParser`/`ParseService` 提供。
- 批处理：`phase="batch"`、`source=""`、`unit="files"`；按实际完成顺序通知，
  返回结果仍按既有的文件路径排序排列。成功、部分成功、失败、跳过都计入已完成数量。
  每项处理完毕另发 `batch_item`，包含该文件的 `source` 和
  `completed`/`partial`/`failed`/`skipped` 状态，涵盖该项输出写入。
  汇总 `completed` 表示批次处理及报告写入结束，逐项结果仍可能失败；异常退出报告
  `failed`。空批次为 0/0，百分比未知。

回调同步执行，应保持简短。批处理会串行调用同一次运行的回调，但执行线程可能不同；
GUI/异步应用应转交自己的事件循环。同一回调用于多个独立运行时，由调用方协调线程。
普通回调异常仅通过标准日志记录异常类型，不改变解析结果。该接口不提供后台任务、
持久化任务 ID、取消、心跳或 HTTP 查询；应用可用事件维护自己的任务状态。

CLI 加 `--progress` 后逐行写入 stderr，stdout 继续输出 Markdown/JSON：

```bash
langparse parse budget.xlsx --format json --progress > result.json
langparse parse docs/ --batch --output-dir out --progress
```

## 🛠️ 本地开发与测试

LangParse 使用 [`uv`](https://github.com/astral-sh/uv) 管理环境和依赖。仓库内的 `.venv` 由 uv 管理，**不含 `pip`**，因此请统一通过 `uv run` 运行命令（直接用 shell 里的 `pip`/`python` 可能指向其他解释器，例如 Anaconda）。

### 准备环境

```bash
# 按 uv.lock 安装全部依赖（含开发/测试）
uv sync --all-extras

# 或按需安装
uv sync                      # 仅核心（无第三方依赖）
uv pip install -e ".[pdf]"   # PDF 解析（pdfplumber）
uv pip install -e ".[docx]"  # Word 解析（python-docx）
uv pip install -e ".[excel]" # Excel 解析（pandas + openpyxl + xlrd）
uv pip install -e ".[model]" # 可选 OpenAI 工作簿消歧
uv pip install -e ".[ocr]"   # OCR（rapidocr_onnxruntime）
uv pip install -e ".[mineru]" # MinerU API（本地推理后端需显式选择）
uv pip install -e ".[deepdoc]"# DeepDoc 运行时（OCR/版面/表格 ONNX 权重，首次运行下载约 100MB）
uv pip install -e ".[all]"   # 以上全部
```

> 注意：核心安装**没有任何第三方依赖**。PDF/DOCX/Excel 解析需要上面对应的可选依赖；未安装时会抛出指明缺失包名的 `ImportError`，而不是崩溃。`pip install -e ".[dev]"` 即可跑通测试套件。

### 运行测试

```bash
uv run pytest -q
```

### 本地冒烟测试

仓库自带可直接使用的示例输入：

```bash
# Markdown 解析 + 语义分块（无需额外依赖）
uv run python examples/basic_usage.py

# 解析你自己的 PDF（需要 [pdf] 可选依赖）
uv run langparse parse your.pdf --engine simple --format json

# 用自带清单运行 benchmark
uv run langparse benchmark samples/public.example.json --engine simple --output-dir reports
```

仓库自带 `samples/public.example.json`（benchmark 清单模板）。`data/` 用于存放本地测试文档，已被 git 忽略，需要自备。

## 📝 引用 LangParse

如果您在您的研究、产品或出版物中使用了 LangParse，我们非常欢迎您的引用！您可以使用以下 BibTeX 条目：

```bibtex
@software{LangParse_2026,
  author = {syw2014},
  title = {LangParse: A developer-friendly document parsing toolkit with source-grounded Excel understanding},
  month = {September},
  year = {2026},
  publisher = {GitHub},
  url = {https://github.com/syw2014/langparse}
}
```

## 💬 联系方式

如有问题、功能请求或错误报告，建议在 GitHub 仓库中**提交 Issue**。这样便于公开讨论，也能帮助其他可能有相同问题的用户。

## 📋 更新日志

变更记录见 [CHANGELOG_cn.md](CHANGELOG_cn.md)（[English](CHANGELOG.md)），包含版本发布说明和按日期保留的开发历史。

## 📄 许可证

本项目采用 [Apache 2.0 许可证](https://www.apache.org/licenses/LICENSE-2.0)。
