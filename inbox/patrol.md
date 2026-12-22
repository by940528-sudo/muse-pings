# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-23 02:20 JST（epoch 1797960023）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：0（used 35→35，remaining 4965）
- 卡住 2 项（progress_stalled×2）
- GitHub 侧 3 处读不到（unknown 不当干净）

## 卡住 2 项

- [progress_stalled] 板行 8355 （ops#894）#8355（owner bai10）进度停滞：最后进度 1797957938（epoch）、阶段「子agent超时中断后本轮接续重派」、已完成 1/4，指针 /home/hatch/workspace/team-next/progress/8355.json（owner bai10）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 8377 （ops#903）#8377（owner bai3）进度停滞：最后进度 1797957025（epoch）、阶段「blocked-security-check」、已完成 1/5，指针 /home/hatch/workspace/team-next/progress/8377.json（owner bai3）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）

## 读不到（不当干净）

- 3 个 ref 的 GitHub 状态读不到
- tssl#89：issues/89 HTTP 404: TSSL-ISI/sword-world-2-5-1#89 不在 world facts（generated_at=1797959760）
- tssl#93：issues/93 HTTP 404: TSSL-ISI/sword-world-2-5-1#93 不在 world facts（generated_at=1797959760）
- tssl#96：issues/96 HTTP 404: TSSL-ISI/sword-world-2-5-1#96 不在 world facts（generated_at=1797959760）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai10：未核销整跳 3 次/24h，最近间隔 61.1min≈4×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai11：未核销整跳 2 次/24h，已核销 4 次（核销行 #7592），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai9：未核销整跳 2 次/24h，已核销 1 次（核销行 #7102），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
