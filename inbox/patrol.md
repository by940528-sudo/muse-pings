# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-25 17:37 JST（epoch 1798187855）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：17（used 143→160，remaining 4840）
- 卡住 20 项（blocker_idle×9、stale_unblocked×11）
- GitHub 侧 2 处读不到（unknown 不当干净）

## 卡住 20 项

- [stale_unblocked] 板行 9785 （ops#1047）#9785（owner pool）无未满足前置，静默起算=1798179788（max(updated=1798179788, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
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
- [stale_unblocked] 板行 9839 （tssl#181）#9839（owner pool）无未满足前置，静默起算=1798179550（max(updated=1798179550, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9860 （sw#195）#9860（owner pool）无未满足前置，静默起算=1798181567（max(updated=1798181567, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9865 （ops#1044）#9865（owner pool）无未满足前置，静默起算=1798181759（max(updated=1798181759, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [blocker_idle] 板行 9813 #9813（owner pool）等 #9808（owner pool，ready）已 161 分钟，#9808 自 updated 起静默 163 分钟；下游共 2 行受影响（#9813、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9808（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9820 #9820（owner pool）等 #9806（owner pool，ready）已 158 分钟，#9806 自 updated 起静默 163 分钟；下游共 2 行受影响（#9820、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9806（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9785（owner pool，ready）已 153 分钟，#9785 自 updated 起静默 135 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9785（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9810（owner pool，ready）已 153 分钟，#9810 自 updated 起静默 162 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9810（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9812（owner pool，ready）已 153 分钟，#9812 自 updated 起静默 162 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9812（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9816（owner pool，ready）已 153 分钟，#9816 自 updated 起静默 160 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9816（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9807（owner pool，ready）已 153 分钟，#9807 自 updated 起静默 163 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9807（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9809（owner pool，ready）已 153 分钟，#9809 自 updated 起静默 163 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9809（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9862 #9862（owner pool）等 #9860（owner pool，ready）已 104 分钟，#9860 自 updated 起静默 105 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9860（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说

## relay-pending 2 项（blocker owner=bai0，聚合巡查不唤醒；blocker 静默超 24h 恢复聚合报告）

- [blocker_idle] 板行 9781 #9781（owner bai6）等 #9853（owner bai0，ready）已 125 分钟，#9853 自 updated 起静默 125 分钟（owner bai0）
  - 建议：relay-pending：等 bai0 推进或收口 #9853，聚合巡查不重复唤醒，静默超 24h 恢复报告
- [blocker_idle] 板行 9861 #9861（owner bai10）等 #9868（owner bai0，ready）已 93 分钟，#9868 自 updated 起静默 94 分钟（owner bai0）
  - 建议：relay-pending：等 bai0 推进或收口 #9868，聚合巡查不重复唤醒，静默超 24h 恢复报告

## 久未更新归因计数

- stale_unblocked:pool-unclaimed ×11
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 读不到（不当干净）

- 2 个 ref 的 GitHub 状态读不到
- sw#195：issues/195 HTTP 404: by940528-sudo/sword-world-2-5#195 不在 world facts（generated_at=1798187445）
- tssl#209：issues/209 HTTP 404: TSSL-ISI/sword-world-2-5-1#209 不在组织仓状态发布面（generated_at=1798187737）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai1：未核销整跳 3 次/24h，最近间隔 44.9min≈3×15min 档；建议：核本机 team-next cron schedule 与本档间隔（门铃 interval_min）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai11：未核销整跳 1 次/24h，已核销 4 次（核销行 #9757），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai14：未核销整跳 0 次/24h，已核销 3 次（核销行 #9900），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai17：未核销整跳 0 次/24h，已核销 3 次（核销行 #9901），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai3：未核销整跳 2 次/24h，已核销 9 次（核销行 #9734），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai4：未核销整跳 1 次/24h，已核销 3 次（核销行 #9387），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
