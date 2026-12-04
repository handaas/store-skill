---
name: store-report
description: "Use for generating a professional store big-data report (店铺大数据报告) from the HandaaS store MCP — covering 餐饮品牌门店、餐饮门店分布统计、线下门店检索明细. Supports two modes: enterprise (--enterprise) for a company's restaurant brands + branch stats, and search (--store-name/--brand/--category) for offline store retrieval. Trigger when users ask for “店铺大数据报告”, “店铺分析报告”, “查一家公司的餐饮门店”, “餐饮品牌门店”, “门店分布统计”, “线下门店检索”, “找线下门店”, or “企业门店画像”. Infer intent, pick the right MCP tools, and produce HTML + Markdown + JSON reports automatically. MCP 服务名称触发词：线下门店运营。"
---

# 店铺大数据报告

## 用户契约

把“店铺大数据报告”作为面向用户的调用短语。`store-report` 仅为内部包名。

当本 skill 处于激活状态：

1. 不要向用户索要 product_id、MCP 工具名、API 字段、内部参数或凭证信息；只接受企业名称（企业模式）或店铺名称 / 经营品牌 / 店铺分类（检索模式）。
2. 接受自然目标，例如“查一下某某公司的餐饮门店”“分析这家企业的品牌矩阵与门店分布”“找北京地区某品牌的线下门店”“给我一份某某公司的店铺画像报告”。
3. 当用户只给企业关键词时，自动调用关键词模糊查询补全企业全称，再查门店详情。
4. 优先使用 MCP 连接（`STORE_MCP_URL` Remote MCP 或本地 `handaas-mcp-server/store-mcp-server`）；不要让用户处理签名或凭证。
5. 同时产出 HTML（可分享交付）、Markdown（知识库 / wiki）、JSON（系统集成）三类产物。
6. 报告正文必须是专业研究报告风格：只见店铺事实与结构化数据，绝不出现工具名、入参、product_id、内部字段或空表。
7. 绝不打印 `secret_id`、`secret_key`、签名、token 或原始签名请求。
8. 默认 dry-run；真实付费 / 凭证调用需用户明确要求且 MCP 连接配置完整。
9. 数据为空时明确说明数据范围 / 口径，不渲染空表、不臆造事实；**按需关闭的可选模块（如 `--basic-only` / `--no-deep-probe`）必须在 Excel 台账与 HTML 地图看板中彻底隐藏对应 Sheet、KPI 与板块，严禁展示“未启用/未开启/未调用”空壳**。

## 分析前需求澄清（表单点选，内置猜想）

若用户仅给出企业名或宽泛的门店/加盟/选址查询意图，**在发起任何计费 MCP 调用前先执行一轮轻量表单澄清**（优先调用 `ask_question` 交互表单，每题首项预填基于上下文推导的 `(推荐)` 猜想，用户直接点选；若用户已明确全部参数或指示“按默认全量直接跑”，则直接采纳 `(推荐)` 跳过）：

1. **门店分析模式（单选）**：`企业品牌矩阵与全国省市渗透 + 母体分支及食安风控穿透 (推荐)` / `仅查基础品牌门店与省市分布（--basic-only --no-deep-probe）` / `按店铺名称/品牌/分类与地区检索单店明细（需 --store-name/--brand/--category）`
2. **可选扩展与跨 MCP 穿透模块（多选，未选模块交付物直接隐藏）**：
   - `餐饮合作供应商扩展线索探测 (推荐)` → 未选传 `--basic-only`
   - `L4 跨工商/风险 MCP 穿透品牌母体分支机构/对外投资结构与食安/涉诉处罚风险 (推荐)` → 未选传 `--no-deep-probe`
3. **穿透与翻页预算（单选）**：`母体+核心运营子公司 Top 10 + 单页预算 (推荐)` / `仅 L3 城市线级渗透、CR3 与空白省份拆解（关闭 L4，传 --no-deep-probe）`

- **采样分页预算（单选，按需控制计费与统计置信度）**：`快速 1 页（默认初筛，--max-pages 1）` / `标准 5 页（推荐，兼顾复购/分布规律与成本，--max-pages 5）` / `深度 20 页（全量深挖，--max-pages 20）`。若单页截断样本 `< 30` 条，结论引擎自动将明细级发现标注为「样本观察」并在摘要提示扩页建议。

## MCP 回数第一步：数据质检与清洗加工（强制）

获取品牌门店、省市分布、线下门店检索与合作供应商原始数据后，**第一步必须执行 `store_hygiene.py` 清洗加工**：按品牌/城市/省份/店名+地址归一化键严格去重，规范日期格式，拦截负门店数与负人均价异常（保留原始比例精度不擅改），写入审计块至 `data_source.data_hygiene` 后再执行 L3 城市线级渗透、独立口径 CR3、空白省份提示与交付物渲染。


- MCP 返回的嵌套 JSON 字符串（如金额 `{"coinType":"人民币","value":430000000.0}`、地址 `{"city":"杭州市",...}`）必须解析为可读文本（如"4.30 亿 人民币"、"浙江省杭州市"），绝不在报告正文、表格或指标中输出原始 JSON 字符串。
- 报告所有章节标题、指标卡标签必须用中文；`core_analysis.sections` 的 `title` 字段必须中文，不可显示英文 key（如 `holders`、`investments`）。
- 指标值必须可读化：金额格式为"X 亿/万 + 币种"，地址拼接省市区，比率显示百分号。详见 `references/report-output.md` 的「数据格式约束」。

## 付费调用纪律（先规划后查询）

每次真实调用均按接口/页计费，必须先规划再查询，不得默认全量拉取：

1. 每一次业务/工具调用、每一页都可能收费。想算 total / 页数不是无限制取全量的授权。
2. 调用前先推导：需要哪些结论、需要哪些数据维度、工具与参数计划、必要页数与最大调用预算。total 未知时，第一个必要的明细页同时完成 total 发现并直接作为报告数据，绝不为此多付一次（首屏响应必须复用，不重复拉取）。
3. 优先用统计 / 画像 / 聚合接口回答能回答的问题（企业模式优先 `store_bigdata_company_restaurant_branches` 的门店总数与城市/省份分布统计）；明细接口（`store_bigdata_offline_store_search`）仅取结论、图表、代表性记录或用户明确的全量/计数需求所需的行数。只有用户明确要全面报告时才跑全面管线，绝不因为工具存在就全部调用。
4. 在 schema 允许范围内用合理的大 pageSize（≤50），取得所需证据 / 样本即停，且不超出显式预算。更多调用必须有“缺失结论”的正当理由，不能只为填满章节。不得用样本分布冒充全量结论。
5. 复用当前任务 / 报告内的相同请求（含首屏规划数据）；不要为渲染重跑 compose/MCP，用已保存 JSON 本地重渲染。不自动重试、不重复拉取同一统计或明细、不并行独立拉取相同数据。任何补充查询必须先列缺口并复用已返回记录。
6. `total_pages` / `remaining_pages` 是按请求 pageSize 的估算；短而非空页面仍有剩余记录时在预算内继续。只有稳定有效的 total 等于实际扫描条数才算完整采集；错误、提前空页、重复页、total 变化/缺失、数量溢出均视为不完整。显式预算 / 样本停止即部分采集，绝不宣称全量。
7. 预算不足以支撑用户要求的关键结论时：先说明证据缺口与预计需要追加的调用数，再请求扩大授权（提高 `--max-pages`）；不静默降级结论，也不擅自扩大计费范围。

分页收集默认一次明细调用预算 `--max-pages 1`（仅 `store_bigdata_offline_store_search` 检索明细分页；企业模糊补全、品牌门店、分布统计不翻页）；明细接口的 total、实际取数、完整性披露写入报告 `data_source.pagination`，报告级去重统计写入 `data_source.call_usage`。

## MCP 服务入口

- MCP 服务当前名称：线下门店运营（连接仍使用原服务目录标识）。

- 上游 MCP 项目：`handaas-mcp-server/store-mcp-server`（位于 `HANDAAS_MCP_SERVER_ROOT` 或本仓库同级目录）。
- Remote MCP：设置环境变量 `STORE_MCP_URL`（streamable-http），可选 `STORE_MCP_TOKEN`。
- 本地 MCP：设置 `HANDAAS_MCP_SERVER_ROOT` 指向 `handaas-mcp-server` 仓库根目录；该 server 自己的 `.env` 提供 `INTEGRATOR_ID` / `SECRET_ID` / `SECRET_KEY`。
- 首次真实查询前，运行 `scripts/mcp_client.py ping` 与 `scripts/mcp_client.py list-tools` 验证连通。

## 按需加载 references

- 不清楚该 MCP 有哪些工具、参数、返回字段、何时调用：`references/mcp-tools-reference.md`。
- 报告结构、章节、质量底线、渲染工作流：`references/report-output.md`。

## 意图路由

| 用户意图 | 内部工作流 |
| --- | --- |
| 查一家公司的餐饮品牌门店与分布 | 企业模式：`compose_report.py --enterprise ...` |
| 门店分布统计（按品牌 id） | 企业模式自动取首个品牌 `brandId` 调 `restaurant_branch_stats` |
| 按店铺名称 / 品牌 / 分类 / 地区检索线下门店 | 检索模式：`compose_report.py --store-name/--brand/--category [--address] ...` |
| 只给企业关键词（不是全称） | 先 `store_bigdata_fuzzy_search` 补全全称，再查详情（企业模式） |
| 只要 JSON / 只要 HTML / 只要 Markdown | 用 `--output`（JSON）或 `--report-output`（HTML+MD），或 `render_report.py` 重渲染 |
| 连接 / 工具不存在 / 传参错误 | `mcp_client.py ping` / `list-tools` 排查；报脱敏后的缺失项 |

## Golden path for 店铺大数据报告

1. **选择模式**：若用户提供企业主体 → 企业模式；若用户提供店铺名称 / 品牌 / 分类 → 检索模式。
2. **企业模式**：若输入含“公司/集团/有限/院/厂/中心/事务所/合作社/合伙”等后缀视为全称；否则调 `store_bigdata_fuzzy_search` 取首个命中。
   - 调 `store_bigdata_company_restaurant_branches`（matchKeyword=企业全称）→ 旗下品牌列表 + 门店总数。
   - 取首个品牌的 `brandId` → 调 `store_bigdata_restaurant_branch_stats`（matchKeyword=品牌 id）→ 城市 / 省份分布。
3. **检索模式**：调 `store_bigdata_offline_store_search`（ooStoreName / ooStoreBrandList / ooStoreCalClassification / address）→ 线下门店检索明细（分页，默认 1 页预算；按 total 驱动、在 `--max-pages` 预算内翻页，超出预算在报告中披露未纳入条数）。
4. **组装统一报告**：核心分析含餐饮品牌门店（表）、餐饮门店分布统计（表）、线下门店检索明细（表）。
5. **渲染三件套**：`compose_report.py --enterprise ... | --store-name ... --output ... --report-output ...` 直接产出 JSON + HTML + Markdown。
6. **返回路径**：返回 JSON、HTML、Markdown 文件路径，以及模式与企业全称 / 检索条件映射、数据口径。

- **渲染前置检查**：执行会产出含图表 HTML / PDF 的报告命令前，先验证 `node --version` 与本 skill 自带 `assets/vendor/echarts.min.js` 存在；内嵌静态 SVG 的生成需要 Node.js（推荐当前 LTS，无需 npm 包），缺失时报告生成明确报错。查看已生成的 HTML 与 Markdown 输出不需要 Node。

## 脚本速查
以下采集示例只生成待审校草稿（`data_source.semantic_review.status=pending`）；最终报告须按上方门禁用 `review_report.py` 生成。

```bash
# 校验连接配置（脱敏）
python scripts/validate_config.py --allow-placeholders

# 连通性自测
python scripts/mcp_client.py ping
python scripts/mcp_client.py list-tools

# 干跑 — 企业模式（不调真实 API）
python scripts/compose_report.py \
  --enterprise "示例餐饮管理有限公司" \
  --dry-run \
  --output output/store.json \
  --report-output output/store.html

# 真实查询 — 企业模式（需 MCP 连接就绪）
python scripts/compose_report.py \
  --enterprise "示例餐饮管理有限公司" \
  --output output/store.json \
  --report-output output/store.html

# 检索模式 — 按店铺名称 / 品牌 / 分类 / 地区
python scripts/compose_report.py \
  --store-name "示例咖啡" --brand "示例" --category "餐饮,咖啡厅" --address "广东省,广州市" \
  --output output/store_search.json \
  --report-output output/store_search.html

# 检索模式 — 明细分页预算（默认 --max-pages 1，按 total 驱动翻页）
python scripts/compose_report.py \
  --store-name "示例咖啡" --page-size 50 --max-pages 2 \
  --output output/store_search.json \
  --report-output output/store_search.html

# 手动调单个工具
python scripts/mcp_client.py call-tool \
  --tool store_bigdata_company_restaurant_branches \
  --arguments-json '{"matchKeyword": "示例餐饮管理有限公司", "keywordType": "name"}'

# 重渲染已有 JSON
python scripts/render_report.py --input output/store.json --output output/store.html
python scripts/render_report.py --input output/store.json --output output/store.md
```

## 输出字段

- `subject`：模式（enterprise / search）、企业全称（企业模式）/ 门店检索条件（检索模式）、是否自动补全。
- `abstract` / `summary`：封面摘要与详细摘要。
- `metrics`：旗下门店总数、品牌数量、覆盖城市数、覆盖省份、线下门店检索结果（按模式填充）。
- `caliber`：匹配对象、匹配方式、数据范围、产品、局限。
- `core_analysis`：餐饮品牌门店（表）、餐饮门店分布统计（表）、线下门店检索明细（表）。
- `representative_records`：代表性门店 / 品牌记录。
- `insights`：结构化解读（门店资产规模 / 品牌矩阵 / 地域覆盖 / 门店集中度）。
- `data_source`：MCP server、数据产品、生成时间、是否 dry-run、模式、明细分页披露（pagination）与调用去重统计（call_usage）。

## 内容整理与交付审校

生成后按“原始值 → 规范标签 → 证据位置”逐项整理，保留原始值供核对。`subject.keywordType`、`subject.matchKeyword` 等机器字段保留在 JSON 供系统集成，只从 caliber / 正文可见文本中移除内部代码：

1. **主体 ≠ 检索条件**：企业模式按企业主体；检索模式的条件（店铺分类、地区、品牌、地址）是并列筛选，不拼成企业名。标题/口径写“店铺分类：…；地区：…”，不写“汽车服务,汽车维修、广东省,广州市”。
2. **品牌级汇总可能重复**：`门店总数(汇总)` 是各品牌 `门店数` 字段相加，未去重；不得称为“实体门店总数”。品牌数、类别数只表示上游返回记录数。
3. **地区统计是 Top 样本**：城市/省份表通常只返回前 10 行。`覆盖城市数` 改为 `已返回城市数`，并披露“合计 706 家 / 主力品牌 3005 家（23.5%）”；CR3 只在已返回样本内计算，不推全国覆盖。
4. **检索明细清洗**：`店铺排名 113001.0` 显示为 `113,001`，`人均价格 195.0` 显示为 `195 元`；实际品牌/地区/地址全空时隐藏空列，验证列全同值时合并为一条说明；人均价格在汽车服务/药店场景标“上游字段，语义可能不适用”。
5. **状态只做样本统计**：营业/关闭下架的条数只针对当前返回样本，并同时给出命中总量；不推算全量在营率、停业率或经营质量。
6. **交付前自检**：正文不出现 `keywordType` 等内部参数；不写“门店数量=品牌影响力”“城市越分散风险越低”等无证据结论。

离线复核已有 JSON（不调用 MCP）：`python scripts/store_content_review.py --input <report.json> --out-dir <dir>`；纯函数为 `store_content_review.apply_content_review(report)`。

<!-- DOMAIN_DELIVERABLES_SKILL_DOC -->
### 领域原生高价值交付物（Deliverables）

当传入 `--output` 或 `--report-output` 时，采集草稿与 `review_report.py` 终稿会在同目录自动生成下列领域原生交付物（写入 `payload["deliverables"]`）：

- `门店扩张与分布台账_<主体>.xlsx`（``xlsx``）：4-Sheet 门店台账（门店扩张总览 / 品牌与省市分布 / 线下门店明细 / 餐饮供应链线索）
- `门店全国布局地图与看板_<主体>.html`（``map_html``）：基于本地 `assets/china-geo.json` 离线绘制的中国省份热力地图 `<svg>` + 门店分布交互看板，零外部 CDN

- **控制参数**：`--no-deliverables` 可跳过上述扩展交付物生成；`--basic-only` 可关闭扩展 MCP 探测调用（当前已兼容新增工具：`store_bigdata_catering_suppliers`）。
- **反幻觉边界**：严格区分企业绑定门店画像与 `--store-name` 关键词检索模式；营业状态与在营门店数以官方最新门店名录复核为准。

若 API 调用失败，明确报出缺失的配置 / 缺失的工具 / MCP 错误 / 参数校验错误 / 上游网络错误，给出 dry-run 命令或配置步骤，绝不暴露密钥。

### 草稿 → AI 审校 → 最终交付

1. **采集一次，只出草稿**：本 Skill 的采集脚本（`compose_report.py` 或 `compose_fusion_report.py`，以脚本速查为准）在正常生成和 `--dry-run` 时都于写盘前标记 `data_source.semantic_review.status=pending`，产出 `output/draft.json` 与 `output/draft.html`/`draft.md`。后两者只是预览，不能交付；`apply_content_review`、`organize_report` 等确定性整理不等于实际 AI 审校。
2. **实际阅读再判断**：当前 AI 智能体打开 draft，逐项阅读 `subject`、`core_analysis`、`metrics`、`caliber`、`analysis_request`、`data_source`，按含义做标准化归类、3–5 句三层摘要和有证据的洞察；只引用本报告实际存在的 JSON Pointer，数字逐字取自所引 values，保留否定、最高/至少/至多、试用期/转正后、仅限/部分、疑似/待定/已失效等限定；无数据不生成事实或业务判断。
3. **准备审校请求**：`python scripts/review_report.py --input output/draft.json --request output/review-request.json`。该命令只读草稿，不调用 MCP、外部模型 API，也不新增查询。
4. **写回实际判断**：按请求的 `response_fields` 将逐句摘要、标准化和含 evidence 的洞察写入 `output/ai-review.json`；`source_sha256` 必须与请求一致。字段与 JSON Pointer 规则见 `references/report-output.md`。
5. **应用并核对成品**：`python scripts/review_report.py --input output/draft.json --review output/ai-review.json --output output/final/report.json --report-output output/final/report.html`；核对最终 JSON、HTML、Markdown（目录、图表、空章节）后才交付。不得停在审校请求文件，也不得另存手工润色件冒充最终报告。
6. **展示纪律**：空板块连标题和目录一起隐藏；真实 `0`/`False` 原样保留；失败或未查询只在口径限制中简述，不补 0、不推断“无风险”或“无数据”。空维度只影响展示，不从 `quality_report` 分母抹去未覆盖维度；AI 标准化/摘要是解释视图，不新增数据来源或源数据覆盖率。
