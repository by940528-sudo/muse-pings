# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-25 18:33 JST（epoch 1798191184）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：18（used 128→146，remaining 4854）
- 卡住 42 项（blocker_idle×16、progress_stalled×1、stale_unblocked×25）
- GitHub 侧 2 处读不到（unknown 不当干净）

## 卡住 42 项

- [progress_stalled] 板行 9918 （ops#1040）#9918（owner bai11）进度停滞：最后进度 1798188833（epoch）、阶段「競合解消」、已完成 1/5，指针 /home/hatch/workspace/team-next/progress/9918.json（owner bai11）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [stale_unblocked] 板行 9777 （ops#1034）#9777（owner pool）无未满足前置，静默起算=1798184721（max(updated=1798184721, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9785 （ops#1047）#9785（owner pool）无未满足前置，静默起算=1798179788（max(updated=1798179788, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9786 （ops#1048）#9786（owner pool）无未满足前置，静默起算=1798184721（max(updated=1798184721, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9794 （ops#1054）#9794（owner pool）无未满足前置，静默起算=1798184721（max(updated=1798184721, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9795 （ops#1055）#9795（owner pool）无未满足前置，静默起算=1798184721（max(updated=1798184721, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9797 （ops#1057）#9797（owner pool）无未满足前置，静默起算=1798184721（max(updated=1798184721, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9809 （ops#1067）#9809（owner pool）无未满足前置，静默起算=1798178107（max(updated=1798178107, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9810 （ops#1068）#9810（owner pool）无未满足前置，静默起算=1798178124（max(updated=1798178124, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9812 （ops#1070）#9812（owner pool）无未满足前置，静默起算=1798178165（max(updated=1798178165, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9814 （ops#1072）#9814（owner pool）无未满足前置，静默起算=1798184721（max(updated=1798184721, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9816 （ops#1074）#9816（owner pool）无未满足前置，静默起算=1798178272（max(updated=1798178272, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9819 （ops#1076）#9819（owner pool）无未满足前置，静默起算=1798184721（max(updated=1798184721, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9821 （ops#1078）#9821（owner pool）无未满足前置，静默起算=1798184721（max(updated=1798184721, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9865 （ops#1044）#9865（owner pool）无未满足前置，静默起算=1798181759（max(updated=1798181759, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9889 （ops#1060）#9889（owner pool）无未满足前置，静默起算=1798184765（max(updated=1798184765, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9890 （ops#1061）#9890（owner pool）无未满足前置，静默起算=1798184765（max(updated=1798184765, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9891 （ops#1062）#9891（owner pool）无未满足前置，静默起算=1798184765（max(updated=1798184765, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9892 （ops#1063）#9892（owner pool）无未满足前置，静默起算=1798184765（max(updated=1798184765, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9893 （ops#1064）#9893（owner pool）无未满足前置，静默起算=1798184765（max(updated=1798184765, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9894 （ops#1065）#9894（owner pool）无未满足前置，静默起算=1798184765（max(updated=1798184765, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9895 （ops#1066）#9895（owner pool）无未满足前置，静默起算=1798184765（max(updated=1798184765, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9896 （ops#1067）#9896（owner pool）无未满足前置，静默起算=1798184765（max(updated=1798184765, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9897 （ops#1068）#9897（owner pool）无未满足前置，静默起算=1798184765（max(updated=1798184765, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9898 （ops#1070）#9898（owner pool）无未满足前置，静默起算=1798184765（max(updated=1798184765, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9899 （ops#1074）#9899（owner pool）无未满足前置，静默起算=1798184765（max(updated=1798184765, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [blocker_idle] 板行 9778 #9778（owner pool）等 #9777（owner pool，ready）已 236 分钟，#9777 自 updated 起静默 108 分钟；下游共 11 行受影响（#9778、#9779、#9791、#9792、#9813、#9815、#9824、#9826、#9827、#9828、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9777（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9787 #9787（owner pool）等 #9786（owner pool，ready）已 224 分钟，#9786 自 updated 起静默 108 分钟；下游共 5 行受影响（#9787、#9788、#9790、#9792、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9786（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9791 #9791（owner pool）等 #9777（owner pool，ready）已 223 分钟，#9777 自 updated 起静默 108 分钟；下游共 11 行受影响（#9778、#9779、#9791、#9792、#9813、#9815、#9824、#9826、#9827、#9828、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9777（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9792 #9792（owner pool）等 #9786（owner pool，ready）已 223 分钟，#9786 自 updated 起静默 108 分钟；下游共 5 行受影响（#9787、#9788、#9790、#9792、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9786（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9792 #9792（owner pool）等 #9777（owner pool，ready）已 223 分钟，#9777 自 updated 起静默 108 分钟；下游共 11 行受影响（#9778、#9779、#9791、#9792、#9813、#9815、#9824、#9826、#9827、#9828、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9777（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9796 #9796（owner pool）等 #9795（owner pool，ready）已 222 分钟，#9795 自 updated 起静默 108 分钟；下游共 2 行受影响（#9796、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9795（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9820 #9820（owner pool）等 #9819（owner pool，ready）已 213 分钟，#9819 自 updated 起静默 108 分钟；下游共 2 行受影响（#9820、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9819（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9785（owner pool，ready）已 208 分钟，#9785 自 updated 起静默 190 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9785（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9794（owner pool，ready）已 208 分钟，#9794 自 updated 起静默 108 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9794（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9797（owner pool，ready）已 208 分钟，#9797 自 updated 起静默 108 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9797（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9810（owner pool，ready）已 208 分钟，#9810 自 updated 起静默 218 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9810（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9812（owner pool，ready）已 208 分钟，#9812 自 updated 起静默 217 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9812（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9814（owner pool，ready）已 208 分钟，#9814 自 updated 起静默 108 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9814（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9816（owner pool，ready）已 208 分钟，#9816 自 updated 起静默 215 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9816（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9821（owner pool，ready）已 208 分钟，#9821 自 updated 起静默 108 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9821（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9809（owner pool，ready）已 208 分钟，#9809 自 updated 起静默 218 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9809（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说

## relay-pending 1 项（blocker owner=bai0，聚合巡查不唤醒；blocker 静默超 24h 恢复聚合报告）

- [blocker_idle] 板行 9781 #9781（owner bai6）等 #9853（owner bai0，ready）已 180 分钟，#9853 自 updated 起静默 180 分钟；下游共 2 行受影响（#9781、#9839）（owner bai0）
  - 建议：relay-pending：等 bai0 推进或收口 #9853，聚合巡查不重复唤醒，静默超 24h 恢复报告

## 久未更新归因计数

- stale_unblocked:attribution-row ×11
- stale_unblocked:pool-unclaimed ×14
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 读不到（不当干净）

- 2 个 ref 的 GitHub 状态读不到
- pings#476：issues/476 HTTP 404: by940528-sudo/muse-pings#476 不在 world facts（generated_at=1798190737）
- sw#195：issues/195 HTTP 404: by940528-sudo/sword-world-2-5#195 不在 world facts（generated_at=1798190737）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai1：未核销整跳 0 次/24h，已核销 3 次（核销行 #9928），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 1 次/24h，已核销 4 次（核销行 #9757），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai14：未核销整跳 0 次/24h，已核销 3 次（核销行 #9900），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai16：未核销整跳 3 次/24h，最近间隔 44.1min≈3×15min 档；建议：核本机 team-next cron schedule 与本档间隔（门铃 interval_min）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai17：未核销整跳 0 次/24h，已核销 3 次（核销行 #9901），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai3：未核销整跳 3 次/24h，已核销 9 次（核销行 #9734），最近间隔 44.8min≈3×15min 档；建议：核本机 team-next cron schedule 与本档间隔（门铃 interval_min）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai4：未核销整跳 1 次/24h，已核销 3 次（核销行 #9387），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
