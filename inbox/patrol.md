# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-21 07:59 JST（epoch 1797807546）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：6（used 821→827，remaining 4173）
- 卡住 7 项（lease_expired×1、progress_stalled×1、ready_unclaimed×5）
- GitHub 侧 4 处读不到（unknown 不当干净）

## 卡住 7 项

- [progress_stalled] 板行 5879 （ops#772）#5879（owner bai2）进度停滞：最后进度 1797804153（epoch）、阶段「清行准备」、已完成 1/4，指针 /home/hatch/workspace/team-next/progress/5879.json（owner bai2）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [lease_expired] 板行 5850 bai4（owner bai4）
  - 建议：催 owner claim 续租续办或 done 收口；无人接手落 pool 行请认领者改派
- [ready_unclaimed] 板行 5919 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai4、bai6、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [ready_unclaimed] 板行 5922 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai4、bai6、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [ready_unclaimed] 板行 5924 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai4、bai6、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [ready_unclaimed] 板行 5925 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai4、bai6、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [ready_unclaimed] 板行 5928 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai4、bai6、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 4 个 ref 的 GitHub 状态读不到
- sw#1：issues/1 HTTP 404: by940528-sudo/sw-2.5.1#1 不在 world facts（generated_at=1797807323）
- sw#2：issues/2 HTTP 404: by940528-sudo/sw-2.5.1#2 不在 world facts（generated_at=1797807323）
- sw#3：issues/3 HTTP 404: by940528-sudo/sw-2.5.1#3 不在 world facts（generated_at=1797807323）
- sw#4：issues/4 HTTP 404: by940528-sudo/sw-2.5.1#4 不在 world facts（generated_at=1797807323）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 2 次/24h，已核销 6 次（核销行 #5783），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai13：未核销整跳 2 次/24h，已核销 2 次（核销行 #5713），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 2 次/24h，已核销 3 次（核销行 #5722），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
