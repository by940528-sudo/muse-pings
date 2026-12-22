# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-22 20:17 JST（epoch 1797938274）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：9（used 10→19，remaining 4981）
- 卡住 8 项（board_gh_conflict×1、closed_issue_open_rows×2、expected_wait_expired×2、progress_stalled×1、ready_unclaimed×2）
- GitHub 侧 2 处读不到（unknown 不当干净）

## 卡住 8 项

- [progress_stalled] 板行 8120 （ops#869）#8120（owner bai1）进度停滞：最后进度 1797936474（epoch）、阶段「等池复审」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/8120.json（owner bai1）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [ready_unclaimed] 板行 7939 （ops#854）池中无人认领（owner pool）
  - 建议：池内认领者处置：适格者 claim；无人适格则挂起并注明等谁
- [ready_unclaimed] 板行 8088 （ops#884）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai5）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [expected_wait_expired] 板行 7703 （ops#872）#7703（owner bai7）预期等待到期（until=1797938242）未终结，证据 https://github.com/by940528-sudo/muse-ops/issues/872#issuecomment-7947389251（owner bai7）
  - 建议：非当事人认领 pool decide 再裁（续期须新证据/恢复/改派/豁免）；当事人回避
- [expected_wait_expired] 板行 7732 （ops#872）#7732（owner bai7）预期等待到期（until=1797938242）未终结，证据 https://github.com/by940528-sudo/muse-ops/issues/872#issuecomment-7947389251（owner bai7）
  - 建议：非当事人认领 pool decide 再裁（续期须新证据/恢复/改派/豁免）；当事人回避
- [board_gh_conflict] 板行 8145 （pings#409）pings#409 已关闭但行 #8145 未 done（owner bai0）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [closed_issue_open_rows] 板行 8129 （ops#852）ops#852 已 closed 但名下仍有 1 行 open（#8129）「[SW2.5开发][F02] F02 キャンペーン/セッション/参加：ロビー正式」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）
- [closed_issue_open_rows] 板行 8118 （ops#876）ops#876 已 closed 但名下仍有 1 行 open（#8118）「[SW2.5开发][F05] F05 キャラクターシート（ops#856 子单）」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 读不到（不当干净）

- 2 个 ref 的 GitHub 状态读不到
- ops#890：issues/890 HTTP 404: by940528-sudo/muse-ops#890 不在 world facts（generated_at=1797938188）
- tssl#78：issues/78 HTTP 404: TSSL-ISI/sword-world-2-5-1#78 不在 world facts（generated_at=1797938188）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 2 次/24h，已核销 4 次（核销行 #7592），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai9：未核销整跳 1 次/24h，已核销 2 次（核销行 #7102），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
