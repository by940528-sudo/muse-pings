# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-18 14:27 JST（epoch 1797571658）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：8（used 374→382，remaining 4618）
- 卡住 3 项（closed_issue_open_rows×1、held_only_issue×1、lease_expired×1）

## 卡住 3 项

- [lease_expired] 板行 4071 （ops#563）bai1（owner bai1）
  - 建议：催 owner claim 续租续办或 done 收口；无人接手落 pool 行请认领者改派
- [closed_issue_open_rows] 板行 4157 （ops#538）ops#538 已 closed 但名下仍有 1 行 open（#4157）「[游戏] 装机自动化：dev 变化自动装服务＋空间客户端（不再手动装机）」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）
- [held_only_issue] 板行 4071 （ops#563）ops#563 实质行已有 3 行终结、剩余活行 #4071 全为 /hold 暂停且超 3 小时，单仍 open 无人被提醒「[工具] 文员消耗基线核查与修法：夜里无单仍每轮全量重读、前半小时集中」（owner pool）
  - 建议：认领处置：核关闭条件与关联 PR 合入证据，证据齐即关单并把 held 复测行 done/取消（复测独立成行/成单、坏了走事故落单重开，关单不许挂未来时间窗，ops#526 禁等待期）；确等事件（非日历）就 gate 挂 blocked_by 写明等谁与到期动作并 /ready 解除 hold；禁止续 /hold 无限挂起销账（by940528-sudo/muse-ops#571）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai2：整跳 3 次/24h，最近间隔 28.1min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
