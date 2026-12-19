# 机会发现流水线（试验性）

本分支在现有 DeepScientist Web 中新增一个统一入口：

`研究画像 → arXiv 监测 → 机会分析（方向/样品）→ 文献调研与可行性/创新性评估 → 最终推荐 → 用户决定 → 下一轮`

入口在首页顶部导航的“机会发现”，页面地址 `/opportunity`。功能数据位于 `$DEEPSCIENTIST_HOME/opportunity/`，与 quest 文件分开；模型调用复用本机 Codex 登录，不保存额外 API key。

## 页面

- **概览**：当前循环阶段、统计、最近事件。
- **研究画像**：研究重点、实验室能力、约束、arXiv recent 来源、监测窗口、每轮 lead 上限、深度调研上限、循环间隔等。
- **论文监测**：本轮发现的论文、实验/理论分类、摘要评分和证据限制。
- **机会分析**：AI 从近期通过实验门槛的论文提炼的 `direction` 或 `sample` 线索。
- **最终推荐**：经过 Codex web 搜索的文献调研与可行性评估；支持“接受 / 继续观察 / 暂不采用”。

## 后端结构

- `src/deepscientist/opportunity/`：画像、存储、arXiv 监测、评分、Codex 结构化输出、提示词、流水线与持久循环。
- `src/deepscientist/daemon/api/` 与 `app.py`：很小的一组 `/api/opportunity/...` 路由及 daemon 启停。
- `src/ui/src/pages/OpportunityPage.tsx`、`src/ui/src/lib/api/opportunity.ts`：新页面和客户端。
- `tests/test_opportunity.py`：解析、评分、画像和存储测试。

## 关键边界

- 监测只读取画像中配置的 arXiv `/list/<category>/recent` 页面；枚举时会检查列表总数和每页条数，不一致时不会推进游标。
- 默认三个来源：`cond-mat.mtrl-sci`、`cond-mat.str-el`、`cond-mat.supr-con` 的 recent 页面。可编辑，但来源必须是 arXiv recent 列表 URL。
- 初筛和评分通过 Codex 的结构化 JSON 输出完成；摘要阶段标记为 `abstract_only`，质量分会向先验收缩，不能当作全文结论。
- 深度调研会进行 web 搜索并保存来源 URL，但仍是初步查新；必须由人工复核。
- 自动循环是一个 daemon 线程，单飞执行；`next_run_at`、错误和运行阶段写入状态文件，重启后会恢复。自动循环默认关闭。
- “接受”目前只记录用户决定，不会自动创建新 quest；这是下一阶段可扩展的接口。
