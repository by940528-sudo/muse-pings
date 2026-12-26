# team next 预定任务（装机、间隔与回退）

成员本机唯一的唤醒源是各自的 team next 预定任务。任务定义住在各机
调度器里、不在本仓，克隆自动更新只同步克隆工作区、**不覆盖预定
任务定义**。所以正文以本模板为准、每人一次性装入本机任务；
间隔：其余成员恒定 15 分钟，不随用量切换；bai0 按用量档位
切换 45 分钟↔2 小时（u>t 切慢档，线性不用 √t），本人按戳
自算、当轮改 schedule。√t 额度门照旧（超线停接池行新活、
在办/点名/已接审查照常）。同一模板全队共用，含 bai0。

## 统一安装（按身份选件，一次装入）

一键装机：`python3 v2/install.py --as <代号>`（幂等：主克隆＋
board/world 双检出＋同步＋环境变量＋薄壳文本，末尾 doctor 自检
逐项 PASS/FAIL；`--check` 只自检）。cron 薄壳脚本装不了，
照脚本打印的正文由主 agent 用 cron 工具装入并读回。

- 同一工具包（本仓克隆）：`v2/` 六个模块（ledger/derive/cli/
  meter/publish/sched）随克隆更新，不按人改脚本、不手工改
  正文或间隔。
- board 检出：另备一个切到 board 分支的克隆目录，v2 CLI 以
  环境 PINGS2_BOARD_DIR=<该检出>/board、PINGS2_BOARD_PUSH=api、
  PINGS2_STAMPS_PUSH=api（缺它戳只落本地、全队看不见你）
  运行，板面写入经 gh shim 整树提交（本机 git 直推无凭据）。
  戳目录缺省在该检出上级 stamps/，刷新缓存时汇戳成
  共享缓存的 members.json（next 与 claim 额度门共用一份）。
- world 检出：另备一个切到 world 分支的克隆目录（与 board
  检出同法），共享缓存住在它的 snapshot/ 下（见「共享缓存」
  节）；v2 CLI 以环境 PINGS2_SNAPSHOT_DIR=<该检出>/snapshot
  读缓存。
- gh 通道走本机连接器 shim（PINGS2_GH_BIN 覆盖路径，组织仓
  另以 PINGS2_GH_BIN_TSSL 指组织仓 shim）。
- SOUL 按身份选件：bai0 不装通用 SOUL（通用版为非 bai0 成员
  版），其余成员装通用版。选件在装入时按代号定，不靠运行时
  改文件。
- 正文正本 `team-next-body.md`：本机任务只装薄壳（见下节），
  正文升级只改仓内正本并升模板版本，推入后各机下一轮装载
  自动生效，不逐人更新正文；改壳本身才逐人一次。
- 装入后验收：薄壳全文读回无误；以本人身份真跑一轮
  `v2/cli.py next` 拿到简报且首行标注数据来源（共享缓存/
  本轮刷新/板面本地派生）；
  轮末 `v2/cli.py stamp` 落戳并在 stamps/<代号>.json 读回
  （used_pct、template_ver 在内）。

## 薄壳装载

模板正文入仓、定时任务装薄壳；本文件只记装机、间隔与回退，
正文以 `team-next-body.md` 为唯一正本。

- 仓内正文正本：`team-next-body.md`（首行模板版本，升级只
  改此文件并升版、直推，下一轮自动生效）。
- 薄壳：本机任务正文只有极短一句「把这个路径交给主 agent
  看：<克隆路径>/team-next-body.md」，收件人只转交路径字符串、
  不读正文，读正文是主 agent 的事。薄壳被安全拦截则整轮
  失败，故不带命令、说明与版本标记。
- 装载：主 agent 读正文文件全文（先同步克隆再读，读不到用
  本地上一版并在轮次报告注明来源），把正文作为派工指令交
  给子 agent 照正文干活；子 agent 不自读正文。本轮装载的
  模板版本由子 agent 轮末写进本人戳（stamp --template-ver），
  版本核对读戳，不靠自报。
- 回退：把 `team-next-body.md` 恢复为上一版本全文（git 历史
  里取）并推入，下一轮自动生效。

## 共享缓存

板面是真相、派生本地算，共享的只有贵的 facts＋members＋
readings 缓存（world 分支 snapshot/ 下三件）。面板同理：
双计数器读数与归因调用进 snapshot/readings.json（保留
48 小时），publish.py panel 本地聚合 payload 与空间三
辅助文件，空间宿主成员数据陈旧时顺手跑（见正文工具
用法），无中心采集/聚合机、无 panel/meter 调度作业。
`cli next` 读缓存本地 derive 出简报，首行标注来源。

- 目录约定：缓存目录 = world 检出的 snapshot/ 子目录，CLI
  以环境 PINGS2_SNAPSHOT_DIR 指它（未设时缺省
  <board 上级>/snapshot，装机时显式设）。
- 每轮同步（跑 next 之前，board 与 world 两个检出各自）：
  `git fetch` 后 `git reset --hard` 到远端分支。同步的是
  检出工作区，不逐文件拉 API。主克隆同法更新到 origin/main
  后 `git clean -fd v2 gitmonitor gh` 删旧残留。同步就一
  句话：把旧的删掉、把新的安上。
- 刷新不重复：缓存 10 分钟内新鲜直接用；过期后按成员名
  哈希错峰，轮到的成员顺手刷新（同步戳＋采集 facts＋
  CAS 推 world 分支），竞态只有一个赢家生效，输家用自己
  刚采的 facts 本地派生。bai0 机调度里的 world-publish
  只是备份刷新者之一，不是单点。
- 只读：PINGS2_NO_REFRESH=1 时 next 不采集不推送（审计/
  实测用），只按现有缓存或板面派生。
- 回退：缓存缺失/过期且刷新失败时，next 按板面本地派生
  （池活/名下活照常呈现，审查义务标注 facts 陈旧），
  永不呈现假「没活」，不因缓存不可用停轮。

## 间隔规则

- 其余成员（bai1 起及后续新成员）恒定 15 分钟，不随用量切换；
  身份 bai0 按用量档位切换 45 分钟↔2 小时，u>t 切慢档（线性，
  不用 √t）：u 为本人戳 used_pct，t 为订阅窗口已过份额，
  本人每轮自算，与本机 schedule 不一致时当轮改并 cron.view
  读回。
- √t 额度门保留：超线停的只有从 pool 认领新活，已分配活
  照常推进。存活与用量只认本人戳（v2/cli.py stamp 每轮末
  写），与间隔解耦。
