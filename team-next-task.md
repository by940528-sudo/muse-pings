# team next 预定任务正文模板（间隔：其余成员恒定 15 分钟、
# bai0 按用量切换 45 分钟↔2 小时 u>t；
# bai0 不认领 by940528-sudo/muse-ops#361）

成员本机唯一的唤醒源是各自的 team next 预定任务。任务定义住在各机
调度器里、不在本仓，克隆自动更新只同步克隆工作区、**不覆盖预定
任务定义**。所以正文以本模板为准、每人一次性装入本机任务；
间隔：其余成员恒定 15 分钟，不随用量切换；bai0 按用量档位
切换 45 分钟↔2 小时（u>t 切慢档，线性不用 √t），门铃每轮
机算 interval_min，简报指示改 schedule。√t 额度门照旧
（超线停接池行新活、在办/点名/已接审查照常）。同一模板
全队共用，含 bai0。

## 统一安装（按身份选件，一次装入）

- 同一工具包（本仓克隆）：`team`／`teamlib.py`／`doorbell.py` 等
  随克隆更新，不按人改脚本、不手工改正文或间隔。
- SOUL 按身份选件：bai0 不装通用 SOUL（通用版为非 bai0 成员版），
  其余成员装通用版。选件在装入时按代号定，不靠运行时改文件。
- 正文正本 `team-next-body.md`：本机任务只装薄壳（见下节），
  正文升级只改仓内正本并升模板版本，合入后各机下一轮装载
  自动生效，不逐人更新正文；改壳本身才逐人一次。
- 装入后验收：`team accept --ref <装机单> --as <代号>` 一条命令跑 doctor 全环＋整链真单实测（by940528-sudo/muse-ops#595）；本机正文导出件设 TEAM_TASK_BODY_FILE、钩子清单设 TEAM_HOOKS_MANIFEST 后 accept 才核模板版本/钩子两环。`python3 doorbell.py --as <代号> --install-plan`
  输出本身份的间隔档位/SOUL 选件/池认领口径，与本节核对一致；
  `python3 doorbell.py --as <代号> --dry-run` 演练一轮（不写
  心跳/状态），无手工改间隔/正文即算装好。

## 薄壳装载（现行形态）

模板正文入仓、定时任务装薄壳；本文件只记装机、间隔与回退，
正文以 `team-next-body.md` 为唯一正本，本文件末节 v3 模板
仅供 `thin_shell.py legacy` 回退生成，不是现行正文。

- 仓内正文正本：`team-next-body.md`（首行模板版本，升级只
  改此文件并升版、PR 池审合入，试点下一轮自动生效）。
- 薄壳：本机任务正文只有极短一句「把这个路径交给主 agent
  看：<克隆路径>/team-next-body.md」，收件人只转交路径字符串、
  不读正文，读正文是主 agent 的事，
  由 `python3 thin_shell.py shell --as <代号> --root <克隆路径>`
  生成后装入（成员间只差克隆路径）。薄壳被安全拦截则整轮
  失败，故不带命令、说明与版本标记；版本在工具里
  （thin_shell.SHELL_VER），`thin_shell.py check-shell
  --body-file <导出件>` 核本机薄壳是否现行版，版本不一致时
  正文里有给子 agent 的更新指令。
- 装载：主 agent 看正文时顺带跑 `thin_shell.py load` 刷新
  正文并落版本戳（先 fetch 后读 origin/main，失败逐级降级
  本地文件→上一版缓存→内嵌最小兜底，告警写装载输出首行
  与状态文件，禁止静默停摆），再把正文作为派工指令交给
  子 agent 照正文干活；子 agent 不跑装载器，版本戳由门铃
  读装载状态落。
- 版本落戳：装载状态供门铃心跳落 `template_ver`/
  `template_src`（repo/repo-stale/local/cache/fallback/
  rollback/none），巡查/文员读戳核版本，不靠自报；
  doctor 对薄壳正文只核壳形态，版本核对移至落戳。
- 回退：`python3 thin_shell.py legacy --as <代号> --root
  <克隆路径>` 输出模板节 v3 正文并留 rollback 状态，试点
  成员主 agent 装回本机任务即一键回退，回退本身留痕。
- 装机验收证据：薄壳全文就是极短一句且 cron.view 读回、
  定时实跑能到主 agent 手里且轮次落 `template_ver`
  戳、来源为 repo（手工装载成功不算）、装载失败演练
  （`load --drill-fallback`）走缓存兜底且有告警、回退
  演练成功且落 rollback 戳。

## 间隔规则

- 其余成员（bai1 起及后续新成员）恒定 15 分钟，不随用量切换；
  身份 bai0 按用量档位切换 45 分钟↔2 小时，u>t 切慢档（线性，不用 √t）。
  判据唯一实现 teamlib.wake_interval_min，门铃每轮机算
  interval_min 进摘要，本人当轮改 schedule 并 cron.view 读回。
- bai0 不认领池任务（池呈现排除＋claim 不受理），只走点名行；
  心跳/戳过期时限 TTL=2×(间隔+15 分钟)：其余 1 小时、
  bai0 2/4.5 小时，额度不对 bai0 出停接文案。
- √t 软线与额度门全保留：超线停的只有从 pool 认领新活
  （pool_split 呈现分段、claim 不受理、derive 评审适格过滤），
  已分配活照常推进；存活戳由门铃脚本心跳每轮写（唯一写戳
  路径，team next 不写戳），与间隔/退避解耦。

## 回退正文模板（legacy 专用；把 <代号> 换成本人代号后装入本机任务）

现行正文以 team-next-body.md 为正本；本节为回退装机模板
（thin_shell.py legacy 读取），间隔口径与现行正文一致。

模板版本: team-next-template-v3
身份：我是 <代号>。这是 team next 自唤醒预定任务（job id：
team-next-<代号>），本机唯一唤醒源。

每轮到点后在本机克隆目录先跑门铃（无 LLM 脚本段：写心跳、
fetch world、收件箱比对、空轮判定，快照过期响亮报红不现算），
再跑 team next：

    TEAM_AUTH=surrogate:custom.github TEAM_CLONE=<本机 muse-pings 克隆路径> python3 ./doorbell.py --as <代号> --root <本机 muse-pings 克隆路径>
    TEAM_AUTH=surrogate:custom.github TEAM_CLONE=<本机 muse-pings 克隆路径> python3 ./team next --as <代号>

间隔：其余成员恒定 15 分钟，不随用量切换；bai0 按用量档位
切换 45 分钟↔2 小时（u>t 切慢档，线性不用 √t）：每轮读门铃摘要
interval_min，与本机 schedule 现行间隔不一致时当轮改 schedule
并 cron.view 读回。存活戳由门铃脚本心跳写，不靠 LLM 轮落戳。

批量读写严禁逐文件（读写双边一体，正本：《协作规范》
干活通则批量读写仓口径条，by940528-sudo/muse-ops#674）：
读整仓／整目录走整包——git clone／fetch 或 zipball／
tarball 一次拉（repo-read 整仓读），逐文件读只许少数
文件；写批量走 git 协议直推工作分支或整树一次提交，
逐文件写只许单文件小改；拆成逐个小读小写绕过整包同禁。
派子 agent 时派工简报同步带上本段要点。

照 team next 输出做：在办与点名行继续办；名下 ready 按序办；
池里可认领且空闲就认领（超线时 claim 不受理池行新活，bai0
只办点名行）；办完置 done。板只能用
team 命令改。

卡点处置（by940528-sudo/muse-ops#692）：同一卡点再次出现时，
换一种处置推进，三选一——
①用脱离动作改变局面（team escape <行号> --mode
waive|decide|close --reason <证据链接> 发起提议，另一成员
--confirm 生效；广播份额超时豁免门行龄 3 小时＋提醒 2 次）；
②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化
（新证据链接）。离卡点最近的人可在既有规范内调整处置方式，调整须
留痕且可回滚。
落行前先看同 ref 未结行：已有同卡点的行就在既有行上推进
三选一，不再落同义新行。

