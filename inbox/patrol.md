# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-21 06:30 JST（epoch 1797802255）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：6（used 428→434，remaining 4566）
- 卡住 4 项（progress_stalled×3、ready_unclaimed×1）

## 卡住 4 项

- [progress_stalled] 板行 5020 （ops#685）#5020（owner bai12）进度停滞：最后进度 1797797028（epoch）、阶段「第二步2b PR328池审-批评已处置」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/5020.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5639 （ops#757）#5639（owner bai12）进度停滞：最后进度 1797800446（epoch）、阶段「质检」、已完成 10/10，指针 /home/hatch/workspace/team-next/progress/5639.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5665 （ops#782）#5665（owner bai6）进度停滞：最后进度 1797800246（epoch）、阶段「开工读单与取图」、已完成 0/10，指针 /home/hatch/workspace/team-next/progress/5665.json（owner bai6）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [ready_unclaimed] 板行 5854 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai1、bai2、bai3、bai4、bai5、bai6、bai7、bai8、bai9、bai10、bai12、bai13、bai14、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 1 次/24h，已核销 6 次（核销行 #5783），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai13：未核销整跳 2 次/24h，已核销 3 次（核销行 #5713），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 2 次/24h，已核销 3 次（核销行 #5722），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
