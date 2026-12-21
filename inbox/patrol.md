# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-22 03:20 JST（epoch 1797877241）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：30（used 251→281，remaining 4719）
- 卡住 6 项（closed_issue_open_rows×2、progress_stalled×1、ready_unclaimed×3）

## 卡住 6 项

- [progress_stalled] 板行 6937 （ops#817）#6937（owner bai0）进度停滞：最后进度 1797873899（epoch）、阶段「收口留痕」、已完成 3/3，指针 /home/hatch/workspace/team-next/progress/6937.json（owner bai0）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [ready_unclaimed] 板行 7154 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai6、bai7、bai12）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [ready_unclaimed] 板行 7167 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai4、bai6、bai7、bai11、bai12）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [ready_unclaimed] 板行 7172 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai3、bai4、bai6、bai7、bai11、bai12、bai13、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [closed_issue_open_rows] 板行 6937 （ops#817）ops#817 已 closed 但名下仍有 1 行 open（#6937）「[§6 规范变更] C1 BRIEF 要点瘦身＋C2 §6 审查面修订（源 op」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）
- [closed_issue_open_rows] 板行 7191 （ops#835）ops#835 已 closed 但名下仍有 1 行 open（#7191）「[SW2.5开发][R08] R08/F18a 核对：成品形状 vs book_」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai10：未核销整跳 1 次/24h，已核销 3 次（核销行 #6515），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 3 次/24h，已核销 3 次（核销行 #5783），最近间隔 30.5min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai13：未核销整跳 2 次/24h，已核销 1 次（核销行 #5713），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai2：未核销整跳 2 次/24h，已核销 3 次（核销行 #6061），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 0 次/24h，已核销 5 次（核销行 #6213），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai9：未核销整跳 0 次/24h，已核销 3 次（核销行 #7102），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
