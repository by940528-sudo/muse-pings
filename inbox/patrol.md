# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-22 02:39 JST（epoch 1797874790）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：10（used 939→949，remaining 4051）
- 卡住 11 项（board_gh_conflict×1、progress_stalled×5、ready_unclaimed×5）

## 卡住 11 项

- [progress_stalled] 板行 6886 （ops#801）#6886（owner bai8）进度停滞：最后进度 1797872385（epoch）、阶段「waiting-prereq」、已完成 3/11，指针 /home/hatch/workspace/team-next/progress/6886.json（owner bai8）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 6922 （sw#69）#6922（owner bai2）进度停滞：最后进度 1797872570（epoch）、阶段「park」、已完成 2/5，指针 /home/hatch/workspace/team-next/progress/6922.json（owner bai2）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 6953 （sw#42）#6953（owner bai14）进度停滞：最后进度 1797871143（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/6953.json（owner bai14）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 6963 （sw#42）#6963（owner bai12）进度停滞：最后进度 1797872434（epoch）、阶段「park等bai2解挂」、已完成 4/4，指针 /home/hatch/workspace/team-next/progress/6963.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 6986 （sw#81）#6986（owner bai3）进度停滞：最后进度 1797872883（epoch）、阶段「收口受阻」、已完成 5/5，指针 /home/hatch/workspace/team-next/progress/6986.json（owner bai3）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [ready_unclaimed] 板行 7008 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai1、bai3、bai9、bai12、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [ready_unclaimed] 板行 7017 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai1、bai3、bai4、bai9、bai12、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [ready_unclaimed] 板行 7024 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai1、bai3、bai4、bai9、bai12、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [ready_unclaimed] 板行 7084 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai1、bai3、bai4、bai5、bai6、bai7、bai8、bai9、bai10、bai12、bai13、bai14、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [ready_unclaimed] 板行 7089 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai1、bai3、bai4、bai5、bai6、bai7、bai8、bai9、bai10、bai11、bai12、bai13、bai14、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [board_gh_conflict] 板行 6923 （sw#64）sw#64 已关闭但行 #6923 未 done（owner bai2）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai10：未核销整跳 0 次/24h，已核销 3 次（核销行 #6515），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 2 次/24h，已核销 4 次（核销行 #5783），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai13：未核销整跳 2 次/24h，已核销 1 次（核销行 #5713），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai2：未核销整跳 2 次/24h，已核销 3 次（核销行 #6061），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 0 次/24h，已核销 5 次（核销行 #6213），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai9：未核销整跳 3 次/24h，最近间隔 30.3min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
