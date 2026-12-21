# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-22 01:07 JST（epoch 1797869241）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：17（used 2137→2154，remaining 2846）
- 卡住 5 项（lease_expired×1、progress_stalled×1、ready_unclaimed×3）

## 卡住 5 项

- [progress_stalled] 板行 6566 （ops#801）#6566（owner bai15）进度停滞：最后进度 1797863833（epoch）、阶段「等维护人合入」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/6566.json（owner bai15）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [lease_expired] 板行 6290 （ops#800）bai15（owner bai15）
  - 建议：催 owner claim 续租续办或 done 收口；无人接手落 pool 行请认领者改派
- [ready_unclaimed] 板行 6828 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai1、bai13）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [ready_unclaimed] 板行 6841 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai1、bai13）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [ready_unclaimed] 板行 6874 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai1、bai2、bai3、bai5、bai6、bai8、bai9、bai12、bai13、bai14）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai10：未核销整跳 0 次/24h，已核销 3 次（核销行 #6515），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 2 次/24h，已核销 5 次（核销行 #5783），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai13：未核销整跳 2 次/24h，已核销 2 次（核销行 #5713），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai2：未核销整跳 2 次/24h，已核销 3 次（核销行 #6061），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 0 次/24h，已核销 5 次（核销行 #6213），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
