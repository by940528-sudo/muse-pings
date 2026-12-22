# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-22 17:03 JST（epoch 1797926607）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：8（used 624→632，remaining 4368）
- 卡住 4 项（closed_issue_open_rows×1、progress_stalled×3）

## 卡住 4 项

- [progress_stalled] 板行 7821 （ops#874）#7821（owner bai0）进度停滞：最后进度 1797917117（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/7821.json（owner bai0）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 7915 （ops#873）#7915（owner bai0）进度停滞：最后进度 1797922791（epoch）、阶段「停步留痕」、已完成 0/2，指针 /home/hatch/workspace/team-next/progress/7915.json（owner bai0）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 7926 （ops#873）#7926（owner bai0）进度停滞：最后进度 1797922817（epoch）、阶段「停步留痕」、已完成 0/1，指针 /home/hatch/workspace/team-next/progress/7926.json（owner bai0）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [closed_issue_open_rows] 板行 7928 （ops#823）ops#823 已 closed 但名下仍有 1 行 open（#7928）「[SW2.5 实施链 4.2/5] 表記正規化：同物异形统一＋格式检查器钉住」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai10：未核销整跳 2 次/24h，已核销 1 次（核销行 #6515），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 2 次/24h，已核销 4 次（核销行 #7592），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai9：未核销整跳 1 次/24h，已核销 2 次（核销行 #7102），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
