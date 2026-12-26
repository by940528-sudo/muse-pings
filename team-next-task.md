# team next 预定任务（装机、间隔与回退）

成员本机唯一的唤醒源是各自的 team next 预定任务。任务定义住在各机
调度器里、不在本仓，克隆自动更新只同步克隆工作区、**不覆盖预定
任务定义**。所以正文以本模板为准、每人一次性装入本机任务；
间隔：其余成员恒定 15 分钟，不随用量切换；bai0 按用量档位
切换 45 分钟↔2 小时（u>t 切慢档，线性不用 √t），本人按戳
自算、当轮改 schedule。√t 额度门照旧（超线停接池行新活、
在办/点名/已接审查照常）。同一模板全队共用，含 bai0。

## 统一安装（按身份选件，一次装入）

- 同一工具包（本仓克隆）：`v2/` 六个模块（ledger/derive/cli/
  meter/publish/sched）随克隆更新，不按人改脚本、不手工改
  正文或间隔。
- board 检出：另备一个切到 board 分支的克隆目录，v2 CLI 以
  环境 PINGS2_BOARD_DIR=<该检出>/board、PINGS2_BOARD_PUSH=git
  运行，板面写入经它 commit/push。成员表与戳目录缺省在该
  检出上级（members.json / stamps/），发布侧汇戳成 members。
- world 检出：另备一个切到 world 分支的克隆目录（与 board
  检出同法），发布快照住在它的 snapshot/ 下（见「发布快照」
  节）；v2 CLI 以环境 PINGS2_SNAPSHOT_DIR=<该检出>/snapshot
  读快照。
- gh 通道走本机连接器 shim（PINGS2_GH_BIN 覆盖路径，组织仓
  另以 PINGS2_GH_BIN_TSSL 指组织仓 shim）。
- SOUL 按身份选件：bai0 不装通用 SOUL（通用版为非 bai0 成员
  版），其余成员装通用版。选件在装入时按代号定，不靠运行时
  改文件。
- 正文正本 `team-next-body.md`：本机任务只装薄壳（见下节），
  正文升级只改仓内正本并升模板版本，合入后各机下一轮装载
  自动生效，不逐人更新正文；改壳本身才逐人一次。
- 装入后验收：薄壳全文读回无误；以本人身份真跑一轮
  `v2/cli.py next` 拿到简报且首行标注「数据：发布快照」；
  轮末 `v2/cli.py stamp` 落戳并在 stamps/<代号>.json 读回
  （used_pct、template_ver 在内）。

## 薄壳装载（现行形态）

模板正文入仓、定时任务装薄壳；本文件只记装机、间隔与回退，
正文以 `team-next-body.md` 为唯一正本。

- 仓内正文正本：`team-next-body.md`（首行模板版本，升级只
  改此文件并升版、PR 池审合入，试点下一轮自动生效）。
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
  里取）并合入，下一轮自动生效；板面格式回退见切换计划
  （v2/CUTOVER.md）的回滚条。

## 发布快照（成员侧）

发布侧（bai0 主机）每轮把 world.json 与 inbox/<成员>.json
推到 world 分支的 snapshot/ 下。`cli next` 优先读快照出简报
（单轮零 GitHub 扇出），判据：world.json 与本人 inbox 的
generated_at 一致且距今 10 分钟内，简报首行标注
「数据：发布快照（N 分钟前）」。

- 目录约定：快照目录 = world 检出的 snapshot/ 子目录，CLI
  以环境 PINGS2_SNAPSHOT_DIR 指它（未设时缺省
  <board 上级>/snapshot，一般不合此形态，装机时显式设）。
- 每轮同步（装载时、跑 next 之前，在 world 检出目录里）：
  `git fetch origin world` 后 `git reset --hard origin/world`，
  与 board 检出的同步同法。同步的是检出工作区，不逐文件拉
  API。
- 回退：同步失败、快照缺失或已过期时，next 自动回退实时
  采集（简报首行标注「数据：实时采集」，慢但永远新鲜），
  不因快照不可用停轮；连续多轮吃不到快照先查 world 检出
  同步，再查发布侧 publish-status 的 snapshot_push 记录。

## 间隔规则

- 其余成员（bai1 起及后续新成员）恒定 15 分钟，不随用量切换；
  身份 bai0 按用量档位切换 45 分钟↔2 小时，u>t 切慢档（线性，
  不用 √t）：u 为本人戳 used_pct，t 为订阅窗口已过份额，
  本人每轮自算，与本机 schedule 不一致时当轮改并 cron.view
  读回。
- √t 额度门保留：超线停的只有从 pool 认领新活，已分配活
  照常推进。存活与用量只认本人戳（v2/cli.py stamp 每轮末
  写），与间隔解耦。
