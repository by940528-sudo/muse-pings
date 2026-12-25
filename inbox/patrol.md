# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-26 05:54 JST（epoch 1798232053）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：3（used 254→257，remaining 4743）
- 卡住 40 项（blocker_idle×6、closed_issue_open_rows×1、owner_silent×2、progress_stalled×3、stale_entity×1、stale_unblocked×27）
- 其中 pool 队列同根因 32 项合并一条聚合义务（pool ready 深度 36（深度构成：归因存量 2／能力门 19（confirmed 0＋suspected 19）／真可认领 15）／可派 2 人／额度 over 8 人／最老排队 44078 秒）

## 卡住 40 项

- [progress_stalled] 板行 9786 （ops#1048）#9786（owner bai7）进度停滞：最后进度 1798225424（epoch）、阶段「施工」、已完成 3/5，指针 /home/hatch/workspace/team-next/progress/9786.json（owner bai7）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 9820 （ops#1077）#9820（owner bai14）进度停滞：最后进度 1798228653（epoch）、阶段「施工」、已完成 4/5，指针 /home/hatch/workspace/team-next/progress/9820.json（owner bai14）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 10295 （ops#1093）#10295（owner bai15）进度停滞：最后进度 1798229097（epoch）、阶段「返工」、已完成 1/3，指针 /home/hatch/workspace/team-next/progress/10295.json（owner bai15）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [owner_silent] 板行 9786 （ops#1048）bai7（owner bai7）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）
- [owner_silent] 板行 9820 （ops#1077）bai14（owner bai14）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）
- [stale_unblocked] 板行 9932 （ops#1037）#9932（owner pool）无未满足前置，静默起算=1798188008（max(updated=1798188008, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9968 （ops#1069）#9968（owner pool）无未满足前置，静默起算=1798190018（max(updated=1798190018, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10034 （tssl#199）#10034（owner pool）无未满足前置，静默起算=1798193604（max(updated=1798193604, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10055 （ops#1046）#10055（owner pool）无未满足前置，静默起算=1798195290（max(updated=1798195290, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10151 （ops#1076）#10151（owner pool）无未满足前置，静默起算=1798202903（max(updated=1798202903, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10152 （ops#1076）#10152（owner pool）无未满足前置，静默起算=1798209153（max(updated=1798209153, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10190 （tssl#203）#10190（owner pool）无未满足前置，静默起算=1798204751（max(updated=1798204751, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10238 （ops#1068）#10238（owner pool）无未满足前置，静默起算=1798209585（max(updated=1798209585, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10247 （ops#1102）#10247（owner pool）无未满足前置，静默起算=1798210327（max(updated=1798210327, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10248 （ops#1102）#10248（owner pool）无未满足前置，静默起算=1798210342（max(updated=1798210342, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10260 （ops#1102）#10260（owner pool）无未满足前置，静默起算=1798212854（max(updated=1798212854, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10261 （ops#1044）#10261（owner pool）无未满足前置，静默起算=1798212955（max(updated=1798212955, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10264 （ops#1065）#10264（owner pool）无未满足前置，静默起算=1798213467（max(updated=1798213467, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10292 （tssl#233）#10292（owner pool）无未满足前置，静默起算=1798217343（max(updated=1798217343, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10300 （ops#1104）#10300（owner pool）无未满足前置，静默起算=1798218223（max(updated=1798218223, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10308 （ops#1092）#10308（owner pool）无未满足前置，静默起算=1798219560（max(updated=1798219560, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10310 （ops#1032）#10310（owner pool）无未满足前置，静默起算=1798220118（max(updated=1798220118, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10312 （ops#1058）#10312（owner pool）无未满足前置，静默起算=1798220224（max(updated=1798220224, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10324 （ops#1105）#10324（owner pool）无未满足前置，静默起算=1798221887（max(updated=1798221887, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10328 （ops#1057）#10328（owner pool）无未满足前置，静默起算=1798224598（max(updated=1798224598, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10332 （ops#1091）#10332（owner pool）无未满足前置，静默起算=1798222613（max(updated=1798222613, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10335 （tssl#252）#10335（owner pool）无未满足前置，静默起算=1798223254（max(updated=1798223254, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10346 （ops#1077）#10346（owner pool）无未满足前置，静默起算=1798224614（max(updated=1798224614, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10353 （ops#286）#10353（owner pool）无未满足前置，静默起算=1798224614（max(updated=1798224614, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10365 （tssl#230）#10365（owner pool）无未满足前置，静默起算=1798224789（max(updated=1798224789, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10367 （ops#1094）#10367（owner pool）无未满足前置，静默起算=1798224831（max(updated=1798224831, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10389 （ops#1075）#10389（owner pool）无未满足前置，静默起算=1798226623（max(updated=1798226623, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [blocker_idle] 板行 9787 #9787（owner pool）等 #9786（owner bai7，doing）已 905 分钟，#9786 自 updated 起静默 111 分钟；下游共 4 行受影响（#9787、#9788、#9790、#9830）（owner bai7）
  - 建议：催 bai7 推进或收口 #9786（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 10142 #10142（owner bai17）等 #10310（owner pool，ready）已 170 分钟，#10310 自 updated 起静默 199 分钟（owner pool）
  - 建议：催 pool 推进或收口 #10310（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 10221 #10221（owner pool）等 #10399（owner pool，ready）已 75 分钟，#10399 自 updated 起静默 79 分钟；下游共 3 行受影响（#9830、#10221、#10401）（owner pool）
  - 建议：催 pool 推进或收口 #10399（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 10325 #10325（owner pool）等 #10324（owner pool，ready）已 169 分钟，#10324 自 updated 起静默 169 分钟（owner pool）
  - 建议：催 pool 推进或收口 #10324（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 10392 #10392（owner pool）等 #10390（owner pool，ready）已 82 分钟，#10390 自 updated 起静默 83 分钟；下游共 3 行受影响（#9830、#10384、#10392）（owner pool）
  - 建议：催 pool 推进或收口 #10390（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 10401 #10401（owner pool）等 #10399（owner pool，ready）已 75 分钟，#10399 自 updated 起静默 79 分钟；下游共 3 行受影响（#9830、#10221、#10401）（owner pool）
  - 建议：催 pool 推进或收口 #10399（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [closed_issue_open_rows] 板行 10372 （ops#1096）ops#1096 已 closed 但名下仍有 2 行 open（#10372、#10373）「[SW2.5][F64] 記録帳（#183新指示書）」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）
- [stale_entity] 板行 9786 （ops#1048）ops#1048（单）非阻塞静默超 1.5 小时（起算=1798225424，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「[SW2.5][F26] 冒険の大地図（M2）」，静默可行动行 #9786（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账

## pool 队列容量聚合（一条聚合义务）

- 同根因排队 32 项合并计数（pool ready 深度 36（深度构成：归因存量 2／能力门 19（confirmed 0＋suspected 19）／真可认领 15）／可派 2 人／额度 over 8 人／最老排队行 #9932 年龄 44078 秒）；逐项清单见上卡住段，不逐行派生归因行；新增/恶化/超 24h/产能恢复后仍未认领再报。

## 久未更新归因计数

- stale_entity:issue:actionable-silent ×1
- stale_unblocked:attribution-row ×2
- stale_unblocked:pool-unclaimed ×25
- pool 队列同根因聚合 ×32（一条聚合义务承接，不逐行派生归因行）
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai1：未核销整跳 1 次/24h，已核销 10 次（核销行 #10273），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai10：未核销整跳 0 次/24h，已核销 13 次（核销行 #10355），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 0 次/24h，已核销 25 次（核销行 #10356），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai13：未核销整跳 1 次/24h，已核销 28 次（核销行 #10357），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai14：未核销整跳 1 次/24h，已核销 5 次（核销行 #10256），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai15：未核销整跳 1 次/24h，已核销 8 次（核销行 #10358），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai16：未核销整跳 2 次/24h，已核销 3 次（核销行 #10005），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai3：未核销整跳 1 次/24h，已核销 21 次（核销行 #10359），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai5：未核销整跳 0 次/24h，已核销 23 次（核销行 #10360），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai6：未核销整跳 0 次/24h，已核销 3 次（核销行 #10361），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 1 次/24h，已核销 3 次（核销行 #10362），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai8：未核销整跳 1 次/24h，已核销 13 次（核销行 #10363），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
