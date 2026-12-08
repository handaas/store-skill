# 线下连锁门店扩张、多品牌对比与区域拓客（`store-skill`）

面向连锁拓展、消费研究与本地商业服务团队，支持单品牌门店盘点与 50 家代表单店明细导出、多品牌门店规模与客单价并排对比（`--brands`），以及按区域、品类与联系方式条件筛选导出本地线下门店拓展名单，输出交互网页看板、A4 PDF 报告、Excel 台账、文字速报与 `data.json`。

## 一句话安装

```bash
pip install -r store-skill/requirements.txt

# （可选）配置远端门店 MCP 服务地址与令牌；未配置时自动连接本地 handaas-mcp-server
export STORE_MCP_URL="https://mcp.handaas.com/store/store_bigdata"
export STORE_MCP_TOKEN="<你的专属令牌>"
```

> **令牌安全提示**：专属 `STORE_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，请勿写入 URL、代码仓库、日志或对话记录中，如发生泄露请立即轮换。

## 使用方法

### 1. 离线样例快速验证

```bash
python3 store-skill/scripts/collect_data.py \
  --enterprise "示例连锁餐饮有限公司" --dry-run \
  --output-dir store-skill/output/v2/dry_demo --build
```

### 2. 单品牌门店分布与代表门店盘点

```bash
python3 store-skill/scripts/collect_data.py \
  --enterprise "瑞幸咖啡（中国）有限公司" \
  --output-dir store-skill/output/v2/store_case \
  --build --pdf
```

### 3. 多品牌门店横向对比

```bash
python3 store-skill/scripts/collect_data.py \
  --brands "瑞幸咖啡,库迪咖啡" \
  --output-dir store-skill/output/v2/store_brands_compare \
  --build --pdf
```

### 4. 区域 + 品类 + 带联系方式本地门店拓客

```bash
python3 store-skill/scripts/collect_data.py \
  --region "上海" --category "美食,咖啡" --with-contact --page-size 50 \
  --output-dir store-skill/output/v2/store_sh_coffee \
  --build --pdf
```

### 5. 交付质量检查

```bash
python3 store-skill/scripts/verify_gate.py --dir store-skill/output/v2/store_case
```
