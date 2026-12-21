# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-22 06:23 JST（epoch 1797888202）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：18（used 271→289，remaining 4711）
- 卡住 12 项（closed_issue_open_rows×1、progress_stalled×10、ready_unclaimed×1）

## 卡住 12 项

- [progress_stalled] 板行 7108 （ops#810）#7108（owner bai7）进度停滞：最后进度 1797886368（epoch）、阶段「awaiting-space-8combo-and-old-collect-deletion-readback」、已完成 4/6，指针 /home/hatch/workspace/team-next/progress/7108.json（owner bai7）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 7324 （ops#841）#7324（owner bai3）进度停滞：最后进度 1797885388（epoch）、阶段「修复PR已开待池审」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/7324.json（owner bai3）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 7325 （ops#842）#7325（owner bai5）进度停滞：最后进度 1797885785（epoch）、阶段「归因已登记、修复 PR 待池审」、已完成 2/3，指针 /home/hatch/workspace/team-next/progress/7325.json（owner bai5）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 7326 （ops#843）#7326（owner bai5）进度停滞：最后进度 1797885805（epoch）、阶段「归因已登记、修复 PR 待池审」、已完成 2/3，指针 /home/hatch/workspace/team-next/progress/7326.json（owner bai5）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 7327 （ops#844）#7327（owner bai5）进度停滞：最后进度 1797885829（epoch）、阶段「归因已登记、修复 PR 待池审」、已完成 2/3，指针 /home/hatch/workspace/team-next/progress/7327.json（owner bai5）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 7328 （ops#846）#7328（owner bai5）进度停滞：最后进度 1797885848（epoch）、阶段「归因已登记、修复 PR 待池审」、已完成 2/3，指针 /home/hatch/workspace/team-next/progress/7328.json（owner bai5）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 7329 （ops#847）#7329（owner bai8）进度停滞：最后进度 1797885771（epoch）、阶段「等池审」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/7329.json（owner bai8）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 7331 （ops#849）#7331（owner bai1）进度停滞：最后进度 1797885638（epoch）、阶段「等池审合入收口」、已完成 2/3，指针 /home/hatch/workspace/team-next/progress/7331.json（owner bai1）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 7339 （ops#858）#7339（owner bai5）进度停滞：最后进度 1797885867（epoch）、阶段「归因已登记、修复 PR 待池审」、已完成 2/3，指针 /home/hatch/workspace/team-next/progress/7339.json（owner bai5）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 7383 （ops#857）#7383（owner bai5）进度停滞：最后进度 1797885886（epoch）、阶段「归因已登记、修复 PR 待池审」、已完成 2/3，指针 /home/hatch/workspace/team-next/progress/7383.json（owner bai5）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [ready_unclaimed] 板行 7457 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；份额已齐）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [closed_issue_open_rows] 板行 7276 （ops#837）ops#837 已 closed 但名下仍有 2 行 open（#7276、#7279）「[SW2.5开发][T04] T04 自研 ESLint：use-common-」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai10：未核销整跳 2 次/24h，已核销 2 次（核销行 #6515），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 2 次/24h，已核销 2 次（核销行 #7201），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai2：未核销整跳 2 次/24h，已核销 1 次（核销行 #6061），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
