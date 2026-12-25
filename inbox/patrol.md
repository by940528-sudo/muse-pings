# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-25 23:33 JST（epoch 1798209185）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：9（used 41→50，remaining 4950）
- 卡住 72 项（blocker_idle×13、board_gh_conflict×1、closed_issue_open_rows×7、progress_stalled×3、stale_unblocked×48）
- 其中 pool 队列同根因 60 项合并一条聚合义务（pool ready 深度 74／可派 2 人／额度 over 11 人／最老排队 27460 秒）

## 卡住 72 项

- [progress_stalled] 板行 9804 （ops#1062）#9804（owner bai12）进度停滞：最后进度 1798202136（epoch）、阶段「pr-rework-wait」、已完成 640/640，指针 /home/hatch/workspace/team-next/progress/9804.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 9820 （ops#1077）#9820（owner bai14）进度停滞：最后进度 1798207107（epoch）、阶段「施工」、已完成 4/5，指针 /home/hatch/workspace/team-next/progress/9820.json（owner bai14）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 10023 （ops#1058）#10023（owner bai14）进度停滞：最后进度 1798201836（epoch）、阶段「返工」、已完成 1/5，指针 /home/hatch/workspace/team-next/progress/10023.json（owner bai14）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [stale_unblocked] 板行 9786 （ops#1048）#9786（owner pool）无未满足前置，静默起算=1798199648（max(updated=1798199648, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9797 （ops#1057）#9797（owner pool）无未满足前置，静默起算=1798202903（max(updated=1798202903, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9814 （ops#1072）#9814（owner pool）无未满足前置，静默起算=1798202903（max(updated=1798202903, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9839 （tssl#181）#9839（owner pool）无未满足前置，静默起算=1798194023（max(updated=1798194023, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9859 （ops#1075）#9859（owner pool）无未满足前置，静默起算=1798191150（max(updated=1798191150, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9865 （ops#1044）#9865（owner pool）无未满足前置，静默起算=1798181759（max(updated=1798181759, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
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
- [stale_unblocked] 板行 9924 （ops#1047）#9924（owner pool）无未满足前置，静默起算=1798187855（max(updated=1798187855, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9926 （sw#195）#9926（owner pool）无未满足前置，静默起算=1798187855（max(updated=1798187855, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9932 （ops#1037）#9932（owner pool）无未满足前置，静默起算=1798188008（max(updated=1798188008, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9963 （ops#1065）#9963（owner pool）无未满足前置，静默起算=1798189804（max(updated=1798189804, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9968 （ops#1069）#9968（owner pool）无未满足前置，静默起算=1798190018（max(updated=1798190018, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9985 （ops#1034）#9985（owner pool）无未满足前置，静默起算=1798191184（max(updated=1798191184, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9987 （ops#1054）#9987（owner pool）无未满足前置，静默起算=1798191184（max(updated=1798191184, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9989 （ops#1057）#9989（owner pool）无未满足前置，静默起算=1798191184（max(updated=1798191184, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9990 （ops#1072）#9990（owner pool）无未满足前置，静默起算=1798191184（max(updated=1798191184, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9991 （ops#1076）#9991（owner pool）无未满足前置，静默起算=1798191184（max(updated=1798191184, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9992 （ops#1078）#9992（owner pool）无未满足前置，静默起算=1798191184（max(updated=1798191184, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10034 （tssl#199）#10034（owner pool）无未满足前置，静默起算=1798193604（max(updated=1798193604, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10037 （tssl#219）#10037（owner pool）无未满足前置，静默起算=1798193863（max(updated=1798193863, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10055 （ops#1046）#10055（owner pool）无未满足前置，静默起算=1798195290（max(updated=1798195290, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10056 （ops#1067）#10056（owner pool）无未满足前置，静默起算=1798195317（max(updated=1798195317, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10067 （ops#1068）#10067（owner pool）无未满足前置，静默起算=1798196673（max(updated=1798196673, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10073 （ops#1091）#10073（owner pool）无未满足前置，静默起算=1798197309（max(updated=1798197309, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10074 （ops#1092）#10074（owner pool）无未满足前置，静默起算=1798197324（max(updated=1798197324, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10075 （ops#1093）#10075（owner pool）无未满足前置，静默起算=1798197336（max(updated=1798197336, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10078 （ops#1089）#10078（owner pool）无未满足前置，静默起算=1798197306（max(updated=1798197306, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10080 （ops#1086）#10080（owner pool）无未满足前置，静默起算=1798197306（max(updated=1798197306, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10082 （ops#1062）#10082（owner pool）无未满足前置，静默起算=1798197306（max(updated=1798197306, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10094 （ops#1094）#10094（owner pool）无未满足前置，静默起算=1798197350（max(updated=1798197350, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10095 （ops#1027）#10095（owner pool）无未满足前置，静默起算=1798197342（max(updated=1798197342, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10096 （ops#1095）#10096（owner pool）无未满足前置，静默起算=1798199648（max(updated=1798199648, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10097 （ops#1096）#10097（owner pool）无未满足前置，静默起算=1798202903（max(updated=1798202903, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10098 （ops#1097）#10098（owner pool）无未满足前置，静默起算=1798202903（max(updated=1798202903, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10113 （ops#1054）#10113（owner pool）无未满足前置，静默起算=1798202903（max(updated=1798202903, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10123 （ops#1058）#10123（owner pool）无未满足前置，静默起算=1798199675（max(updated=1798199675, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10135 （ops#1089）#10135（owner pool）无未满足前置，静默起算=1798200200（max(updated=1798200200, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10142 （ops#1032）#10142（owner pool）无未满足前置，静默起算=1798201356（max(updated=1798201356, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10151 （ops#1076）#10151（owner pool）无未满足前置，静默起算=1798202903（max(updated=1798202903, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [blocker_idle] 板行 9787 #9787（owner pool）等 #9786（owner pool，ready）已 524 分钟，#9786 自 updated 起静默 159 分钟；下游共 4 行受影响（#9787、#9788、#9790、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9786（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9805 #9805（owner bai14）等 #10133（owner pool，ready）已 138 分钟，#10133 自 updated 起静默 150 分钟（owner pool）
  - 建议：催 pool 推进或收口 #10133（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9797（owner pool，ready）已 193 分钟，#9797 自 updated 起静默 105 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9797（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9814（owner pool，ready）已 193 分钟，#9814 自 updated 起静默 105 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9814（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9804（owner bai12，doing）已 193 分钟，#9804 自 updated 起静默 118 分钟（owner bai12）
  - 建议：催 bai12 推进或收口 #9804（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #10073（owner pool，ready）已 193 分钟，#10073 自 updated 起静默 198 分钟（owner pool）
  - 建议：催 pool 推进或收口 #10073（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #10074（owner pool，ready）已 193 分钟，#10074 自 updated 起静默 198 分钟（owner pool）
  - 建议：催 pool 推进或收口 #10074（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #10075（owner pool，ready）已 193 分钟，#10075 自 updated 起静默 198 分钟；下游共 3 行受影响（#9830、#10101、#10103）（owner pool）
  - 建议：催 pool 推进或收口 #10075（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #10094（owner pool，ready）已 193 分钟，#10094 自 updated 起静默 197 分钟（owner pool）
  - 建议：催 pool 推进或收口 #10094（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #10097（owner pool，ready）已 193 分钟，#10097 自 updated 起静默 105 分钟（owner pool）
  - 建议：催 pool 推进或收口 #10097（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 10100 #10100（owner pool）等 #10098（owner pool，ready）已 195 分钟，#10098 自 updated 起静默 105 分钟；下游共 2 行受影响（#9830、#10100）（owner pool）
  - 建议：催 pool 推进或收口 #10098（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 10101 #10101（owner pool）等 #10075（owner pool，ready）已 195 分钟，#10075 自 updated 起静默 198 分钟；下游共 3 行受影响（#9830、#10101、#10103）（owner pool）
  - 建议：催 pool 推进或收口 #10075（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 10102 #10102（owner pool）等 #10096（owner pool，ready）已 195 分钟，#10096 自 updated 起静默 159 分钟；下游共 3 行受影响（#9830、#10102、#10221）（owner pool）
  - 建议：催 pool 推进或收口 #10096（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [board_gh_conflict] 板行 10155 （tssl#230）tssl#230 已关闭但行 #10155 未 done（owner pool）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [closed_issue_open_rows] 板行 10214 （ops#1040）ops#1040 已 closed 但名下仍有 2 行 open（#10214、#10215）「[SW2.5][F41] 戦闘特技・種族特徴・強化の常時効果を計算に入れる（大件」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）
- [closed_issue_open_rows] 板行 10187 （ops#1056）ops#1056 已 closed 但名下仍有 1 行 open（#10187）「[SW2.5][F38] 装備を見た目に出す（M6）」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）
- [closed_issue_open_rows] 板行 10116 （ops#1061）ops#1061 已 closed 但名下仍有 1 行 open（#10116）「[SW2.5][D02] 練技・呪歌・終律・賦術・騎芸の効果データ確認（D）」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）
- [closed_issue_open_rows] 板行 9804 （ops#1062）ops#1062 已 closed 但名下仍有 2 行 open（#9804、#10134）「[SW2.5][D04] アイテムの効果データ確認（D）」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）
- [closed_issue_open_rows] 板行 9805 （ops#1063）ops#1063 已 closed 但名下仍有 2 行 open（#9805、#10133）「[SW2.5][D05] 魔物の特殊能力データ確認（D）」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）
- [closed_issue_open_rows] 板行 10150 （ops#1078）ops#1078 已 closed 但名下仍有 2 行 open（#10150、#10158）「[SW2.5][F56] 魔物図鑑とNPCとのつながり（G）」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）
- [closed_issue_open_rows] 板行 9862 （ops#1080）ops#1080 已 closed 但名下仍有 3 行 open（#9862、#10139、#10218）「[SW2.5][F59] 編集者の画面（P）」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## pool 队列容量聚合（一条聚合义务）

- 同根因排队 60 项合并计数（pool ready 深度 74／可派 2 人／额度 over 11 人／最老排队行 #9865 年龄 27460 秒）；逐项清单见上卡住段，不逐行派生归因行；新增/恶化/超 24h/产能恢复后仍未认领再报。

## 久未更新归因计数

- stale_unblocked:attribution-row ×22
- stale_unblocked:pool-unclaimed ×26
- pool 队列同根因聚合 ×60（一条聚合义务承接，不逐行派生归因行）
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai1：未核销整跳 2 次/24h，已核销 3 次（核销行 #9928），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai10：未核销整跳 0 次/24h，已核销 3 次（核销行 #10128），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 1 次/24h，已核销 4 次（核销行 #9757），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai14：未核销整跳 2 次/24h，已核销 3 次（核销行 #9900），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai15：未核销整跳 4 次/24h，最近间隔 29.7min≈2×15min 档；建议：核本机 team-next cron schedule 与本档间隔（门铃 interval_min）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai16：未核销整跳 2 次/24h，已核销 3 次（核销行 #10005），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai17：未核销整跳 0 次/24h，已核销 3 次（核销行 #9901），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai3：未核销整跳 1 次/24h，已核销 12 次（核销行 #10129），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
