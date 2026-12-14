# data-dashboard — 数据聚合看板

一屏总览个人数据。采集多源 → 统一 JSON → 单页 HTML。

## 数据流

```mermaid
flowchart LR
    A[GitHub API] --> C[collect.py]
    B[语雀 MCP] --> C
    C --> E[(data/dashboard.json)]
    E --> F[template/index.html]
    F --> G[docs/index.html]
```

## 数据源

| 源 | 方式 | 采集内容 |
|---|---|---|
| GitHub | REST + GraphQL（urllib，token） | 贡献数（近 1/7/30/365 天，近一年含提交/issue/PR/评审构成）、仓库数、open PR/Issue、Star 榜、最近活跃 |
| 语雀 | mcporter → `yuque_get_editor_center` | 知识库/文档/小记数、字数、编辑次数/天数、获赞 |

## 用法

```bash
cd code/data-dashboard
python3 collect.py                 # 采集 + 渲染
python3 collect.py --collect-only  # 只采集
python3 collect.py --render-only   # 只渲染
```

产物：
- `data/dashboard.json` — 中间数据
- `docs/index.html` — 单页看板（GitHub Pages 源）

## 自动更新

`.github/workflows/update.yml` 每天北京时间 00:00 运行，也支持在 Actions 页面手动触发。流程会依次执行回归测试、双源采集、完整性校验、提交并推送 `main`。

需要在仓库 **Settings → Secrets and variables → Actions** 配置：

- `DASHBOARD_GITHUB_TOKEN`：可读取本人仓库与 commit search 的 GitHub PAT。
- `YUQUE_COOKIE`：语雀登录 Cookie。
- `YUQUE_CTOKEN`：Cookie 中的 `yuque_ctoken` 值。

活跃度统一用 GitHub「贡献数」口径（GraphQL `contributionsCollection`），和 GitHub 个人主页的贡献图一致；不用 commit 搜索接口——搜索只索引近一年、且有延迟，2026-12 实测个人主页近一年 7225 条贡献（其中提交 7108 条），搜索口径只有 7020 条。

「累计贡献」：GitHub 贡献接口只覆盖近一年，累计值靠每日快照增量加算——每次采集把「近一年贡献」和上一份快照比，新增的差值并入累计，`total_added` 记录本次增量、`total_through` 记录累计统计到的日期。累计值只增不减：某天净贡献为负（旧贡献被挤出一年窗口）时不会倒扣，同一天重复运行也不重复计数。近一年窗口按「此刻往前 365 天」滚动，和个人主页的「in the last year」一致。

看板展示累计贡献（卡片副行给出近一年贡献与提交 / issue / PR 构成）与近 1/7/30/365 天贡献趋势。

## 依赖

- Python 3.10+（只用标准库）
- 环境变量（见 `~/.openclaw/secrets/credentials.env`）：
  - `GITHUB_PAT_CLASSIC` 或 `GITHUB_PAT_FINEGRAINED`
- `mcporter` CLI（本地语雀源走 `yuque-mcp`，需本地 MCP server 在线；CI 设置 `YUQUE_COOKIE` / `YUQUE_CTOKEN` 后直接调用 Web API）

## 扩展新源

1. 在 `sources/` 加模块，实现 `collect() -> dict`
2. 在 `collect.py` 的 `SOURCES` 元组注册
3. 模板里按 `DATA.sources.<name>` 渲染

单源失败不影响整体（写入 `{"error": "..."}`）。