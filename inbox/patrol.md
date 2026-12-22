# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-22 19:32 JST（epoch 1797935578）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：7（used 396→403，remaining 4597）
- 卡住 7 项（blocker_idle×1、expected_wait_expired×2、progress_stalled×2、ready_unclaimed×1、stale_unblocked×1）
- GitHub 侧 1 处读不到（unknown 不当干净）

## 卡住 7 项

- [progress_stalled] 板行 7675 （ops#865）#7675（owner bai1）进度停滞：最后进度 1797932200（epoch）、阶段「巡扫第八轮完成」、已完成 8，指针 /home/hatch/workspace/team-next/progress/7675.json（owner bai1）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 8058 （ops#876）#8058（owner bai6）进度停滞：最后进度 1797933446（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/8058.json（owner bai6）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [stale_unblocked] 板行 7949 （ops#858）#7949（owner bai0）无未满足前置，静默起算=1797926375（max(updated=1797926375, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai0）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [blocker_idle] 板行 7950 #7950（owner bai8）等 #7949（owner bai0，ready）已 80 分钟，#7949 自 updated 起静默 153 分钟（owner bai0）
  - 建议：催 bai0 推进或收口 #7949（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 8088 （ops#884）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai5、bai8、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [expected_wait_expired] 板行 7703 （ops#872）#7703（owner bai7）预期等待到期（until=1797934640）未终结，证据 https://github.com/by940528-sudo/muse-ops/issues/872#issuecomment-7946519112（owner bai7）
  - 建议：非当事人认领 pool decide 再裁（续期须新证据/恢复/改派/豁免）；当事人回避
- [expected_wait_expired] 板行 7732 （ops#872）#7732（owner bai7）预期等待到期（until=1797934640）未终结，证据 https://github.com/by940528-sudo/muse-ops/issues/872#issuecomment-7946519112（owner bai7）
  - 建议：非当事人认领 pool decide 再裁（续期须新证据/恢复/改派/豁免）；当事人回避

## 久未更新归因计数

- stale_unblocked:named-owner-silent ×1
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 读不到（不当干净）

- 1 个 ref 的 GitHub 状态读不到
- tssl#71：issues/71 HTTP 404: TSSL-ISI/sword-world-2-5-1#71 不在 world facts（generated_at=1797935509）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai10：未核销整跳 2 次/24h，已核销 1 次（核销行 #6515），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 2 次/24h，已核销 4 次（核销行 #7592），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai9：未核销整跳 1 次/24h，已核销 2 次（核销行 #7102），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
