# 市场情绪面板（Phase 1 可运行版）

仿「韭圈儿情绪面板」核心展示与交互的静态站：静态 HTML + 每日自动更新数据。

> **数据与合规提示**：8 项指标中 `rp`/`qschsl` 为自建，**其余 6 项为代理抓取的公开面板数据**（见 `meta.sources.proxy`）。本仓库为公开仓库，数据仅供个人学习与内部研究参考，**对外发布前须将代理项切为自建并替换品牌**。任何情况下都不构成投资建议。

## 自动更新架构（2026-12-18 起）

站点静态页发布一次（WorkBuddy Sites，链接固定），**数据由 GitHub Actions 每日更新到本仓库 `data/mood.json`，前端运行时从 `raw.githubusercontent.com` 实时拉取**，不再需要 WorkBuddy 每次重发站点（省 WorkBuddy 积分）。

- 定时：`.github/workflows/daily.yml`，每日 UTC 00:30（北京 08:30）跑 `build_all.py` → `verify.py --offline` → commit/push `data/`。
- 密钥：`MX_APIKEY` 存于仓库 Settings → Secrets and variables → Actions；前端与仓库代码均不含密钥。
- 前端数据源优先级：`GitHub raw → 站点 ./data/mood.json → localStorage 快照 → HTML 内嵌种子`。任一环失败自动降级，页面永不白屏。
- 启用前提：仓库为 public（raw 免鉴权），Settings → Pages 可选开启作备用托管；首次需手动 workflow_dispatch 触发验证。
- 积分说明：WorkBuddy 积分已省；妙想（东财）积分仍每天约 2 次查询（自建 rp/qschsl），这是数据源本身成本。

## 文件结构
```
mood-dashboard/
├── index.html                  页面（内嵌种子快照作降级）
├── assets/js/app.js            渲染逻辑（fetch/校验/降级/交互）
├── collector/run.py            采集脚本（零第三方依赖）
├── verify.py                   全量验证脚本
├── data/mood.json              面板数据（每日更新）
├── data/manifest.json          数据版本清单
└── .github/workflows/daily.yml 每日定时配置
```

## 快速开始
```bash
# 本地服务（用实时数据）
python -m http.server 8899
# 浏览器打开 http://127.0.0.1:8899/index.html

# 更新数据
python collector/build_all.py             # 统一采集（2 self + 6 proxy）
python collector/run.py --dry-run         # 只校验不写入

# 验证
python verify.py                          # 全量（含联网）
python verify.py --offline                # 离线
```

## 数据契约
`data/mood.json`：
- `meta.date` / `meta.version`：数据日期与版本
- `composite.value`：综合情绪 = 8 项分位均值
- `panels[]`：`key`/`value`(0-100 分位)/`state_level`(1积极/2中立/3谨慎)/`fen`(多窗口)/`desc`/`source`

三档阈值：≤33 积极(#11B66E) / ≤66 中立(#1E88FF) / >66 谨慎(#FF2525)

## 自动更新
GitHub Actions 每日 UTC 00:30（北京 08:30）触发 `daily.yml`：采集 → 校验 → 检测变更 → 提交推送。失败自动重试 3 次，可在 Actions 页手动 `workflow_dispatch` 补跑。

## 降级链（保证不白屏）
1. GitHub raw 拉取成功 → 云端数据
2. 失败 → 站点随附 `./data/mood.json`
3. 再失败 → localStorage 快照
4. 全失败 → HTML 内嵌种子快照

## 已知限制
- 路线 A 抓取上游数据仅用于个人学习/内部展示，对外发布前须切路线 B 并替换品牌。
- 本仓库为 public（raw 免鉴权必需），切勿提交任何密钥；`MX_APIKEY` 仅存于 Actions Secrets。
- `panels[].raw` 当前是分位序列末值，非经济原始值（详情页已标注）。
- Plan 2 混合模式：2 项 self（rp/qschsl）+ 6 项 proxy；pcr/magic 有短期数据但无10年历史，暂未自建。
