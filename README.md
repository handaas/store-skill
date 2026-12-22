# 线下连锁门店扩张、城市价格带格局与餐饮供应链审计（`store-skill`）

面向连锁品牌拓展、商业地产招商、本地生活服务商、餐饮供应链风控与消费研究团队，支持**单品牌门店盘点与近期和历史合规记录核查（`enterprise`）**、**多品牌横向对标（`brand_compare` / `--brands`）**、**城市细分业态四档客单价价格带分层与商圈格局（`--mode market`）**及**连锁餐饮供应链生态与食安与司法审计（`--mode supply_chain`）**，按场景模式矩阵精准输出离线交互式 HTML 看板、机构级可编辑 Word 专报（四模式全覆盖）、多工作表 Excel 拓客台账（`market` 模式专属）与 `data.json`。

## 一句话安装

### 给智能体的一句话安装指引（旷湖 SKILL 平台）

将下方整段复制给你的 AI 智能体，仅替换最后一行的 Token 即可完成安装、配置并按需正式执行真实查询：

```text
请帮我安装并配置 store-skill：
1. 阅读并遵循本 Skill 的 SKILL.md 与 README.md，仓库地址按网络环境二选一：
   国外环境：https://github.com/handaas/store-skill
   国内环境：https://gitee.com/handaas/store-skill
   按当前环境规范安装到实际包含 SKILL.md 的目录；保留已有配置，不默认全局注册。
2. 使用旷湖 SKILL 平台在线 MCP：配置 STORE_MCP_URL（默认地址 https://mcp.handaas.com/store/store_bigdata，平台返回地址优先）；不部署本地 MCP，不索要 INTEGRATOR_ID / SECRET_ID / SECRET_KEY。
3. 将下方提供的完整 STORE_MCP_TOKEN 仅作为本 Skill 专属环境变量 STORE_MCP_TOKEN 注入运行 Python 的进程，不要配置或复用其他共享或跨 Skill 令牌变量；环境变量必须真正到达该进程，原样保留逗号等字符，不拆分、不解码、不放进 URL、不手动加 Bearer，不写入仓库、README、SKILL.md、示例配置、报告或终端历史，也不回显 Token 或原始鉴权错误。
4. 按本指引正式执行真实查询：使用 collect_data.py --build 按业务场景生成 离线交互 HTML 看板、Word 专报（.docx）、Excel 台账（.xlsx）、结构化 data.json，并通过 verify_gate.py 完成交付质量验收。安装依赖后在 Skill 目录运行 scripts/install_charts.py 校验离线 ECharts（隔离网络可用 --from-dir 指定本地资源目录），生成离线图表需要 Node.js，Word 高清图谱嵌入需本机可用 Chromium / Chrome / Edge。
5. 仅返回脱敏结果：安装目录、服务连接与工具元数据状态、真实查询数据范围与交付文件路径；缺少地址或 Token 时明确指出缺失项。

STORE_MCP_TOKEN：<在此粘贴本人在旷湖 SKILL 平台获取的 store-skill 专属完整 Token>
```

### 命令行手动安装与环境变量配置

```bash
python3 -m pip install -r store-skill/requirements.txt
python3 store-skill/scripts/install_charts.py

# （可选）配置远程在线 MCP 服务地址与专属令牌；未配置时自动连接本地 handaas-mcp-server
export STORE_MCP_URL="https://mcp.handaas.com/store/store_bigdata"
export STORE_MCP_TOKEN="<你的专属令牌>"
```

独立检出时从 Skill 根目录运行同一组命令，路径去掉前面的 `store-skill/` 前缀即可。隔离网络可用 `python3 scripts/install_charts.py --from-dir <本地图表资源目录>` 校验并安装 ECharts 及许可证；图表生成和成品查看均支持离线。

> **令牌安全提示**：专属 `STORE_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，**切勿提交到 Git 代码仓库、写入 URL、日志或对话记录中**；如发生泄露请立即轮换。

## 运行环境与接入说明

- **运行依赖**：Python 3.10+（核心依赖见 [requirements.txt](requirements.txt)）；Node.js（推荐当前 LTS，用于本地 ECharts 静态 SVG 预渲染及 HTML 内联脚本校验；查看已生成成品无需 Node.js）；Word 专报依赖 `python-docx` 与 `Pillow`（本地生成 A4 场景封面插图），2x 高清图表通过 Playwright Chromium 或本机 Chrome / Edge 确定性软件渲染；若尚未安装浏览器，可执行 `python3 -m playwright install chromium`。
- **远程在线接入（推荐）**：在运行 Python 的进程中注入 `STORE_MCP_URL` 与 `STORE_MCP_TOKEN`；客户端直接读取进程环境变量，不从 Skill 目录配置文件读取密钥。接入后可运行 `python3 scripts/validate_config.py --allow-placeholders` 与 `python3 scripts/mcp_client.py ping` 核验连通与工具元数据。
- **本地 STDIO 联调（可选）**：未配置远程 URL 时，通过 `scripts/mcp_server_wrapper.py` 自动拉起相邻仓库 `handaas-mcp-server` 下的专属服务；网关凭据保留在服务端 `.env` 中（可用 `HANDAAS_MCP_SERVER_ROOT` 与 `HANDAAS_UNIFIED_ENV` 指定路径），本 Skill 不读取、不复制、不打印密钥。
- **查询边界与质量口径**：传入 `--dry-run` 仅使用离线样例验证链路、不消耗接口额度；省略 `--dry-run` 且连接配置就绪时将发起真实业务查询。所有示例命令中的 `output/` 路径均为本机输出目录，不包含在远端 Git 仓库中；`data.json` 在 `data_source.quality_report` 中分列章节覆盖率（`section_coverage_pct`）、各范围明细覆盖（`detail_coverage`）与字段完整率（`field_completeness`），并在 `data_source.call_usage` 记录调用统计与 `BILLING_UNKNOWN` 保护状态；分页与断点环境变量支持 `HANDAAS_TAIL_PAGES`（0–10，调整满足条件时的尾页补采上限）、`HANDAAS_STRATIFIED_PAGES=1`（超百页大样本场景按位置分段抽样）、`HANDAAS_CHECKPOINT_BATCH`（同自然日同条件复用已校验分页断点，存放在本机 `output/.page-checkpoints/`）。
- **Word 跨平台版式与零截断门禁**：Word 专报采用场景化 A4 全出血封面、跨平台无衬线字体回退链（`微软雅黑` → `PingFang SC` / `Noto Sans CJK SC`，避免 macOS/Linux 字体变形）与分句完整性保护；每次构建由 `scripts/verify_gate.py` 自动核验文件组合、图文一致、括号闭合、无截断残尾与零内部工程术语泄露。

## 使用方法

### 1. 离线样例快速验证

```bash
python3 store-skill/scripts/collect_data.py \
  --enterprise "示例连锁餐饮有限公司" --dry-run \
  --output-dir store-skill/output/dry_demo --build
```

### 2. 单品牌门店分布、多页代表门店与母体近期和历史合规记录核查（`enterprise`）

```bash
python3 store-skill/scripts/collect_data.py \
  --enterprise "瑞幸咖啡（中国）有限公司" \
  --output-dir store-skill/output/store_luckin_ent \
  --build
```

### 3. 多品牌门店规模与客单价横向对比（`brand_compare`）

```bash
python3 store-skill/scripts/collect_data.py \
  --brands "瑞幸咖啡,库迪咖啡" \
  --output-dir store-skill/output/store_brands_luckin_cotti \
  --build
```

### 4. 城市细分业态价格带分层与商圈格局（`--mode market`）

```bash
python3 store-skill/scripts/collect_data.py \
  --mode market --city "上海市" --category "咖啡" \
  --output-dir store-skill/output/store_market_sh_coffee \
  --build
```

### 5. 连锁餐饮供应链生态与食安与司法合规审计（`--mode supply_chain`）

```bash
python3 store-skill/scripts/collect_data.py \
  --mode supply_chain --enterprise "四川海底捞餐饮股份有限公司" \
  --output-dir store-skill/output/store_supply_haidilao \
  --build
```

### 6. 基于已有 `data.json` 编译与交付检查

```bash
python3 store-skill/scripts/build_deliverables.py \
  --input store-skill/output/store_brands_luckin_cotti/data.json \
  --output-dir store-skill/output/store_brands_luckin_cotti
python3 store-skill/scripts/verify_gate.py store-skill/output/store_brands_luckin_cotti
```

## 模式专属交付物清单

**HTML 阅读顺序**　门店分布区分品牌汇总与线下检索结果，品牌比较并列展示各方门店数与明细样本。城市市场先交代有客单价记录的门店范围，再按消费区间和商圈查看。餐饮供应链分列合作供应商与实际核查对象，共用供应商只说明合作关系。

| 模式 | HTML 看板（含离线 SVG + A4 打印） | Word 专报（`.docx`） | Excel 台账（`.xlsx`） | 结构化数据 |
| --- | --- | --- | --- | --- |
| `brand_compare`（多品牌对比） | `门店全国布局地图与看板_<主体>.html` | `多品牌线下门店对比专报_<主体>.docx` | 不输出 | `data.json` |
| `enterprise`（单企/单品牌） | `门店全国布局地图与看板_<主体>.html` | `企业线下门店布局与合规专报_<主体>.docx` | 不输出 | `data.json` |
| `market`（城市业态价格带） | `城市业态市场格局看板_<主体>.html` | `城市业态市场格局专报_<主体>.docx` | `城市业态价格带与拓客台账_<主体>.xlsx` | `data.json` |
| `supply_chain`（餐饮供应链） | `连锁餐饮供应链与合规审计看板_<主体>.html` | `连锁餐饮供应链与合规审计专报_<主体>.docx` | 不输出 | `data.json` |

> 注：默认不再产出独立 `.pdf` 与 `.md` 速报，且仅 `market` 模式保留多表 Excel 台账；交互式 HTML 看板原生支持 `@media print` A4 打印与明细 CSV 导出。Word 报告包含 A4 封面、数据洞察、高清图表和口径附录。编译时运行 `verify_gate.py` 检查交付文件及指标一致性，并运行 `node --check` 检查 HTML 内联脚本。

企业与多品牌场景支持分省、市及区县采样，例如 `--store-regions '广东省,广州市,天河区;上海市,徐汇区;江苏省,苏州市'`。各地区共享每品牌的 `--max-pages` 配额，每组至少预留一页。默认用门店名称关键词查询，也可用 `--store-region-match brand` 按品牌字段查询。报告分别列出按品牌字段核对的门店与名称匹配候选，并标出按实际地址核对的数量。同一门店出现在多组时保留查询条件，优先采用有实际地址的记录，地址冲突单列。某组匹配总量缺失时标明未知，其余独立地区仍按预算取样。`--store-regions off` 恢复默认采集。该入口与单一地区筛选互斥。

### 快速查看示例交付物

全部业务场景示例成品已整理在 [examples/README.md](examples/README.md)，点击下方链接可直接快速查看：

| 示例场景 | 模式 | 快速查看 |
| --- | --- | --- |
| “瑞幸咖啡 vs 库迪咖啡” 多品牌线下门店对比报告 | `brand_compare` | [HTML](examples/store_brands_luckin_cotti/门店全国布局地图与看板_瑞幸咖啡_vs_库迪咖啡.html) · [Word](examples/store_brands_luckin_cotti/多品牌线下门店对比专报_瑞幸咖啡_vs_库迪咖啡.docx) · [JSON](examples/store_brands_luckin_cotti/data.json) · [说明](examples/store_brands_luckin_cotti/README.md) |
| 瑞幸咖啡（中国）有限公司 店铺大数据报告 | `enterprise` | [HTML](examples/store_luckin_ent/门店全国布局地图与看板_瑞幸咖啡（中国）有限公司.html) · [Word](examples/store_luckin_ent/企业线下门店布局与合规专报_瑞幸咖啡（中国）有限公司.docx) · [JSON](examples/store_luckin_ent/data.json) · [说明](examples/store_luckin_ent/README.md) |
| 上海市 咖啡 城市业态价格带与商圈格局分析 | `market` | [HTML](examples/store_market_sh_coffee/城市业态市场格局看板_上海市_咖啡.html) · [Word](examples/store_market_sh_coffee/城市业态市场格局专报_上海市_咖啡.docx) · [Excel](examples/store_market_sh_coffee/城市业态价格带与拓客台账_上海市_咖啡.xlsx) · [JSON](examples/store_market_sh_coffee/data.json) · [说明](examples/store_market_sh_coffee/README.md) |
| 四川海底捞餐饮股份有限公司 连锁餐饮供应链与食安合规审计报告 | `supply_chain` | [HTML](examples/store_supply_haidilao/连锁餐饮供应链与合规审计看板_四川海底捞餐饮股份有限公司.html) · [Word](examples/store_supply_haidilao/连锁餐饮供应链与合规审计专报_四川海底捞餐饮股份有限公司.docx) · [JSON](examples/store_supply_haidilao/data.json) · [说明](examples/store_supply_haidilao/README.md) |

## 目录结构与延伸阅读

```text
store-skill/
├── README.md                      # 安装、配置与使用指南
├── PRODUCT_README.md              # 面向业务用户的产品介绍与场景说明
├── SKILL.md                       # 智能体使用契约、场景路由与写作规范
├── requirements.txt               # 本 Skill 独立运行依赖
├── agents/openai.yaml             # 智能体元数据定义
├── assets/config.example.json     # 脱敏示例配置
├── examples/                      # 业务场景示例交付物与说明（见 examples/README.md）
├── references/
│   ├── deliverable-spec.md        # 交付物规格说明
│   └── mcp-tools-reference.md     # MCP 工具参考 — store-mcp-server
└── scripts/
    ├── collect_data.py            # 数据采集、清洗、建模与 data.json 生成
    ├── build_deliverables.py      # 按场景清单离线编译交付物
    ├── verify_gate.py             # 交付物结构、图文、零截断与防泄露门禁
    ├── install_charts.py          # 离线 ECharts 校验与安装
    ├── mcp_client.py              # 专属单域 MCP 客户端
    ├── validate_config.py         # 环境与配置自检
    └── mcp_server_wrapper.py      # 本地 STDIO 服务安全启动器
```

- [使用流程、意图路由与执行契约（SKILL.md）](SKILL.md)
- [产品介绍与业务场景说明（PRODUCT_README.md）](PRODUCT_README.md)
- [业务场景示例交付物总览（examples/README.md）](examples/README.md)
- [交付物规格说明（`store-skill`）](references/deliverable-spec.md)
- [MCP 工具参考 — store-mcp-server](references/mcp-tools-reference.md)
