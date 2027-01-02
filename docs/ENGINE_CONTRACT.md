# 新引擎接入契约

面向贡献者：把一个 PDF 后端接进 LangParse 需要实现什么、保证什么输出形状、哪些 metadata
字段是保留的、哪些是引擎私有的。以现有五个引擎（simple / mineru / deepdoc / paddle / dtocr）
的实际行为为准，引用处给出文件位置。

## 1. 注册与选择

- 可用引擎登记在 `langparse/services/parse_service.py` 的 `ENGINE_MAP`。只有登记的名字才能被
  `--engine` 或 `PDFParser(engine=...)` 选中。
- 有适配器但无工作实现的名字放 `PLANNED_ENGINES`：选择时立即报错并列出可用引擎，
  不允许等到解析中途才抛 `NotImplementedError`（那会浪费用户的配置与模型下载）。
- 引擎类构造收 `settings.resolve_engine_config(engine_name, kwargs)` 的结果，即
  `engines.<name>` 配置与运行时 kwargs 的合并（kwargs 优先）。构造函数声明自己认识的参数，
  其余用 `**kwargs` 吸收忽略（见 `simple.py:35`、`paddle.py:148`），不要对未知键抛错——
  CLI 转发的是通用参数集，不是每个引擎都消费全部。
- 核心 `dependencies = []` 不变。引擎的重依赖只能进可选 extra；缺失时抛 `ImportError`
  并带精确安装命令（`pip install "langparse[<extra>]"`），宿主未配置时保持静默日志。

## 2. process() 与 PageResult

实现 `BaseEngine.process(file_path, **kwargs) -> Iterator[PageResult]`
（`langparse/core/engine.py`）。逐页 yield，允许流式处理大文档。

`PageResult` 字段义务：

- `page_number`：1 起、连续、升序。服务层用 `page_integrity.check_pdf_pages` 对照源 PDF
  页数检查重复、乱序与缺页；引擎不得伪造页、不得重编号。源不可读时（远程服务、缺 pdf
  extra）检查自动跳过，但引擎仍应尽力给出真实页边界。
- `markdown_content`：该页可读 Markdown，必填。
- `plain_text`：纯文本视图。**表格文字必须计入**（2026-09-06 修复过 DeepDoc 漏计），
  否则字符级质检与 OCR 计数失真。
- `tables` / `images`：`StructuredData` 字典列表。表格至少含 `rows`（字符串二维列表）；
  `html`、`bbox`、`cell_boxes_px` 等按需补充。保留来源坐标证据，不要压平合并关系。
- `elements`：`ParsedElement` 列表，标题/段落等版面元素按需产出。
- `metadata`：字典，保留键见下节，其余引擎私有键按第 4 节约定命名。

## 3. 保留 metadata 键（跨引擎一致）

- `ocr_applied`（bool，页级）：该页是否真正依靠 OCR 恢复文本。无条件全页跑 OCR 的引擎
  不得写死 True——应复用 `simple` 的 `needs_ocr()` 启发式逐页独立判定
  （2026-08-09 跨引擎一致性修复，DeepDoc 曾因此使质检永远判"用了 OCR"）。
- `ocr_text_chars`（int，页级）：真正靠 OCR 恢复的字符数；未用 OCR 为 0，不是全文长度。
- 文档级汇总由服务层做（`parse_service.py:493` 的 `any()` / `sum()`），引擎只写页级。
- `ocr_issue` / `ocr_lines`：OCR 兜底失败或部分降级的页级报告；`summary()` 与 CLI stderr
  诊断消费它们。降级时保留原引擎输出并标记，不要丢弃已识别内容。
- 进度：用 `ProgressReporter(path, callback).emit(phase, ...)`（`langparse/progress.py`）。
  percent 是阶段内 0–100，不是剩余时间估计；未知总量保持 None；文件生命周期只在
  `phase='file'` 的 completed/failed 结束。回调异常由 reporter 隔离，引擎不必自保。

## 4. 引擎私有 metadata

私有键以引擎名或功能名命名/嵌套，避免跨引擎撞义。当前清单：

- `dtocr`：复核证据（`bbox`、`candidate`/`otsl`、`accepted`、`differences`、`error`），
  行级在 `ocr_lines[].dtocr`，表级在 `tables[].dtocr`。
- `paddle_html` / `paddle_cell_boxes_px`：整表替换前的 Paddle 原表与原坐标，保留冲突证据。
- MinerU 服务生命周期字段（api_url、backend、server_url 等）只属于 mineru 配置组，
  进程内引擎不要消费这组参数。

新增私有键时在本节登记一行，说明消费方。

## 5. 错误与降级

- 超时抛 `TimeoutError`（或标准超时类型链）；分类靠异常类型与原因链
  （`errors.py:_is_timeout`），**不要靠消息措辞**——ValueError 里引用文档中的
  "timed out" 字样不再被判为执行超时。
- 环境不可用抛 `EngineUnavailableError`；格式不支持抛 `UnsupportedFormatError`；
  缺依赖抛 `ImportError` 带安装命令。批处理重试只认类型化瞬态错误。
- 模型策略遵守 `model_policy`：`require_existing` 禁止任何下载；
  `download_if_missing` 只补缺失或空文件，保留已有非空文件。
- 部分失败保留已产出页并走 diagnostics/`ocr_issue`，不要整篇静默吞掉。

## 6. 接入测试清单

- 跨引擎 OCR 一致性：同一份合成扫描页/原生数字页 fixture 驱动 simple 与新引擎，
  断言 `ocr_applied`/`ocr_text_chars` 判定一致（参照 2026-08-09 的跨引擎测试）。
- 页完整性：多页 fixture 断言页号连续、无重复；缺页场景断言 diagnostics 报告。
- 注册与选择：`ENGINE_MAP` 名字可端到端解析；`PLANNED_ENGINES` 名字立即报错。
- 配置隔离：新引擎不得消费 MinerU 服务组参数；kwargs 转发不串引擎。
- 离线与缺依赖：`require_existing` 下断网可解析；缺 extra 时 ImportError 带安装命令。
- 真实样本冒烟留在本机 Git 忽略目录，不入库私有原件与权重。

## 7. 提交前核对

登记 `ENGINE_MAP` → 构造函数吸收通用 kwargs → 页级保留键齐全 → 私有键登记第 4 节 →
错误类型化 → 第 6 节测试通过 → `ruff check .` 与 `ruff format --check .` 干净。