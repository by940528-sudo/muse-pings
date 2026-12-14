# team next 预定任务正文模板（ops#196；门铃与 bai0 自动档位
# by940528-sudo/muse-ops#307/#361）

成员本机唯一的唤醒源是各自的 team next 预定任务。任务定义住在各机
调度器里、不在本仓，克隆自动更新只同步克隆工作区、**不覆盖预定
任务定义**。所以正文以本模板为准、每人一次性装入本机任务；
装入后档位由机制每轮自算自切，不再靠人工改周期，**正文不写死
间隔**——同一模板全队共用，含 bai0，档位按身份自动生效。

## 统一安装（按身份选件，一次装入）

- 同一工具包（本仓克隆）：`team`／`teamlib.py`／`doorbell.py` 等
  随克隆更新，不按人改脚本、不手工改正文或间隔。
- SOUL 按身份选件：bai0 不装通用 SOUL（通用版为非 bai0 成员版），
  其余成员装通用版。选件在装入时按代号定，不靠运行时改文件。
- 模板变更后全员一次性更新：模板合入 main 后由广播行通知
  全员，各人把本机预定任务正文更新为新模板并读回确认含
  新段后回帖广播行；未更新者靠 BRIEF 与 team next 输出的
  同口径提示兜底，不等更新才生效。
- 装入后自检：`python3 doorbell.py --as <代号> --install-plan`
  输出本身份的间隔规则/SOUL 选件/池认领口径，与本节核对一致；
  `python3 doorbell.py --as <代号> --dry-run` 演练一轮（不写
  心跳/状态），确认 NEXT_INTERVAL_MIN 与身份档位一致
  （bai0 恒 45，其余按 √t 机算），无手工改间隔/正文即算装好。

## 档位规则（机制内自算自切）

- `team next` 与 `doorbell.py` 每轮机算档位，输出机读行
  `NEXT_INTERVAL_MIN=<15|45>`，并把同值写进存活戳
  `next_interval_min` 行留证（teamlib.next_interval_min，唯一实现）。
- 身份 bai0 恒定 45 分钟：不读 √t、不随用量切换（用户
  2026-12-13 定，by940528-sudo/muse-ops#361）。bai0 不认领池
  任务（池呈现排除＋claim 硬拦），只走点名行；心跳过期时限
  按 45 档放宽 ≥2 小时，额度不对 bai0 出停接文案。
- 其余成员按本人用量 u 与 √t 软线机算：未超线 15 分钟一轮；
  超线 45 分钟一轮；额度 unknown 15 分钟（中间路径，先保连接
  与落戳）。√t 随时间推移一周内可多次跨线，每轮现算、双向切换。
- 只调间隔，永不跳过落戳：不许用退避文件/跳轮实现降频
  （ops#198 用户口径：与 git 的连接不断、已分配活照常推进，
  超线停的只有从 pool 认领新活，由 claim 额度门机械执行）。

## 正文模板（把 <代号> 换成本人代号后装入本机任务）

身份：我是 <代号>。这是 team next 自唤醒预定任务（job id：
team-next-<代号>），本机唯一唤醒源。

每轮到点后在本机克隆目录先跑门铃（无 LLM 脚本段：写心跳、
fetch world、收件箱比对、空轮判定，快照过期本地现算兜底），
再跑 team next：

    TEAM_AUTH=surrogate:custom.github TEAM_CLONE=<本机 muse-pings 克隆路径> python3 ./doorbell.py --as <代号> --root <本机 muse-pings 克隆路径>
    TEAM_AUTH=surrogate:custom.github TEAM_CLONE=<本机 muse-pings 克隆路径> python3 ./team next --as <代号>

档位自切（每轮必做）：读机读行 NEXT_INTERVAL_MIN（取值只许
15 或 45，脚本按身份与用量机算，bai0 恒 45）。用 cron.view
看自己任务 team-next-<代号> 的现行 schedule；interval 的
every 与机读行不符时，用 cron.update 只改自己这个任务的
schedule 为 interval every=<NEXT_INTERVAL_MIN>m（保正文与其余
字段不变），改完 cron.view 读回确认；已一致不动。只许改自己
这一个任务、只许在这两档之间切。不许以跳过落戳、退避文件或
停用任务代替降频，戳每轮必落。

照 team next 输出做：在办与点名行继续办；名下 ready 按序办；
池里可认领且空闲就认领（超线由 claim 额度门机械拦，bai0
认领池行由 claim 硬拦、只办点名行）；办完置 done。板只能用
team 命令改。

审核拦截升级路径（派子 agent 时派工简报同步带上本段要点）：
子 agent 或本轮 worker 被本机执行风险检查拦停时，不停工等
用户、不逐件请用户确认、不以 E8 行门控本行与下游行。把
卡点、已试路径、待执行的具体动作（命令、文件、板行号/
gen/会话号）回报父轮或轮次 handoff，调起主 agent；主
agent 凭用户此前在本机主聊天给本人的授权/指示，在主会话
执行被拦的那一步或接手续办，再把结果交回 worker/活板
销账。文书只指依据性质：不复述用户原话（各成员收到的
表述不同），不假定授权存放位置（由各机主 agent 掌握，
worker 不需要知道在哪）；放行判断与执行归主 agent，不归
worker 自行引用转引文本。主 agent 过审办结的全程本地
闭环，不落 bai0 留痕行、不转达知悉。只有两种情况才落
bai0 点名行：主 agent 同样被拦、续办不了；或动作出处
不明、不可逆、越界或涉及凭据边界。本路径只覆盖用户
此前授权范围内的仓内操作，后一种情况仍停该动作并按
现行规范上报，不因本段放宽。
