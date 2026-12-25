# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-25 16:46 JST（epoch 1798184765）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：9（used 209→218，remaining 4782）
- 卡住 22 项（blocker_idle×11、stale_unblocked×11）
- GitHub 侧 1 处读不到（unknown 不当干净）

## 卡住 22 项

- [stale_unblocked] 板行 9802 （ops#1060）#9802（owner pool）无未满足前置，静默起算=1798177980（max(updated=1798177980, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9803 （ops#1061）#9803（owner pool）无未满足前置，静默起算=1798177998（max(updated=1798177998, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9804 （ops#1062）#9804（owner pool）无未满足前置，静默起算=1798178015（max(updated=1798178015, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9805 （ops#1063）#9805（owner pool）无未满足前置，静默起算=1798178033（max(updated=1798178033, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9806 （ops#1064）#9806（owner pool）无未满足前置，静默起算=1798178051（max(updated=1798178051, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9807 （ops#1065）#9807（owner pool）无未满足前置，静默起算=1798178070（max(updated=1798178070, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9808 （ops#1066）#9808（owner pool）无未满足前置，静默起算=1798178089（max(updated=1798178089, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9809 （ops#1067）#9809（owner pool）无未满足前置，静默起算=1798178107（max(updated=1798178107, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9810 （ops#1068）#9810（owner pool）无未满足前置，静默起算=1798178124（max(updated=1798178124, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9812 （ops#1070）#9812（owner pool）无未满足前置，静默起算=1798178165（max(updated=1798178165, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9816 （ops#1074）#9816（owner pool）无未满足前置，静默起算=1798178272（max(updated=1798178272, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [blocker_idle] 板行 9813 #9813（owner pool）等 #9808（owner pool，ready）已 110 分钟，#9808 自 updated 起静默 111 分钟；下游共 2 行受影响（#9813、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9808（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9820 #9820（owner pool）等 #9806（owner pool，ready）已 106 分钟，#9806 自 updated 起静默 112 分钟；下游共 2 行受影响（#9820、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9806（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9785（owner pool，ready）已 101 分钟，#9785 自 updated 起静默 83 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9785（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9810（owner pool，ready）已 101 分钟，#9810 自 updated 起静默 111 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9810（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9812（owner pool，ready）已 101 分钟，#9812 自 updated 起静默 110 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9812（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9816（owner pool，ready）已 101 分钟，#9816 自 updated 起静默 108 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9816（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9802（owner pool，ready）已 101 分钟，#9802 自 updated 起静默 113 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9802（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9803（owner pool，ready）已 101 分钟，#9803 自 updated 起静默 113 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9803（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9804（owner pool，ready）已 101 分钟，#9804 自 updated 起静默 113 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9804（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9807（owner pool，ready）已 101 分钟，#9807 自 updated 起静默 112 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9807（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9809（owner pool，ready）已 101 分钟，#9809 自 updated 起静默 111 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9809（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说

## relay-pending 1 项（blocker owner=bai0，聚合巡查不唤醒；blocker 静默超 24h 恢复聚合报告）

- [blocker_idle] 板行 9781 #9781（owner bai6）等 #9853（owner bai0，ready）已 73 分钟，#9853 自 updated 起静默 73 分钟（owner bai0）
  - 建议：relay-pending：等 bai0 推进或收口 #9853，聚合巡查不重复唤醒，静默超 24h 恢复报告

## 久未更新归因计数

- stale_unblocked:pool-unclaimed ×11
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 读不到（不当干净）

- 1 个 ref 的 GitHub 状态读不到
- sw#195：issues/195 HTTP 404: by940528-sudo/sword-world-2-5#195 不在 world facts（generated_at=1798184445）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 1 次/24h，已核销 4 次（核销行 #9757），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai14：未核销整跳 3 次/24h，最近间隔 60.5min≈4×15min 档；建议：核本机 team-next cron schedule 与本档间隔（门铃 interval_min）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai17：未核销整跳 3 次/24h，最近间隔 46.4min≈3×15min 档；建议：核本机 team-next cron schedule 与本档间隔（门铃 interval_min）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai3：未核销整跳 1 次/24h，已核销 9 次（核销行 #9734），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai4：未核销整跳 1 次/24h，已核销 3 次（核销行 #9387），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
