# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-25 15:23 JST（epoch 1798179827）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：6（used 842→848，remaining 4152）
- 卡住 5 项（board_gh_conflict×2、progress_stalled×3）
- GitHub 侧 1 处读不到（unknown 不当干净）

## 卡住 5 项

- [progress_stalled] 板行 9768 （ops#1038）#9768（owner bai14）进度停滞：最后进度 1798177614（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/9768.json（owner bai14）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 9769 （ops#1039）#9769（owner bai4）进度停滞：最后进度 1798177587（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/9769.json（owner bai4）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 9770 （ops#1037）#9770（owner bai17）进度停滞：最后进度 1798177702（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/9770.json（owner bai17）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [board_gh_conflict] 板行 9739 （tssl#181）tssl#181 已合入但行 #9739 未 done（owner bai17）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 9833 （tssl#189）tssl#189 已合入但行 #9833 未 done（owner bai0）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示

## 读不到（不当干净）

- 1 个 ref 的 GitHub 状态读不到
- tssl#191：issues/191 HTTP 404: TSSL-ISI/sword-world-2-5-1#191 不在组织仓状态发布面（generated_at=1798179556）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 1 次/24h，已核销 4 次（核销行 #9757），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai3：未核销整跳 1 次/24h，已核销 9 次（核销行 #9734），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai4：未核销整跳 1 次/24h，已核销 3 次（核销行 #9387），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
