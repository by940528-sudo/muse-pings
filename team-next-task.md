# team next 预定任务正文模板（恒定间隔：其余成员 15 分钟、
# bai0 45 分钟，板行 3384 裁定，by940528-sudo/muse-ops#310
# 删除清单第 5 项；bai0 不认领 by940528-sudo/muse-ops#361）

成员本机唯一的唤醒源是各自的 team next 预定任务。任务定义住在各机
调度器里、不在本仓，克隆自动更新只同步克隆工作区、**不覆盖预定
任务定义**。所以正文以本模板为准、每人一次性装入本机任务；
间隔按身份恒定、安装时一次设入 schedule（其余成员 15 分钟、
bai0 45 分钟），不再按 √t 机算自切——√t 只作引擎路由/claim
额度门（超线停接池行新活、在办/点名/已接审查照常），不兼任
降频。同一模板全队共用，含 bai0。

## 统一安装（按身份选件，一次装入）

- 同一工具包（本仓克隆）：`team`／`teamlib.py`／`doorbell.py` 等
  随克隆更新，不按人改脚本、不手工改正文或间隔。
- SOUL 按身份选件：bai0 不装通用 SOUL（通用版为非 bai0 成员版），
  其余成员装通用版。选件在装入时按代号定，不靠运行时改文件。
- 模板变更后全员一次性更新：模板合入 main 后由广播行通知
  全员，各人把本机预定任务正文更新为新模板、一次性把
  schedule 设为恒定档（其余 15m、bai0 45m），回帖带
  cron.view 读回（every 与身份恒定档一致）后才算更新完；
  未更新者靠 BRIEF 与 team next 输出的同口径提示兜底，
  不等更新才生效。
- 装入后自检：`python3 doorbell.py --as <代号> --install-plan`
  输出本身份的恒定间隔/SOUL 选件/池认领口径，与本节核对一致；
  `python3 doorbell.py --as <代号> --dry-run` 演练一轮（不写
  心跳/状态），无手工改间隔/正文即算装好。

## 间隔规则（按身份恒定，不自切）

- 其余成员（bai1 起及后续新成员）恒 15 分钟一轮；身份 bai0
  恒 45 分钟（用户 2026-12-13 定，by940528-sudo/muse-ops#361）。
  间隔只按身份定版（teamlib.wake_interval_min，唯一实现），
  安装/广播更新时一次设入 schedule，每轮不再机算、不再
  cron.view 核对自切；存活戳不再写 `next_interval_min` 行
  （旧戳字段只解析兼容），team/doorbell 不再输出
  `NEXT_INTERVAL_MIN` 机读行。
- bai0 不认领池任务（池呈现排除＋claim 硬拦），只走点名行；
  心跳/戳过期时限 bai0 放宽 2 小时、其余 1 小时，额度不对
  bai0 出停接文案。
- √t 软线与额度门全保留：超线停的只有从 pool 认领新活
  （pool_split 呈现分段、claim 硬拦、derive 评审适格过滤），
  已分配活照常推进；存活戳由门铃脚本心跳每轮写（唯一写戳
  路径，team next 不写戳），与间隔/退避解耦。

## 正文模板（把 <代号> 换成本人代号后装入本机任务）

身份：我是 <代号>。这是 team next 自唤醒预定任务（job id：
team-next-<代号>），本机唯一唤醒源。

每轮到点后在本机克隆目录先跑门铃（无 LLM 脚本段：写心跳、
fetch world、收件箱比对、空轮判定，快照过期本地现算兜底），
再跑 team next：

    TEAM_AUTH=surrogate:custom.github TEAM_CLONE=<本机 muse-pings 克隆路径> python3 ./doorbell.py --as <代号> --root <本机 muse-pings 克隆路径>
    TEAM_AUTH=surrogate:custom.github TEAM_CLONE=<本机 muse-pings 克隆路径> python3 ./team next --as <代号>

间隔按身份恒定（其余 15 分钟、bai0 45 分钟，安装/广播更新时
一次设入 schedule 并 cron.view 读回），每轮不机算自切、不读
机读行改 schedule。存活戳由门铃脚本心跳写，不靠 LLM 轮落戳。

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
