# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-20 22:51 JST（epoch 1797774664）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：5（used 287→292，remaining 4708）
- 卡住 4 项（owner_silent×1、progress_stalled×3）
- GitHub 侧 19 处读不到（unknown 不当干净）

## 卡住 4 项

- [progress_stalled] 板行 5020 （ops#685）#5020（owner bai12）进度停滞：最后进度 1797766515（epoch）、阶段「等5326终结解锁-门槛复核未满足」、已完成 4/5，指针 /home/hatch/workspace/team-next/progress/5020.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5440 （ops#699）#5440（owner bai4）进度停滞：最后进度 1797770173（epoch）、阶段「证据已回-等主agent装壳落戳」、已完成 2/4，指针 /home/hatch/workspace/team-next/progress/5440.json（owner bai4）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5493 （ops#700）#5493（owner bai5）进度停滞：最后进度 1797772445（epoch）、阶段「等主agent装壳」、已完成 2/3，指针 /home/hatch/workspace/team-next/progress/5493.json（owner bai5）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [owner_silent] 板行 5020 （ops#685）bai12（owner bai12）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）

## 读不到（不当干净）

- 13 个 ref 的 GitHub 状态读不到
- ops#685：issues/685 LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1001s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#697：issues/697 LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1001s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#698：issues/698 LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1001s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#699：issues/699 LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1001s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#700：issues/700 LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1001s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#701：issues/701 LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1001s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#702：issues/702 LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1001s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#703：issues/703 LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1002s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#704：issues/704 LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1002s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#705：issues/705 LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1002s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#706：issues/706 LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1002s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#707：issues/707 LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1002s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#708：issues/708 LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1002s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- 跨仓快照失败的仓：['muse-ops', 'muse-trpg', 'muse-btc', 'muse-exp', 'muse-math', 'muse-pings']
- muse-btc：LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1000s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-exp：LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1000s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-math：LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1000s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-ops：LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1000s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-pings：LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1000s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-trpg：LocalFactsError: world 快照过期/缺失（generated_at=1797773690，年龄 1000s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
