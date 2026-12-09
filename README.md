# AI 情报看板
板块1（已完成待确认）：Anthropic / OpenAI / Google DeepMind 官方新闻 + 关联图。
- `scripts/fetch_news.py` 抓取（OpenAI、DeepMind 用 RSS；Anthropic 无 RSS，解析新闻页，失败会在页面显示，不会静默用旧数据）
- `scripts/build_graph.py` 计算关联（标题相似度 + `config/entities.json` 实体词表），输出 `site/data/news.js`
- `site/index.html` 静态页面；`.github/workflows/update-news.yml` 每日更新
- 使用前把 `config/sources.json` 里的 user_agent 换成你的邮箱。

板块2（已完成待确认）：GitHub 每周新增星标前十
- `scripts/fetch_github.py`：读取 GitHub Trending 周榜页面里的“本周新增星标”，取前 10，再用 GitHub 官方 API 核对总星标；保留历史以显示上周排名变化和自测增量
- `scripts/notify_github.py`：每周一封邮件；工作流 `.github/workflows/update-github.yml`（每周一）

板块3（已完成待确认）：8 家机构 13F 持仓变动
- `config/institutions.json`：机构与 SEC 备案号（CIK）；Pershing 的持仓已并入母公司 Pershing Square Inc. 的申报，配置里有说明
- `scripts/fetch_13f.py`：每 3 小时查一次 EDGAR，只有出现新申报才下载持仓并计算变动；`scripts/notify_13f.py`：新申报时发邮件
- 工作流 `.github/workflows/update-13f.yml`
