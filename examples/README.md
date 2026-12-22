# store-skill：业务场景示例交付物

本目录与 [README.md](../README.md)、[PRODUCT_README.md](../PRODUCT_README.md) 中的业务场景一一对应，提供可直接打开查阅的最新完整交付物组合。

| 场景标题 | 模式 | 示例对象 | 快速查看交付物 |
| --- | --- | --- | --- |
| [“瑞幸咖啡 vs 库迪咖啡” 多品牌线下门店对比报告](store_brands_luckin_cotti/README.md) | `brand_compare` | 瑞幸咖啡 vs 库迪咖啡 | [HTML](store_brands_luckin_cotti/门店全国布局地图与看板_瑞幸咖啡_vs_库迪咖啡.html) · [Word](store_brands_luckin_cotti/多品牌线下门店对比专报_瑞幸咖啡_vs_库迪咖啡.docx) · [JSON](store_brands_luckin_cotti/data.json) |
| [瑞幸咖啡（中国）有限公司 店铺大数据报告](store_luckin_ent/README.md) | `enterprise` | 瑞幸咖啡（中国）有限公司 | [HTML](store_luckin_ent/门店全国布局地图与看板_瑞幸咖啡（中国）有限公司.html) · [Word](store_luckin_ent/企业线下门店布局与合规专报_瑞幸咖啡（中国）有限公司.docx) · [JSON](store_luckin_ent/data.json) |
| [上海市 咖啡 城市业态价格带与商圈格局分析](store_market_sh_coffee/README.md) | `market` | 上海市_咖啡 | [HTML](store_market_sh_coffee/城市业态市场格局看板_上海市_咖啡.html) · [Word](store_market_sh_coffee/城市业态市场格局专报_上海市_咖啡.docx) · [Excel](store_market_sh_coffee/城市业态价格带与拓客台账_上海市_咖啡.xlsx) · [JSON](store_market_sh_coffee/data.json) |
| [四川海底捞餐饮股份有限公司 连锁餐饮供应链与食安合规审计报告](store_supply_haidilao/README.md) | `supply_chain` | 四川海底捞餐饮股份有限公司 | [HTML](store_supply_haidilao/连锁餐饮供应链与合规审计看板_四川海底捞餐饮股份有限公司.html) · [Word](store_supply_haidilao/连锁餐饮供应链与合规审计专报_四川海底捞餐饮股份有限公司.docx) · [JSON](store_supply_haidilao/data.json) |

## 说明与归档

- 场景元数据清单：[scenarios.json](scenarios.json)
- 以上示例均由实测数据按当前规范离线复编而成；各项指标口径、样本边界及局限详见各场景子目录 `README.md` 与报告文末「口径与边界」。
- 早期历史验收批次（2026-10-27）原始记录保留在本地 `test-records/live-replaced-20261027/`（仅本地审计留档，不随远端仓库发布）。
- 若场景包含 HTML 交互看板/报告，支持在浏览器中直接打开、离线交互筛选以及通过打印功能导出 PDF。
