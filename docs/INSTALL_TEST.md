# LangParse 安装测试指南

## 从本地 Wheel 包安装

### 方法 1: 使用 uv (推荐)

```bash
# 安装基础版本
uv pip install dist/langparse-0.1.0rc2-py3-none-any.whl

# 安装 MinerU 可选依赖
uv pip install "dist/langparse-0.1.0rc2-py3-none-any.whl[mineru]"

# 或安装带所有可选依赖的完整版本
uv pip install "dist/langparse-0.1.0rc2-py3-none-any.whl[all]"

# 或只安装特定功能的依赖
uv pip install "dist/langparse-0.1.0rc2-py3-none-any.whl[pdf,docx]"
```

### 方法 2: 使用标准 pip

```bash
# 安装基础版本
pip install dist/langparse-0.1.0rc2-py3-none-any.whl

# 安装 MinerU 可选依赖
pip install "dist/langparse-0.1.0rc2-py3-none-any.whl[mineru]"

# 或安装完整版本
pip install "dist/langparse-0.1.0rc2-py3-none-any.whl[all]"
```

## 从发布包安装

```bash
pip install --pre "langparse==0.1.0rc2"
pip install --pre "langparse[all]==0.1.0rc2"
```

## 可选依赖说明

- `pdf`: PDF 解析支持 (pdfplumber)
- `docx`: Word 文档解析支持 (python-docx)
- `excel`: Excel/CSV 解析支持 (pandas, openpyxl, xlrd, tabulate, Pillow)。旧版 `.xls` 通过 xlrd 读取工作表数据，结果标记为 `partial`。
- `ocr`: OCR 支持 (rapidocr_onnxruntime)
- `mineru`: 仅安装本地 MinerU API/编排基础包；远程 API 不需要，本地推理后端按部署选择官方 extra
- `all`: 安装所有可选依赖
- `dev`: 开发依赖 (pytest)

## 验证安装

运行测试脚本：

```bash
python examples/verify_install.py
```

预期输出：
```
============================================================
LangParse Installation Test
============================================================
Testing basic imports...
✓ All imports successful

Testing Markdown parsing...
✓ Parsed document with 2 chunks
  First chunk header: Test Document

Testing AutoParser...
✓ AutoParser successfully routed .md file
  Metadata: {...}

============================================================
Test Summary
============================================================
✓ PASS: Basic Imports
✓ PASS: Markdown Parsing
✓ PASS: AutoParser

============================================================
✓ All tests passed! LangParse is working correctly.
============================================================
```

## 快速开始示例

```python
from langparse import AutoParser, SemanticChunker

# 解析任意文档
doc = AutoParser.parse("your_document.pdf")  # 或 .docx, .xlsx, .md

# 智能分块
chunker = SemanticChunker()
chunks = chunker.chunk(doc)

# 查看结果
for chunk in chunks:
    print(f"Header: {chunk.metadata.get('header_path')}")
    print(f"Pages: {chunk.metadata.get('page_numbers')}")
    print(f"Content: {chunk.content[:100]}...")
    print("-" * 60)
```

### MinerU 运行时示例

MinerU 支持两种运行方式：

- 远程或已有本地服务：传入 `api_url`；独立 vLLM 拓扑再传 `backend` 与 `server_url`，无需安装 `[mineru]`
- 本地托管服务：省略 `api_url`，LangParse 会尝试启动 `mineru-api`
- 当前环境缺少 `mineru-api`：传入 `--auto-install-runtime` 或 Python 参数 `auto_install_runtime=True`，LangParse 会先安装配置的 runtime 包

批量解析和 benchmark 会记录耗时、页数/秒、成功率、失败原因，以及 PDF 质量专项指标。

```python
from langparse import AutoParser

gpu_doc = AutoParser.parse(
    "paper.pdf",
    engine="mineru",
    api_url="http://127.0.0.1:8000",
    device="cuda",
    model_dir="./models",
)

remote_vlm_doc = AutoParser.parse(
    "paper.pdf",
    engine="mineru",
    api_url="http://mineru.example:25820",
    backend="vlm-http-client",
    server_url="http://vlm.example:21670",
    request_timeout=900,
)

cpu_doc = AutoParser.parse(
    "paper.pdf",
    engine="mineru",
    device="cpu",
    download_dir="./downloads",
)
```

### CLI 单文件与批量示例

```bash
# 单文件
langparse parse paper.pdf --engine mineru --api-url http://mineru.example:25820 --mineru-backend vlm-http-client --mineru-server-url http://vlm.example:21670 --mineru-request-timeout 900 --format json

# 批量
langparse parse docs/ --engine mineru --batch --output-dir out --format json

# 带指标的批量解析
langparse parse docs/ --engine mineru --batch --output-dir out --format json --max-workers 4 --skip-existing --metrics

# 自动安装本地 MinerU runtime 后解析
langparse parse paper.pdf --engine mineru --auto-install-runtime --device cpu --format json

# 产品可用性 benchmark
langparse benchmark samples/public.example.json --engine mineru --output-dir reports --max-workers 2
```

## 在新环境中测试

如果你想在一个干净的环境中测试：

```bash
# 创建新的虚拟环境
uv venv test-env
source test-env/bin/activate  # Linux/Mac
# 或 test-env\Scripts\activate  # Windows

# 安装包
uv pip install dist/langparse-0.1.0rc2-py3-none-any.whl[all]

# 运行测试
python examples/verify_install.py

# 退出环境
deactivate
```

## 卸载

```bash
uv pip uninstall langparse
# 或
pip uninstall langparse
```


## 干净 wheel 验证

`tests.yml` 的 Python 3.10–3.13 矩阵，以及 PyPI 发布前置任务，会构建并在独立环境只安装
wheel 的 `[excel]` extra，随后运行 `scripts/verify_installed_excel.py`。脚本核验导入路径，
覆盖 CSV 文本值、Excel 图片对象、retrieval/analysis 分块和两种格式的 CLI 输出。
CSV 使用 retrieval；analysis profile 仍仅支持 WorkbookIR。

不要用开发环境已安装的额外依赖代替此项验证。本地重现时，使用新环境的 Python 从仓库外
运行该脚本的绝对路径。实际发布仍需选择新版本并触发发布工作流；本次本地构建不会更新 PyPI。
