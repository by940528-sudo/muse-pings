# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-22 04:56 JST（epoch 1797882985）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：7（used 1132→1139，remaining 3861）
- 卡住 10 项（board_gh_conflict×1、progress_stalled×3、ready_unclaimed×1、stale_entity×5）

## 卡住 10 项

- [progress_stalled] 板行 6886 （ops#801）#6886（owner bai8）进度停滞：最后进度 1797875881（epoch）、阶段「waiting-prereq」、已完成 5，指针 /home/hatch/workspace/team-next/progress/6886.json（owner bai8）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 7251 （sw#69）#7251（owner bai7）进度停滞：最后进度 1797880584（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/7251.json（owner bai7）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 7256 （ops#800）#7256（owner bai8）进度停滞：最后进度 1797881073（epoch）、阶段「awaiting-pool-review-7351」、已完成 6/6，指针 /home/hatch/workspace/team-next/progress/7256.json（owner bai8）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [ready_unclaimed] 板行 7371 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai1、bai3、bai4、bai5、bai6、bai7、bai8、bai9、bai10、bai11、bai12、bai14）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [board_gh_conflict] 板行 7251 （sw#69）sw#69 已合入但行 #7251 未 done（owner bai7）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [stale_entity] 板行 7073 （ops#852）ops#852（单）非阻塞静默超 1.5 小时（起算=1797874066，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「[SW2.5开发][F02] F02 キャンペーン/セッション/参加：ロビー正式」，静默可行动行 #7311（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_entity] 板行 7075 （ops#854）ops#854（单）非阻塞静默超 1.5 小时（起算=1797874091，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「[SW2.5开发][F18B] F18b 電子版閲覧 S13：目次/頁移動/検索」，静默可行动行 #7313（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_entity] 板行 7076 （ops#855）ops#855（单）非阻塞静默超 1.5 小时（起算=1797874103，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「[SW2.5开发][F78] F07/F08 行動ログ与判定：S09/汎用ダイス」，静默可行动行 #7314（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_entity] 板行 7077 （ops#856）ops#856（单）非阻塞静默超 1.5 小时（起算=1797874116，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「[SW2.5开发][G1] 設計確定 G1：U6 角色数据形 + F04/F05」，静默可行动行 #7316（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_entity] 板行 7079 （ops#857）ops#857（单）非阻塞静默超 1.5 小时（起算=1797877558，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「[SW2.5开发][G2] 設計確定 G2：U5/U7 效果DSL与战斗 + F」，静默可行动行 #7317（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账

## 久未更新归因计数

- stale_entity:issue:actionable-silent ×5
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai10：未核销整跳 1 次/24h，已核销 2 次（核销行 #6515），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 1 次/24h，已核销 4 次（核销行 #7201），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai2：未核销整跳 2 次/24h，已核销 2 次（核销行 #6061），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 0 次/24h，已核销 3 次（核销行 #6213），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai9：未核销整跳 0 次/24h，已核销 3 次（核销行 #7102），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
