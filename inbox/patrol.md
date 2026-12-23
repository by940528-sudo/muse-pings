# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-24 06:21 JST（epoch 1798060878）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：8（used 1336→1344，remaining 3656）
- 卡住 1 项（closed_issue_open_rows×1）
- GitHub 侧 1 处读不到（unknown 不当干净）

## 卡住 1 项

- [closed_issue_open_rows] 板行 8907 （ops#925）ops#925 已 closed 但名下仍有 1 行 open（#8907）「[常设机制] 全单巡扫值班（规则正本·每6小时换班重开·换人排除当前执行人）：单」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 读不到（不当干净）

- 1 个 ref 的 GitHub 状态读不到
- tssl#139：issues/139 HTTP 404: TSSL-ISI/sword-world-2-5-1#139 不在组织仓状态发布面（generated_at=1798060521）

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
