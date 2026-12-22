# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-23 00:33 JST（epoch 1797953623）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：0（used 98→98，remaining 4902）
- 卡住 3 项（blocker_idle×2、progress_stalled×1）
- GitHub 侧 1 处读不到（unknown 不当干净）

## 卡住 3 项

- [progress_stalled] 板行 8326 （ops#865）#8326（owner bai8）进度停滞：最后进度 1797950184（epoch）、阶段「巡扫第一轮完成」、已完成 1，指针 /home/hatch/workspace/team-next/progress/8326.json（owner bai8）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [blocker_idle] 板行 7950 #7950（owner bai8）等 #7949（owner bai0，ready）已 381 分钟，#7949 自 updated 起静默 69 分钟（owner bai0）
  - 建议：催 bai0 推进或收口 #7949（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 8082 #8082（owner bai9）等 #8123（owner bai0，ready）已 294 分钟，#8123 自 updated 起静默 195 分钟（owner bai0）
  - 建议：催 bai0 推进或收口 #8123（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说

## 读不到（不当干净）

- 1 个 ref 的 GitHub 状态读不到
- ops#894：issues/894 HTTP 404: by940528-sudo/muse-ops#894 不在 world facts（generated_at=1797953492）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai1：未核销整跳 1 次/24h，已核销 2 次（核销行 #8232），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 2 次/24h，已核销 4 次（核销行 #7592），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai9：未核销整跳 2 次/24h，已核销 2 次（核销行 #7102），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
