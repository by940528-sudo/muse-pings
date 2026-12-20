# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-21 03:32 JST（epoch 1797791558）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：3（used 398→401，remaining 4599）
- GitHub 侧 81 处读不到（unknown 不当干净）

## 读不到（不当干净）

- 74 个 ref 的 GitHub 状态读不到
- ops#685：issues/685 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1046s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#717：issues/717 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1046s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#720：issues/720 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1047s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#721：issues/721 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1047s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#722：issues/722 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1047s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#723：issues/723 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1047s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#724：issues/724 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1047s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#725：issues/725 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1048s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#726：issues/726 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1048s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#727：issues/727 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1048s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#728：issues/728 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1048s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#729：issues/729 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1049s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#730：issues/730 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1049s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#731：issues/731 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1049s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#732：issues/732 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1049s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#733：issues/733 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1049s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#734：issues/734 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1050s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#735：issues/735 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1050s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#736：issues/736 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1050s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#737：issues/737 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1050s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#738：issues/738 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1051s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#739：issues/739 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1051s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#740：issues/740 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1051s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#741：issues/741 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1051s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#742：issues/742 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1051s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#743：issues/743 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1052s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#744：issues/744 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1052s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#745：issues/745 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1052s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#746：issues/746 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1052s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#747：issues/747 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1053s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#748：issues/748 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1053s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#749：issues/749 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1053s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#750：issues/750 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1053s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#751：issues/751 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1053s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#752：issues/752 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1054s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#753：issues/753 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1054s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#754：issues/754 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1054s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#755：issues/755 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1054s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#756：issues/756 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1055s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#757：issues/757 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1055s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#758：issues/758 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1055s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#759：issues/759 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1055s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#760：issues/760 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1055s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#761：issues/761 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1056s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#762：issues/762 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1056s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#763：issues/763 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1056s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#764：issues/764 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1056s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#765：issues/765 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1057s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#766：issues/766 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1057s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#767：issues/767 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1057s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#768：issues/768 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1057s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#769：issues/769 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1057s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#770：issues/770 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1058s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#771：issues/771 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1058s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#772：issues/772 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1058s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#773：issues/773 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1058s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#774：issues/774 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1058s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#775：issues/775 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1059s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#776：issues/776 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1059s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#777：issues/777 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1059s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#778：issues/778 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1059s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#779：issues/779 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1060s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#780：issues/780 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1060s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#781：issues/781 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1060s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#782：issues/782 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1060s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#783：issues/783 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1060s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#784：issues/784 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1061s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#785：issues/785 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1061s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#786：issues/786 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1061s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#787：issues/787 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1061s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#788：issues/788 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1062s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#789：issues/789 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1062s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#790：issues/790 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1062s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- ops#791：issues/791 LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1062s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- 跨仓快照失败的仓：['muse-ops', 'muse-trpg', 'muse-btc', 'muse-exp', 'muse-math', 'muse-pings', 'sw-2.5.1']
- muse-btc：LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1045s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-exp：LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1045s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-math：LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1045s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-ops：LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1045s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-pings：LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1046s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- muse-trpg：LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1045s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试
- sw-2.5.1：LocalFactsError: world 快照过期/缺失（generated_at=1797790542，年龄 1046s，新鲜线 900s），成员侧零 REST 读不回退，稍后重试

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 3 次/24h，最近间隔 30.3min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
