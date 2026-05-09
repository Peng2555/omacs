# 课题组多组学分析平台：前两阶段原型

这是一个逐步扩展的 Web 原型。第一阶段是可直接打开的静态工作台；第二阶段新增了本地后端，用于跑通数据库、用户权限、任务队列和标准化分析流程。

## 前两个阶段任务拆解

### 第一阶段：静态多组学工作台

阶段目标：让课题组成员无需部署后端，也能在浏览器内完成一次轻量的多组学数据整理、浏览、候选对象筛选、基础可视化和报告导出。

核心任务：

- 项目工作区：支持创建、切换、删除项目，记录物种、研究说明、更新时间和项目概览指标。
- 本地持久化：使用浏览器 `localStorage` 保存项目、数据集、样本信息、候选对象和报告记录。
- 数据导入：支持 CSV/TSV/TXT；自动识别分隔符、BOM、重复列名和常见字段类型。
- 数据类型管理：覆盖表达/定量矩阵、差异分析结果、样本信息表、注释/通用表格，并记录组学类型与来源文件。
- 字段自动识别：推断对象 ID、symbol/name、样本列、分组列、log2FC、P 值、FDR、数值列等常用字段。
- 检索与候选篮：支持跨数据集关键词检索，将基因、蛋白、代谢物或变异位点加入候选对象篮，并保留来源数据集信息。
- 表格预览与导出：支持数据集选择、表内过滤、当前表 CSV 导出、项目 JSON 导入/导出。
- 基础可视化：支持火山图、表达热图、目标对象表达柱状图、样本/注释分类统计图，并提供阈值控制。
- 报告输出：汇总项目概况、数据集、候选对象和人工分析记录，支持 HTML 报告导出与摘要复制。
- 示例流程：提供内置示例数据，便于演示完整操作链路和快速验证界面状态。

验收标准：

- 直接打开 `index.html` 后，不依赖服务端即可创建项目、载入示例和导入本地表格。
- 导入表达矩阵、差异结果和样本信息表后，项目概览、数据集列表和预览表能正确刷新。
- 搜索示例对象 `OsDREB2A` 后，可以加入候选对象篮，并在报告预览中展示。
- 针对差异结果可以生成火山图；针对表达矩阵可以生成热图或目标对象柱状图。
- 项目 JSON 导出后再次导入，核心数据、候选对象和报告记录不丢失。

阶段交付物：

- `index.html`
- `assets/app.js`
- `assets/styles.css`
- `samples/` 示例数据
- README 中的使用说明和推荐数据格式

### 第二阶段：本地后端与标准分析流程

阶段目标：在第一阶段工作台基础上增加轻量本地服务，使项目数据可以进入 SQLite，支持多用户权限、任务队列、审计记录和可重复执行的标准化分析流程。

核心任务：

- 本地服务：使用 Python 标准库提供 HTTP 服务和静态文件服务，保持零额外依赖，便于课题组电脑直接运行。
- 数据库设计：使用 SQLite 管理用户、会话、项目、项目成员、数据集、任务和审计日志。
- 初始化与安全：支持默认管理员账号，同时允许通过 `BIOINFO_ADMIN_USER`、`BIOINFO_ADMIN_PASSWORD` 配置初始管理员。
- 登录与会话：实现密码哈希、Cookie 会话、登录、登出和当前用户查询。
- 微信扫码登录：支持微信开放平台扫码登录配置；未配置 AppID/Secret 时提供本地扫码演示模式，便于内网演示。
- 角色权限：系统角色支持 `admin`、`researcher`、`viewer`；项目内角色支持 `owner`、`editor`、`viewer`。
- 项目与数据集 API：支持项目创建、查询、更新、删除；支持数据集上传、解析、字段画像、预览和删除。
- 任务队列：提交任务后写入队列，由后台 worker 异步执行；服务重启时自动把未完成任务重新入队。
- 标准流程：提供矩阵质控、按样本分组差异分析、显著对象筛选、基因组变异筛选四类基础工作流。
- 结果沉淀：每个工作流的结果生成新的数据集，并关联到任务记录，便于后续预览、筛选和导出。
- 统一平台入口：提供科技感登录页，登录后在同一界面完成项目管理、用户管理、数据上传、流程提交、任务查看和结果预览。
- 测试覆盖：通过后端测试脚本验证数据库初始化、数据解析、数据集创建、质控、差异分析和显著筛选流程。

验收标准：

- 使用 Python 3 运行 `server/bioinfo_server.py` 后，可以打开 `http://127.0.0.1:8080/` 进入统一登录入口。
- 使用管理员账号登录后，可以创建项目、创建用户、上传样本信息表和表达矩阵。
- 提交矩阵质控任务后，任务状态能从 `queued/running` 进入 `succeeded`，并生成质控结果数据集。
- 提交按样本分组差异分析后，结果包含两组均值、`log2FC`、近似 P 值、BH-FDR 和上下调标记。
- 使用显著筛选流程后，可以按 `|log2FC|` 和 P/FDR 阈值生成候选结果数据集。
- 使用 Python 3 运行 `tests/run_backend_tests.py` 能通过后端核心流程测试。

阶段交付物：

- `server/bioinfo_server.py`
- `backend.html`
- `assets/backend.js`
- `tests/run_backend_tests.py`
- SQLite 数据库结构与本地运行说明

## 已实现功能速览

- 项目管理与浏览器本地持久化
- CSV/TSV/TXT 数据导入
- 表达/定量矩阵、差异分析结果、样本信息表、通用注释表管理
- 基因、蛋白、代谢物或变异位点关键词检索
- 候选对象篮，用于后续通路构建和验证设计
- 基础可视化：火山图、表达热图、目标对象表达柱状图、分类统计图
- 当前数据表 CSV 导出、项目 JSON 导入/导出、HTML 报告导出

## 使用方式

直接在浏览器打开 `index.html`。

也可以先点击左侧的“载入示例”，快速查看完整流程。

## 第二阶段后端

后端使用 Python 标准库 + SQLite，不需要额外安装依赖。启动方式：

```powershell
python server/bioinfo_server.py --host 127.0.0.1 --port 8080
```

如果系统 `python` 指向 Python 2 或不可用，Windows 可以改用：

```powershell
py -3 server/bioinfo_server.py --host 127.0.0.1 --port 8080
```

也可以使用 Codex 工作区自带的 Python 运行。启动后打开统一平台入口：

```text
http://127.0.0.1:8080/
```

默认管理员账号：

```text
admin / admin123
```

微信扫码登录配置：

```powershell
$env:WECHAT_APP_ID="你的微信开放平台 AppID"
$env:WECHAT_APP_SECRET="你的微信开放平台 AppSecret"
$env:WECHAT_REDIRECT_URI="http://你的域名或服务器地址/api/auth/wechat/callback"
python server/bioinfo_server.py
```

没有配置微信开放平台时，登录页的“微信扫码登录”会进入本地演示模式：电脑端发起扫码，手机或新窗口打开确认页后，电脑端自动登录。微信登录用户默认是 `researcher`，只会看到自己创建或加入的项目，数据集和任务也跟随项目权限隔离。

生产或课题组共享机器上建议通过环境变量设置初始管理员密码：

```powershell
$env:BIOINFO_ADMIN_PASSWORD="请换成强密码"
python server/bioinfo_server.py
```

第二阶段已经包含：

- SQLite 数据库：用户、会话、项目、成员、数据集、任务和审计日志
- 用户权限：`admin`、`researcher`、`viewer`，项目内支持 `owner`、`editor`、`viewer`
- 任务队列：任务入库后由后台 worker 异步执行
- 标准流程：
  - 矩阵质控：缺失率、数值列、均值、标准差、最大最小值
  - 按样本分组差异分析：两组均值、log2FC、近似 P 值、BH-FDR
  - 显著对象筛选：按 `|log2FC|` 与 P/FDR 阈值筛选
  - 差异基因注释：将差异结果表与基因注释表按 Gene ID 或 Symbol 匹配，追加 GO、KEGG、描述和通路等字段
  - 基于序列的功能注释：上传 FASTA 后解析序列，计算序列类型、长度、GC、最长 ORF、蛋白理化特征，并用内置或自定义 motif 规则扫描功能线索
  - BLAST/DIAMOND 同源比对注释：调用服务器本机安装的 NCBI BLAST+ 或 DIAMOND，对 FASTA 序列进行同源比对并解析标准 outfmt 6 结果
  - 基因组变异筛选：按质量分数、影响等级关键词和基因关键词筛选

运行后端测试：

```powershell
python tests/run_backend_tests.py
```

如果 `python` 不是 Python 3，可改用：

```powershell
py -3 tests/run_backend_tests.py
```

## 推荐数据格式

### 表达/定量矩阵

首列为对象 ID，例如 `gene_id`、`protein_id`、`metabolite_id`，后续列为样本定量值。

```text
gene_id  symbol  CK_1  CK_2  Treat_1  Treat_2
GeneA    A       10.2  11.3  18.4     17.9
```

### 差异分析结果

建议至少包含对象 ID、`log2FC`、`pvalue` 或 `padj/FDR`。

```text
gene_id  symbol  log2FC  pvalue  padj
GeneA    A       1.5     0.001   0.01
```

### 基因注释表

用于“差异基因注释”流程。建议至少包含一个可与差异结果匹配的 ID 列，例如 `gene_id` 或 `symbol`，其余列可放 GO、KEGG、描述、通路或功能分类。

```text
gene_id  symbol  description  GO          KEGG
GeneA    A       Stress TF     GO:0009414  osa04075
```

### FASTA 序列

用于“基于序列的功能注释”流程。上传时数据类型选择 `FASTA 序列`。

```text
>GeneA candidate transcript
ATGGCTGGTGGTGGTGGTGGTAAGACTTAA
```

该流程会生成 `SEQ_ANNOTATION_...` 数据集，包含 `sequence_type`、`length`、`gc_content`、`longest_orf_aa_length`、`motif_hits`、`inferred_functions`、`GO`、`KEGG`、`pathway` 等列。

如果要使用自定义 motif/保守模式表，可上传普通 TSV 注释表，并至少包含：

```text
motif_id  pattern  target_type  description  GO  KEGG  pathway
P_LOOP    [AG].{4}GK[ST]  protein  P-loop NTP-binding motif  GO:0005524
```

`target_type` 可填 `nucleotide`、`protein` 或 `any`。当前内置流程属于 motif/序列特征注释，不等同于 BLAST、DIAMOND、eggNOG-mapper 或 InterProScan 的同源注释；后续可以继续把这些外部工具接入任务队列。

### 样本信息表

建议包含 `sample` 和 `group`，可附加 `batch`、`condition`、`timepoint` 等字段。

```text
sample  group    batch
CK_1    Control  B1
T_1     Treat    B1
```

## 后续扩展方向

当前第二阶段仍是轻量本地后端。后续可把任务执行层替换为 Nextflow/Snakemake，把统计部分替换为 R/Bioconductor、scipy/statsmodels，并继续加入多组学网络、通路编辑器和知识库。

## BLAST/DIAMOND 数据库准备

同源比对流程要求服务器已经安装 BLAST+ 或 DIAMOND，并且数据库已经提前建好。

BLAST+ 示例：

```powershell
makeblastdb -in proteins.fasta -dbtype prot -out D:\bio_db\swissprot
makeblastdb -in transcripts.fasta -dbtype nucl -out D:\bio_db\transcripts
```

DIAMOND 示例：

```powershell
diamond makedb --in proteins.fasta --db D:\bio_db\swissprot
```

在后端控制台中选择 `BLAST/DIAMOND 同源比对注释` 后，常用配置为：

- `NCBI BLAST+ + blastn`：核酸序列比核酸数据库
- `NCBI BLAST+ + blastx`：核酸序列翻译后比蛋白数据库
- `NCBI BLAST+ + blastp`：蛋白序列比蛋白数据库
- `DIAMOND + blastx`：核酸序列快速比蛋白数据库
- `DIAMOND + blastp`：蛋白序列快速比蛋白数据库

数据库路径填写建库时的输出前缀或 `.dmnd` 文件，例如：

```text
D:\bio_db\swissprot
D:\bio_db\swissprot.dmnd
/data/db/nr
```
