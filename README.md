# 研舟 ResearchDock

在论文里找到一个实验数字后，如何确认它出自哪个版本、哪一页？研舟把回答、参考文献和引用关系关联到 PDF 原文。读者可以从结论回到页面核对，再把选中的证据带入研究提纲。

穆宣廷 · 太原科技大学 · 第九届传智杯 AI 大模型创新应用挑战赛

[在线演示](https://39.97.43.76/) · [技术说明](docs/SUBMISSION_TECHNICAL_REPORT.md) · [测试记录](docs/VALIDATION.md) · [云端部署](deploy/CLOUD_DOCKER.md)

## 试用示例

1. 在「证据问答」选中 Attention Is All You Need 的 v7 版本，询问“训练用了多少块 GPU？”点击回答下方的出处，核对第 7 页的原文。
2. 在「对照阅读」点击 PDF 中的段落，再选择「译此段」。数字引用可以跳到参考条目，返回时恢复译文和阅读位置。
3. 在「引用图谱」选择「演进路径」，展开引用依据，查看后续论文引用前作的语境。在「研究空白」提取作者提出的问题，核对相关工作后带入提纲。

## 功能

| 模块 | 主要操作 |
| --- | --- |
| 文献库 | 批量导入 PDF，识别扫描页、目录、作者和摘要，比较同篇论文的不同版本 |
| 证据问答 | 按论文范围检索，追问有歧义的参数，对照多篇论文，核对原文和数值 |
| 对照阅读 | 同步定位页图和文本块，翻译与导出，核对公式原图并修订 LaTeX |
| 发现与追踪 | 用题名、会议论文文件名、关键词或编号检索 arXiv，订阅主题，按参考条目下载文献 |
| 引用图谱 | 合并版本，计算库内 PageRank，查看引用路径和研究问题 |
| 写作与绘图 | 编写提纲和综述，预览 Mermaid 流程图，导出 CSV 图表和 Python 绘图脚本 |

![证据问答](docs/screenshots/qa-workflow.jpg)

## 查找论文

在「发现与追踪」粘贴 arXiv 编号、摘要页、PDF 链接或 CVPR、ICCV、WACV 文件名。输入 `1706.03762v1` 可指定版本。双引号限定连续短语，`ti:attention AND au:vaswani` 可组合题名和作者条件。

相关性排序优先显示题名匹配。页面默认开启 DataCite 补查，可取消勾选。arXiv 限流、超时、查无结果或简称未命中主标题时，系统可按题名词或编号查询 DataCite 的 arXiv 登记记录。页面标出来源与缓存时间。常用中文主题在本地转换，点击「提取英文关键词」才会将检索框内容交给配置的模型。

「证据问答」开启联网后也可查找论文。文献链接与原文证据分别列出。需要核对实验结果时，先把对应 PDF 加入文献库。

## 系统架构

浏览器通过 HTTP 和 SSE 连接 FastAPI。PyMuPDF 提取文本块和坐标，RapidOCR 或 Tesseract 识别扫描页。SQLite 保存文献、任务和缓存，原始文件单独存放。Agent 依次规划问题、调用工具并整理证据，服务端校验文献范围、来源编号和数值摘录。

在线演示使用 MiMo、BM25 和 TF-IDF。服务器保留已有向量缓存，未启用向量编码或精排接口。本地可选 BGE-M3 与 bge-reranker-v2-m3，分别用于语义召回和候选重排。

## 快速开始

### 1. 本地运行（推荐 Python 3.11+）

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# 在 .env 中填入 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL
.\.venv\Scripts\python.exe run.py
```

启动后打开 <http://127.0.0.1:8765>，接口见 <http://127.0.0.1:8765/docs>。

> 未配置大模型密钥时，文献管理、原文阅读、本地词项检索、版本差异对比、引用图谱、Mermaid 本地预览和 CSV 绘图仍可完整使用。

### 2. Docker 运行

```powershell
docker compose up --build -d
```

指定镜像源构建

```powershell
docker build -t researchdock . --build-arg APT_MIRROR=mirrors.aliyun.com --build-arg PIP_INDEX=https://mirrors.aliyun.com/pypi/simple/
```

云端独立容器部署（HTTPS、评审登录、请求限额与持久化目录）见 [deploy/CLOUD_DOCKER.md](deploy/CLOUD_DOCKER.md) 与 [docs/CLOUD_ACCEPTANCE.md](docs/CLOUD_ACCEPTANCE.md)。

## 模型配置

复制 `.env.example` 后，在 `.env` 中填写 `LLM_BASE_URL`、`LLM_MODEL` 和 `LLM_API_KEY`。模型会接收本次任务所需的原文或页图。请勿提交密钥、服务器配置或评审密码。

启用本地语义检索和精排时，执行以下命令，并按模板设置两个模型的名称、路径和运行设备。

```powershell
python -m pip install -r requirements-embedding.txt
python scripts/download_bge_m3.py
python scripts/download_bge_m3.py --model BAAI/bge-reranker-v2-m3
```

## 测试

在已安装依赖的 Python 环境中执行 `python -m pytest -q`。自动化测试使用隔离配置，真实模型与公网验收单独记录。

- [词项检索逐题复测](docs/LEXICAL_RECHECK.md)比较同一文献库中排序调整前后的结果。
- [早期三组检索实验](docs/ABLATION_EVAL_REPORT.md)记录语义召回与精排的对照结果。
- [公网验收记录](docs/CLOUD_ACCEPTANCE.md)列出部署环境、测试入口与核对结果。
