# 机会发现流水线（试验性）

本分支在现有 DeepScientist Web 中新增一个统一入口：

`研究画像 → arXiv 监测 → 机会分析（方向/样品）→ 文献调研与可行性/创新性评估 → 最终推荐 → 用户决定 → 下一轮`

入口在首页顶部导航的“机会发现”，页面地址 `/opportunity`。功能数据位于 `$DEEPSCIENTIST_HOME/opportunity/`，与 quest 文件分开；模型调用复用本机 Codex 登录，不保存额外 API key。

## 页面

- **概览**：当前循环阶段、统计、最近事件。
- **研究画像**：研究重点、实验室能力、约束、arXiv recent 来源、监测窗口、每轮 lead 上限、深度调研上限和定时监测开关等。
- **论文监测**：本轮发现的论文、实验/理论分类、摘要评分和证据限制；支持标题/摘要/作者/标签/方法关键词检索（UTe₂ 与 UTe2 等上下标写法会归一化），可按文章分类和标签筛选，按 arXiv 日期倒序并按日期折叠，筛选后自动分页。
- **机会分析**：AI 从近期通过实验门槛的论文提炼的 `direction` 或 `sample` 线索。
- **机会分析 / 最终推荐**：均支持关键词检索和条件筛选（机会：类型、评估状态；推荐：结论、类型），按最近更新时间倒序并按日期折叠。最终推荐仍支持“接受并创建研究任务 / 继续观察 / 暂不采用”。长列表分页，页面自身可滚动。

## 后端结构

- `src/deepscientist/opportunity/`：画像、存储、arXiv 监测、评分、Codex 结构化输出、提示词、流水线与定时调度。
- `src/deepscientist/daemon/api/` 与 `app.py`：很小的一组 `/api/opportunity/...` 路由及 daemon 启停。
- `src/ui/src/pages/OpportunityPage.tsx`、`src/ui/src/lib/api/opportunity.ts`：新页面和客户端。
- `tests/test_opportunity.py`：解析、评分、画像和存储测试。

## 关键边界

- 监测只读取画像中配置的 arXiv `/list/<category>/recent` 页面；枚举时会检查列表总数和每页条数，不一致时不会推进游标。
- 默认三个来源：`cond-mat.mtrl-sci`、`cond-mat.str-el`、`cond-mat.supr-con` 的 recent 页面。可编辑，但来源必须是 arXiv recent 列表 URL。
- 初筛和评分通过 Codex 的结构化 JSON 输出完成；摘要阶段标记为 `abstract_only`，质量分会向先验收缩，不能当作全文结论。
- 深度调研会进行 web 搜索并保存来源 URL，但仍是初步查新；必须由人工复核。
 在 deep-scout 调用前，流程还会让模型生成多条较宽的 arXiv API 查询，逐条执行、去重并作为必须检查的先例注入提示；结果必须给出 `closest_prior_work` 和 `novelty_audit`。这是为了修补初版 LSCO 审计漏掉 arXiv:2601.01643 的问题。由于仍受 arXiv 覆盖面和查询生成质量限制，“没有命中”不等于首创性结论。
- 定时监测固定在美国东部时间周日–周四 20:10（arXiv 新论文公告后 10 分钟）；美国东部时间周五、周六不运行。自动换算夏令时（北京时间冬季次日 09:10，夏季次日 08:10）。`next_run_at`、错误和运行阶段写入状态文件，重启后会恢复；默认关闭。线程在下一轮之前保持休眠，只在定时点或手动运行/开关请求时唤醒。失败后先按 5、15、45 分钟重试，之后回到下一个固定 arXiv 公告时段；成功一轮后失败计数清零。
- **接受**会创建并启动一个 DeepScientist quest（autonomous workspace、user_gated、24 小时预算，完整 brief 包含 lead、支持论文、深度评估、来源和画像约束），并在推荐卡上显示 `/projects/{quest_id}` 链接。重复接受同一 lead 不会重复创建；创建失败会保留决定并显示错误。**继续观察**和**暂不采用**只记录决定。已有 quest 之后再改决定不会自动停止该 quest，需要到项目页管理。
