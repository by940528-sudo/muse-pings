# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-25 20:15 JST（epoch 1798197306）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：22（used 687→709，remaining 4291）
- 卡住 54 项（blocker_idle×9、closed_issue_open_rows×1、progress_stalled×5、stale_unblocked×39）
- GitHub 侧 4 处读不到（unknown 不当干净）

## 卡住 54 项

- [progress_stalled] 板行 9781 （tssl#185）#9781（owner bai6）进度停滞：最后进度 1798194023（epoch）、阶段「验证」、已完成 4/4，指针 /home/hatch/workspace/team-next/progress/9781.json（owner bai6）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 9804 （ops#1062）#9804（owner bai12）进度停滞：最后进度 1798194753（epoch）、阶段「pr-rework-wait」、已完成 640/640，指针 /home/hatch/workspace/team-next/progress/9804.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 9806 （ops#1064）#9806（owner bai12）进度停滞：最后进度 1798194764（epoch）、阶段「pr-rereview-wait」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/9806.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 9955 （ops#1087）#9955（owner bai6）进度停滞：最后进度 1798191172（epoch）、阶段「等池审」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/9955.json（owner bai6）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 9958 （ops#1089）#9958（owner bai6）进度停滞：最后进度 1798193876（epoch）、阶段「review」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/9958.json（owner bai6）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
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
- [stale_unblocked] 板行 9814 （ops#1072）#9814（owner pool）无未满足前置，静默起算=1798184721（max(updated=1798184721, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9819 （ops#1076）#9819（owner pool）无未满足前置，静默起算=1798184721（max(updated=1798184721, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9821 （ops#1078）#9821（owner pool）无未满足前置，静默起算=1798184721（max(updated=1798184721, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9859 （ops#1075）#9859（owner pool）无未满足前置，静默起算=1798191150（max(updated=1798191150, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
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
- [stale_unblocked] 板行 9924 （ops#1047）#9924（owner pool）无未满足前置，静默起算=1798187855（max(updated=1798187855, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9925 （tssl#181）#9925（owner pool）无未满足前置，静默起算=1798187855（max(updated=1798187855, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9926 （sw#195）#9926（owner pool）无未满足前置，静默起算=1798187855（max(updated=1798187855, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9927 （ops#1044）#9927（owner pool）无未满足前置，静默起算=1798187855（max(updated=1798187855, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9932 （ops#1037）#9932（owner pool）无未满足前置，静默起算=1798188008（max(updated=1798188008, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9960 （ops#1089）#9960（owner pool）无未满足前置，静默起算=1798189526（max(updated=1798189526, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9963 （ops#1065）#9963（owner pool）无未满足前置，静默起算=1798189804（max(updated=1798189804, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9964 （ops#1086）#9964（owner pool）无未满足前置，静默起算=1798189810（max(updated=1798189810, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9968 （ops#1069）#9968（owner pool）无未满足前置，静默起算=1798190018（max(updated=1798190018, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9983 （ops#1062）#9983（owner pool）无未满足前置，静默起算=1798191181（max(updated=1798191181, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9985 （ops#1034）#9985（owner pool）无未满足前置，静默起算=1798191184（max(updated=1798191184, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9986 （ops#1048）#9986（owner pool）无未满足前置，静默起算=1798191184（max(updated=1798191184, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9987 （ops#1054）#9987（owner pool）无未满足前置，静默起算=1798191184（max(updated=1798191184, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9988 （ops#1055）#9988（owner pool）无未满足前置，静默起算=1798191184（max(updated=1798191184, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9989 （ops#1057）#9989（owner pool）无未满足前置，静默起算=1798191184（max(updated=1798191184, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9990 （ops#1072）#9990（owner pool）无未满足前置，静默起算=1798191184（max(updated=1798191184, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9991 （ops#1076）#9991（owner pool）无未满足前置，静默起算=1798191184（max(updated=1798191184, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9992 （ops#1078）#9992（owner pool）无未满足前置，静默起算=1798191184（max(updated=1798191184, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [blocker_idle] 板行 9787 #9787（owner pool）等 #9786（owner pool，ready）已 326 分钟，#9786 自 updated 起静默 210 分钟；下游共 5 行受影响（#9787、#9788、#9790、#9792、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9786（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9792 #9792（owner pool）等 #9786（owner pool，ready）已 325 分钟，#9786 自 updated 起静默 210 分钟；下游共 5 行受影响（#9787、#9788、#9790、#9792、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9786（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9796 #9796（owner pool）等 #9795（owner pool，ready）已 324 分钟，#9795 自 updated 起静默 210 分钟；下游共 2 行受影响（#9796、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9795（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9820 #9820（owner pool）等 #9819（owner pool，ready）已 315 分钟，#9819 自 updated 起静默 210 分钟；下游共 2 行受影响（#9820、#9830）（owner pool）
  - 建议：催 pool 推进或收口 #9819（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9785（owner pool，ready）已 310 分钟，#9785 自 updated 起静默 292 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9785（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9794（owner pool，ready）已 310 分钟，#9794 自 updated 起静默 210 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9794（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9797（owner pool，ready）已 310 分钟，#9797 自 updated 起静默 210 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9797（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9814（owner pool，ready）已 310 分钟，#9814 自 updated 起静默 210 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9814（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9830 #9830（owner pool）等 #9821（owner pool，ready）已 310 分钟，#9821 自 updated 起静默 210 分钟（owner pool）
  - 建议：催 pool 推进或收口 #9821（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [closed_issue_open_rows] 板行 9955 （ops#1087）ops#1087 已 closed 但名下仍有 1 行 open（#9955）「[规范][去中心化] 规范变更最终口径移出 bai0 专属、改池裁」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 久未更新归因计数

- stale_unblocked:attribution-row ×23
- stale_unblocked:pool-unclaimed ×16
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 读不到（不当干净）

- 4 个 ref 的 GitHub 状态读不到
- ops#1091：issues/1091 HTTP 404: by940528-sudo/muse-ops#1091 不在 world facts（generated_at=1798196849）
- ops#1092：issues/1092 HTTP 404: by940528-sudo/muse-ops#1092 不在 world facts（generated_at=1798196849）
- ops#1093：issues/1093 HTTP 404: by940528-sudo/muse-ops#1093 不在 world facts（generated_at=1798196849）
- sw#195：issues/195 HTTP 404: by940528-sudo/sword-world-2-5#195 不在 world facts（generated_at=1798196849）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai1：未核销整跳 1 次/24h，已核销 3 次（核销行 #9928），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 1 次/24h，已核销 4 次（核销行 #9757），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai14：未核销整跳 1 次/24h，已核销 3 次（核销行 #9900），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai16：未核销整跳 0 次/24h，已核销 3 次（核销行 #10005），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai17：未核销整跳 0 次/24h，已核销 3 次（核销行 #9901），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai3：未核销整跳 2 次/24h，已核销 11 次（核销行 #10006），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai4：未核销整跳 1 次/24h，已核销 2 次（核销行 #9387），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
