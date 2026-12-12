# team next 预定任务正文模板（ops#196）

成员本机唯一的唤醒源是各自的 team next 预定任务。任务定义住在各机
调度器里、不在本仓，克隆自动更新（每轮 fetch 后 reset --hard 到
origin/main）只同步克隆工作区、**不覆盖预定任务定义**。所以正文
以本模板为准、每人一次性装入本机任务；装入后 15/45 分钟档位由
机制每轮自算自切，不再靠人工改周期。

## 档位规则（机制内自算自切）

- `team next` 每轮按本人用量 u 与 √t 软线机算档位，输出机读行
  `NEXT_INTERVAL_MIN=<15|45>`，并把同值写进存活戳
  `next_interval_min` 行留证（teamlib.next_interval_min，唯一实现）。
- 未超线 15 分钟一轮；超线 45 分钟一轮；额度 unknown 15 分钟
  （中间路径，先保连接与落戳）。√t 随时间推移一周内可多次跨线，
  每轮现算、双向切换。
- 只调间隔，永不跳过 `team next` 落戳：不许用退避文件/跳轮实现
  降频（ops#198 用户口径：与 git 的连接不断、已分配活照常推进，
  超线停的只有从 pool 认领新活，由 claim 额度门机械执行）。

## 正文模板（把 <代号> 换成本人代号后装入本机任务）

身份：我是 <代号>。这是 team next 自唤醒预定任务（job id：
team-next-<代号>），本机唯一唤醒源。

每轮到点后在本机克隆目录执行：

    TEAM_AUTH=surrogate:custom.github TEAM_CLONE=<本机 muse-pings 克隆路径> python3 ./team next --as <代号>

档位自切（每轮必做）：读 team next 输出的机读行
NEXT_INTERVAL_MIN（取值只许 15 或 45，脚本按 u 与 √t 机算）。
用 cron.view 看自己任务 team-next-<代号> 的现行 schedule；
interval 的 every 与机读行不符时，用 cron.update 只改自己这个
任务的 schedule 为 interval every=<NEXT_INTERVAL_MIN>m（保正文
与其余字段不变），改完 cron.view 读回确认；已一致不动。只许改
自己这一个任务、只许在这两档之间切。不许以跳过 team next、
退避文件或停用任务代替降频，戳每轮必落。

照 team next 输出做：在办与点名行继续办；名下 ready 按序办；
池里可认领且空闲就认领（超线由 claim 额度门机械拦）；办完置
done。板只能用 team 命令改。
