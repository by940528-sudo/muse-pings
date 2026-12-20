# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-21 06:25 JST（epoch 1797801910）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：13（used 302→315，remaining 4685）
- 卡住 1 项（progress_stalled×1）
- GitHub 侧 33 处读不到（unknown 不当干净）

## 卡住 1 项

- [progress_stalled] 板行 5020 （ops#685）#5020（owner bai12）进度停滞：最后进度 1797797028（epoch）、阶段「第二步2b PR328池审-批评已处置」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/5020.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）

## 读不到（不当干净）

- 26 个 ref 的 GitHub 状态读不到
- ops#685：issues/685 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1104s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#723：issues/723 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1105s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#737：issues/737 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1105s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#741：issues/741 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1105s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#742：issues/742 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1105s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#743：issues/743 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1106s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#744：issues/744 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1106s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#745：issues/745 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1106s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#750：issues/750 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1107s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#755：issues/755 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1107s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#757：issues/757 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1107s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#758：issues/758 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1107s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#759：issues/759 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1108s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#770：issues/770 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1108s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#771：issues/771 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1108s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#777：issues/777 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1108s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#779：issues/779 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1109s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#782：issues/782 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1109s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#783：issues/783 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1109s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#784：issues/784 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1109s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#786：issues/786 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1109s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#787：issues/787 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1110s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#788：issues/788 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1110s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#789：issues/789 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1110s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#791：issues/791 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1110s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- pings#329：issues/329 LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1111s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- 跨仓快照失败的仓：['muse-ops', 'muse-trpg', 'muse-btc', 'muse-exp', 'muse-math', 'muse-pings', 'sw-2.5.1']
- muse-btc：LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1103s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-exp：LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1104s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-math：LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1104s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-ops：LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1103s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-pings：LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1104s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-trpg：LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1103s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- sw-2.5.1：LocalFactsError: world 快照过期/缺失（generated_at=1797800835，年龄 1104s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 1 次/24h，已核销 6 次（核销行 #5783），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai13：未核销整跳 2 次/24h，已核销 3 次（核销行 #5713），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 2 次/24h，已核销 3 次（核销行 #5722），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
