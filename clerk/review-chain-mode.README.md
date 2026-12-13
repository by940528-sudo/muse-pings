# 评审链驱动开关（by940528-sudo/muse-ops#297，设计 §9 Phase 2 任务 1）

`review-chain-mode` 文件内容决定评审链驱动方式，文员与 `team next` 每轮现读
（判读正本 `teamlib.review_chain_mode`，环境变量 `TEAM_REVIEW_CHAIN_MODE` 可覆盖演练）：

- `derive`：review／rework／re-review 改派生驱动——收件箱呈现＋本地现算兜底、
  评审进池认领（`team claim <仓>#<PR号>` 落租约行、认领后撤池）、30 分钟无人
  认领超时扩呈现；文员不再预落待审／返工／复审／CI 返工行。
- `legacy`：回滚档——切回文员落行旧路径（代码保留一个 Phase，删旧归子单 2D），
  派生收件箱不进 `team next` 呈现。

改档走 PR 改本文件一字，不改 workflow。文件缺失／内容不可解析时按 `legacy`
处理（宁可回旧路径，不在开关不明时停落行致评审链无人呈现）。冲突 PR 在
`derive` 档不进审查建议、解冲突义务作者优先久等转 pool、收件箱显示冲突状态。
