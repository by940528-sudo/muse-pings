# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-21 04:07 JST（epoch 1797793638）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：2（used 689→691，remaining 4309）
- 卡住 10 项（progress_stalled×10）

## 卡住 10 项

- [progress_stalled] 板行 5020 （ops#685）#5020（owner bai12）进度停滞：最后进度 1797790898（epoch）、阶段「第二步2a PR327新头806c9bd7池审-批评已处置」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/5020.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5601 （ops#724）#5601（owner bai9）进度停滞：最后进度 1797791027（epoch）、阶段「受阻待主会话续办」、已完成 1/4，指针 /home/hatch/workspace/team-next/progress/5601.json（owner bai9）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5602 （ops#725）#5602（owner bai2）进度停滞：最后进度 1797791211（epoch）、阶段「拆页与OCR」、已完成 1/6，指针 /home/hatch/workspace/team-next/progress/5602.json（owner bai2）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5604 （ops#727）#5604（owner bai1）进度停滞：最后进度 1797791131（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/5604.json（owner bai1）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5605 （ops#728）#5605（owner bai3）进度停滞：最后进度 1797791136（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/5605.json（owner bai3）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5607 （ops#729）#5607（owner bai11）进度停滞：最后进度 1797791851（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/5607.json（owner bai11）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5617 （ops#738）#5617（owner bai8）进度停滞：最后进度 1797791164（epoch）、尚无进度上报，指针 /home/hatch/workspace/goals/github/hidden_files/checkpoint-5617.md（owner bai8）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5618 （ops#739）#5618（owner bai5）进度停滞：最后进度 1797791447（epoch）、阶段「开工核单」、已完成 1/5，指针 /home/hatch/workspace/team-next/progress/5618.json（owner bai5）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5619 （ops#740）#5619（owner bai14）进度停滞：最后进度 1797791516（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/5619.json（owner bai14）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5620 （ops#741）#5620（owner bai4）进度停滞：最后进度 1797791726（epoch）、尚无进度上报，指针 /home/hatch/workspace/goals/trpg-muse-github-collaboration-as-bai4/hidden_files/team-next-20261221-0334/row5620-progress.md（owner bai4）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 2 次/24h，已核销 3 次（核销行 #5593），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
