# 中英文 PDF 解析候选 CPU 验证（2026-12-26）

## 运行范围

在 Apple M2 Pro、16 GiB、macOS arm64 上进行本地推理。每个候选配置 4 个 CPU 线程。只验证页图输入、真实输出和表格结构。原始文件保存在本机，未通过云端识别。模型和隔离环境放在 Git 忽略的 `reports/cpu-p0/`，未改项目依赖或默认引擎。

| 候选 | 版本及加载方式 | 运行边界 |
|---|---|---|
| [百度](https://github.com/PaddlePaddle/PaddleOCR) | PaddleOCR、PaddleX 3.8.0，PaddlePaddle 3.3.1，PP-StructureV3，主流程和表格均用 PP-OCRv6 Small | 开启区域、版面、文字、表格，关闭页面预处理、公式、图表、印章。11 个模型目录约 902 MiB |
| [小米](https://github.com/xiaomi-research/Xiaomi-OCR-0) | [社区 Q8_0 + F16 视觉投影](https://huggingface.co/prithivMLmods/Xiaomi-OCR-0-GGUF/tree/56526c91071fc46988e9083bd6aa4c673e5b473d)，共约 990 MiB | 官方整页提示词，输出 Markdown 和 OTSL，未加区域检测器 |
| [阿里](https://huggingface.co/ATH-MaaS/OvisOCR3) | [社区 Q8_0 + F16 视觉投影](https://huggingface.co/michalland/OvisOCR3-GGUF/tree/7be644a312005c3a55e2c826aee985a5c93d06b2)，共约 970 MiB | 官方 document_markdown 提示词，输出 Markdown 和 HTML 表格 |
| [字节](https://github.com/bytedance/Dolphin/tree/v1.5) | [Dolphin 1.5 官方权重](https://huggingface.co/ByteDance/Dolphin-1.5/tree/0fe42a93fa2a8f7b537606710ea45ad8b2b0f349)，约 759 MiB | PyTorch FP32，先识别版面，再按块生成正文与表格 |

两个 GGUF 模型使用 llama.cpp b12359，校验权重 SHA-256，绑定回环地址，关闭 GPU 层、视觉投影、算子及 KV 卸载。温度 0，禁用思考。单页上下文 8192，最多生成 3072 tokens。结果仅适用于这些量化文件、提示和运行参数。

## 样本及核对方式

- 先对照 `samples/real-regression.local.json` 中的 SHA-256 核验两份 PDF。使用 PDFium 以 2 倍比例渲染，标准文件取第 1、5 页，竣工报告取第 1 页。
- 首轮在原渲染尺寸并发运行，小米和阿里在约 200 万像素的竣工报告上等待超过两分钟后中止，未获得这两路的原尺寸真实页结果。复测使用等比例缩小至长边 896 像素的相同扫描页，小米和阿里依次运行。另用 1000 × 540 合成中英结算单，保持原尺寸。
- 沿用清单里的 7 项文本和 2 项表格存在性要求。对外部模型结果用独立脚本按 Unicode NFKC 和去空白后的文本匹配，表格要求有可解析的行。另外检查英文标题、合成表 9 格以及第 5 页序号 14 至 38。命中不代表整张表正确。
- 临时脚本 `score.py` 的附加关键词“氟化物”录入有误，原图第 32 项为“氯化物”。保留该脚本和原始结果供追溯。以下 9 项只取自既有清单，见 `audit.py`。
- 测试过程中存在并发负载。各页为单次墙钟耗时，包含相应调用的预处理及解码，不含 PDF 渲染和进程启动。没有在这组条件下重跑 DeepDoc。不可据此推断稳定吞吐量或整体准确率。

## 同图复测结果

**建议优先试接百度作为 CPU 后端，阿里作为跨页表格候选，保留 DeepDoc 作对照。** 这四套方案在本机均能完成纯 CPU 推理。百度耗时最短，能保留文字框；阿里能恢复跨页表格，但合并操作也会保留初次识别的错误。小米和字节在本轮没有体现出足以替代前两者的优势。

下表单位为秒，按每页计时四舍五入。每行使用同一组四张图。扫描件缩放，合成图保持原尺寸。百度计入首次表格子流程初始化，字节对封面文字块限制最大长度 128。

| 方案 | 中英结算单 | 标准封面 | 标准表格 | 竣工报告 | 四图合计约 | 标准表连续序号 |
|---|---:|---:|---:|---:|---:|---|
| 百度 | 10.44 | 9.12 | 31.60 | 10.37 | 62 | 24/25，缺 38 |
| 字节 | 19.97 | 30.93 | 55.65 | 27.98 | 135 | 25/25 |
| 小米 | 27.91 | 34.08 | 50.41 | 50.30 | 163 | 25/25 |
| 阿里 | 32.54 | 25.15 | 83.46 | 33.87 | 175 | 25/25 |

四套均命中既有 9 项要求、英文标准标题和中英文结算单全部 9 个单元格。按标准第 5 页原图逐行核对 20 个纯数字限值，按序号匹配末列，四套均为 20/20。核验序号为 14、15、17–23、27–37，不含文字说明或区间。原图中 **0.2 对应铝**，阿里输出为铅，数值检查无法捕获这一错误。

| 方案 | 原图核对发现的错误 | 对接影响 |
|---|---|---|
| 百度 | 第 38 项数值仍在，序号为空。第 36 项“指数”变成“推数”，总 α 被读成“总。” | 保留序号异常检测和局部复读，不能仅凭相邻编号自动补写 |
| 字节 | “溴酸盐”变成“溴酰盐”，“放射性指标”变成“废射性指标” | 需检测生成重复和截断，保留分块坐标 |
| 小米 | 第 16 项“三卤甲烷”变成“三溴甲烷”，第 37 项“氨”变成“氯” | OTSL 网格完整仍需核对单元格含义 |
| 阿里 | 第 22 项“铂钴”变成“铅钴”，第 27 项“铝”变成“铅” | Markdown 模式未提供逐单元格源坐标，需另外关联原页证据 |

### 阿里跨页表格

按[官方跨页提示](https://huggingface.co/ATH-MaaS/OvisOCR3/blob/main/prompts/crosspage_table.txt)输入标准 PDF 第 4、5 页的两张缩放页图和各自解析的 Markdown。第 4 页 49.61 秒，第 5 页复用本轮 83.46 秒的结果，合并另用 104.24 秒。三步累计约 237 秒。

返回一个 HTML 表格，局部来源页码为 `[1, 2]`，对应原文件第 4、5 页。序号从 1 到 38 连续，无重复。与逐页输出相比，9 行仅改变上标的 LaTeX 花括号，其余编号行一致。第 27 项仍为“铅”。本次仅验证一对确实续接的表格，尚未评估相邻独立表的错误合并率。

### 原尺寸和异常记录

- 百度原尺寸三张真实页均通过既有 9 项，仍漏第 38 项序号。第一次合成图耗时含模型下载，已排除在上表外。
- 字节原尺寸封面默认生成未完成，限长重试只返回 5 个块，含无关重复文字，缺发布机构和实施日期。复测改为只限制封面文字块，版面长度恢复默认，缩小后 3 项均命中。尺寸和限长策略同时变化，不能单独归因。首张合成表的输出目录缺失，经原始推理记录重放恢复。
- 以上结果未包含完整 PDF 到 LangParse 结构化结果的适配验收。英文仅覆盖标题、标签与混排表格，尚不能推断整页英文文档效果。

## 本地证据

在项目根目录执行以下命令可从已保存的原始输出复核，不需要重新下载权重或推理。数据与模型只在本机可用。

```sh
cd reports/cpu-p0
../../.venv/bin/python audit.py
../../.venv/bin/python limits.py
../../.venv/bin/python check_merge.py
```

同图比较读取 `baidu/reduced/`、`dolphin/reduced/`、`xiaomi/*.json` 和 `ovis/*.json`。汇总为 `audit.json`，跨页差异为 `ovis/merged-audit.json`。模型和隔离环境合计占本机约 8.4 GiB，可供复测。

## Issue #17 的 PDF 端到端复验

[跟踪事项 #17](https://github.com/syw2014/langparse/issues/17) 关联 [Paddle 适配 #2](https://github.com/syw2014/langparse/issues/2) 与 [DeepDoc 质量 #12](https://github.com/syw2014/langparse/issues/12)。本节记录页图筛选后的第二阶段，同一份 PDF 通过三个实际引擎解析。**保留 Simple 为默认引擎，按需启用 Paddle，暂不移除 DeepDoc。**

将上述中英结算单、标准封面、标准第 5 页和竣工报告依次无损嵌入四页纯图片 PDF，回读校验每页 RGB 哈希。输入 SHA-256 为 `c50a217b9257f3640de3c2575a70f70098c057d975e16cd419ac9ec0082e1f19`。三次调用分别在独立进程中串行执行 `PDFParser(...).parse_result()`，耗时包含导入和模型初始化。文件按 144 dpi 构建，各引擎保留各自实际渲染策略。此结果考察完整默认路径，与上面的直接页图计时分开解读。

| 引擎 | 四页耗时 | 峰值 RSS | 页码完整 | 既有标注 | 独立序号 | 序号对应的限值 |
|---|---:|---:|---:|---:|---:|---:|
| Simple + OCR | 5.59 秒 | 623.5 MiB | 4/4 | 7/9 | 24/25 | 17/20 |
| DeepDoc | 33.49 秒 | 747.9 MiB | 4/4 | 6/9 | 7/25 | 0/20 |
| Paddle | 42.15 秒 | 2082.6 MiB | 4/4 | 9/9 | 24/25 | 20/20 |

三者都还原中英结算单 9 格和标准英文标题。限值要求第一列序号唯一且末列值与原图一致。DeepDoc 把三列表格识别为两列，序号和指标混在一起，0/20 表示无法按序号准确取值。Simple 漏掉第 23、28、36 项的限值，未匹配“竣工报告”和“具备竣工条件”。DeepDoc 还遗漏了实施日期。这是对缩放后重组 PDF 的结果，原始 PDF 的历史成绩不能直接套用。

Paddle 在第 3 页保留了 28 行三列表格，第 28 行首格为空。新增检测跳过跨列分组标题，在 `tables[].sequence_anomalies` 提示预期序号 38，保留原空值。此时文档诊断为 `partial`。9 项业务标注没有覆盖这个空格。计时取自首次接入，缺号诊断另由 CLI 复验。

### 阿里跨页负例

将不相干的中英结算单和标准第 5 页组成相邻输入，使用同样的图片和单页 Markdown 协议。OvisOCR3 耗时 70.705 秒，正常结束，却错误地声明来源为两页，只返回标准的 25 行，丢失结算单两行。记录见 `reports/cpu-p0/negative/audit.json`。**不启用自动合并。** 后续应先核对表头和列含义，再验证合并结果覆盖两页各自的数据行；存在冲突时保留分表及来源。

### 使用本地 Paddle 引擎

`paddle` 需单独安装，`all` 不包含它。**PyPI 版 0.1.2 仍需手动指定本地模型目录。**
当前源码版可以直接在仓库根目录运行以下命令：

```sh
pip install -e '.[paddle]'
langparse parse input.pdf --engine paddle --format json --output result.json
```

未配置模型目录时，源码版首次用 Paddle 解析 PDF 会从百度下载缺失的模型，缓存到当前用户的 `~/.cache/langparse/paddle`。本次实测 11 个模型解包后共约 902 MiB。缓存完整后可离线复用。默认的 `simple` 引擎不会触发下载。

如需改用其他目录，可通过 CLI 参数 `--model-dir`、Python 参数 `model_dir`、环境变量 `LANGPARSE_PADDLE_MODEL_DIR` 或配置项 `engines.paddle.model_dir` 指定 11 个模型子目录的父目录。也可用 `--download-dir` 指定目标，同时传入两个目录参数时优先使用 `--model-dir`。源码版在自定义目录中只补齐缺失或为空的模型文件，保留已有非空文件。

```sh
# 第一次使用时自动补齐文件
langparse parse input.pdf --engine paddle --model-dir ./models

# 禁用下载，缺少必要文件时直接报错
langparse parse input.pdf --engine paddle --model-dir ./models --model-policy require_existing
```

手动准备权重时，按[模型配置](../langparse/engines/pdf/paddle_runtime.py)中的名称下载百度官方推理包 `https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0/<模型名>_infer.tar`。解包后每个模型子目录应以模型名命名，直接包含 `inference.json`、`inference.yml` 和 `inference.pdiparams`。

```python
from langparse import PDFParser

parser = PDFParser(engine="paddle", model_dir="/path/to/models", cpu_threads=4, dpi=144)
result = parser.parse_result("input.pdf")
print(result.metadata.get("ocr_issues", {}))
for page in result.pages:
    print(page.page_number, len(page.tables), page.metadata["image_size_px"])
```

元素框、图片区域和文字行坐标按当前页左上角为原点，以像素计。原始行、置信度和坐标在 `page.metadata["ocr_lines"]`。表格同时保存 HTML 和展开的行列，单元格候选框仅在原表 HTML 能唯一匹配时附带，不保证与展开后的网格一一对应。图片仅保留区域信息。默认配置关闭公式、印章和图表专用识别。

本机复核可运行 `.venv/bin/python reports/cpu-p0/compare/run.py score`。对应目录中有输入摘要、三份结构化 JSON、耗时与内存报告。切换默认路径还需要独立中英文样本，尤其整页英文、混排小字、无框表和跨页误合并样本。
