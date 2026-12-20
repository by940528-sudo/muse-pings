# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-21 03:27 JST（epoch 1797791229）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：3（used 337→340，remaining 4660）
- GitHub 侧 55 处读不到（unknown 不当干净）

## 读不到（不当干净）

- 55 个 ref 的 GitHub 状态读不到
- ops#737：issues/737 HTTP 404: by940528-sudo/muse-ops#737 不在 world facts（generated_at=1797790542）
- ops#738：issues/738 HTTP 404: by940528-sudo/muse-ops#738 不在 world facts（generated_at=1797790542）
- ops#739：issues/739 HTTP 404: by940528-sudo/muse-ops#739 不在 world facts（generated_at=1797790542）
- ops#740：issues/740 HTTP 404: by940528-sudo/muse-ops#740 不在 world facts（generated_at=1797790542）
- ops#741：issues/741 HTTP 404: by940528-sudo/muse-ops#741 不在 world facts（generated_at=1797790542）
- ops#742：issues/742 HTTP 404: by940528-sudo/muse-ops#742 不在 world facts（generated_at=1797790542）
- ops#743：issues/743 HTTP 404: by940528-sudo/muse-ops#743 不在 world facts（generated_at=1797790542）
- ops#744：issues/744 HTTP 404: by940528-sudo/muse-ops#744 不在 world facts（generated_at=1797790542）
- ops#745：issues/745 HTTP 404: by940528-sudo/muse-ops#745 不在 world facts（generated_at=1797790542）
- ops#746：issues/746 HTTP 404: by940528-sudo/muse-ops#746 不在 world facts（generated_at=1797790542）
- ops#747：issues/747 HTTP 404: by940528-sudo/muse-ops#747 不在 world facts（generated_at=1797790542）
- ops#748：issues/748 HTTP 404: by940528-sudo/muse-ops#748 不在 world facts（generated_at=1797790542）
- ops#749：issues/749 HTTP 404: by940528-sudo/muse-ops#749 不在 world facts（generated_at=1797790542）
- ops#750：issues/750 HTTP 404: by940528-sudo/muse-ops#750 不在 world facts（generated_at=1797790542）
- ops#751：issues/751 HTTP 404: by940528-sudo/muse-ops#751 不在 world facts（generated_at=1797790542）
- ops#752：issues/752 HTTP 404: by940528-sudo/muse-ops#752 不在 world facts（generated_at=1797790542）
- ops#753：issues/753 HTTP 404: by940528-sudo/muse-ops#753 不在 world facts（generated_at=1797790542）
- ops#754：issues/754 HTTP 404: by940528-sudo/muse-ops#754 不在 world facts（generated_at=1797790542）
- ops#755：issues/755 HTTP 404: by940528-sudo/muse-ops#755 不在 world facts（generated_at=1797790542）
- ops#756：issues/756 HTTP 404: by940528-sudo/muse-ops#756 不在 world facts（generated_at=1797790542）
- ops#757：issues/757 HTTP 404: by940528-sudo/muse-ops#757 不在 world facts（generated_at=1797790542）
- ops#758：issues/758 HTTP 404: by940528-sudo/muse-ops#758 不在 world facts（generated_at=1797790542）
- ops#759：issues/759 HTTP 404: by940528-sudo/muse-ops#759 不在 world facts（generated_at=1797790542）
- ops#760：issues/760 HTTP 404: by940528-sudo/muse-ops#760 不在 world facts（generated_at=1797790542）
- ops#761：issues/761 HTTP 404: by940528-sudo/muse-ops#761 不在 world facts（generated_at=1797790542）
- ops#762：issues/762 HTTP 404: by940528-sudo/muse-ops#762 不在 world facts（generated_at=1797790542）
- ops#763：issues/763 HTTP 404: by940528-sudo/muse-ops#763 不在 world facts（generated_at=1797790542）
- ops#764：issues/764 HTTP 404: by940528-sudo/muse-ops#764 不在 world facts（generated_at=1797790542）
- ops#765：issues/765 HTTP 404: by940528-sudo/muse-ops#765 不在 world facts（generated_at=1797790542）
- ops#766：issues/766 HTTP 404: by940528-sudo/muse-ops#766 不在 world facts（generated_at=1797790542）
- ops#767：issues/767 HTTP 404: by940528-sudo/muse-ops#767 不在 world facts（generated_at=1797790542）
- ops#768：issues/768 HTTP 404: by940528-sudo/muse-ops#768 不在 world facts（generated_at=1797790542）
- ops#769：issues/769 HTTP 404: by940528-sudo/muse-ops#769 不在 world facts（generated_at=1797790542）
- ops#770：issues/770 HTTP 404: by940528-sudo/muse-ops#770 不在 world facts（generated_at=1797790542）
- ops#771：issues/771 HTTP 404: by940528-sudo/muse-ops#771 不在 world facts（generated_at=1797790542）
- ops#772：issues/772 HTTP 404: by940528-sudo/muse-ops#772 不在 world facts（generated_at=1797790542）
- ops#773：issues/773 HTTP 404: by940528-sudo/muse-ops#773 不在 world facts（generated_at=1797790542）
- ops#774：issues/774 HTTP 404: by940528-sudo/muse-ops#774 不在 world facts（generated_at=1797790542）
- ops#775：issues/775 HTTP 404: by940528-sudo/muse-ops#775 不在 world facts（generated_at=1797790542）
- ops#776：issues/776 HTTP 404: by940528-sudo/muse-ops#776 不在 world facts（generated_at=1797790542）
- ops#777：issues/777 HTTP 404: by940528-sudo/muse-ops#777 不在 world facts（generated_at=1797790542）
- ops#778：issues/778 HTTP 404: by940528-sudo/muse-ops#778 不在 world facts（generated_at=1797790542）
- ops#779：issues/779 HTTP 404: by940528-sudo/muse-ops#779 不在 world facts（generated_at=1797790542）
- ops#780：issues/780 HTTP 404: by940528-sudo/muse-ops#780 不在 world facts（generated_at=1797790542）
- ops#781：issues/781 HTTP 404: by940528-sudo/muse-ops#781 不在 world facts（generated_at=1797790542）
- ops#782：issues/782 HTTP 404: by940528-sudo/muse-ops#782 不在 world facts（generated_at=1797790542）
- ops#783：issues/783 HTTP 404: by940528-sudo/muse-ops#783 不在 world facts（generated_at=1797790542）
- ops#784：issues/784 HTTP 404: by940528-sudo/muse-ops#784 不在 world facts（generated_at=1797790542）
- ops#785：issues/785 HTTP 404: by940528-sudo/muse-ops#785 不在 world facts（generated_at=1797790542）
- ops#786：issues/786 HTTP 404: by940528-sudo/muse-ops#786 不在 world facts（generated_at=1797790542）
- ops#787：issues/787 HTTP 404: by940528-sudo/muse-ops#787 不在 world facts（generated_at=1797790542）
- ops#788：issues/788 HTTP 404: by940528-sudo/muse-ops#788 不在 world facts（generated_at=1797790542）
- ops#789：issues/789 HTTP 404: by940528-sudo/muse-ops#789 不在 world facts（generated_at=1797790542）
- ops#790：issues/790 HTTP 404: by940528-sudo/muse-ops#790 不在 world facts（generated_at=1797790542）
- ops#791：issues/791 HTTP 404: by940528-sudo/muse-ops#791 不在 world facts（generated_at=1797790542）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 3 次/24h，最近间隔 30.3min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
