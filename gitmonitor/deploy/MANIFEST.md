# Git 监控装机包（单一正本，by940528-sudo/muse-ops#926）

正本只在仓里：`gitmonitor/` 核心（采集、guard、面板生成）＋本目录
`gitmonitor/deploy/`（宿主装机件）＋`gitmonitor/space/`（空间源码）。
本机只留在用件与状态（配置、数据、已装单元副本）。

## 包内容

- `deploy/install.sh`：幂等装机。渲染 `deploy/systemd/` 八件单元
  模板（gitmonitor / -guard / -space-sync / -stale 的 service+timer）、
  配置缺失时经 `deploy/install.py` 生成骨架、enable 四个 timer 并读回。
  `--dry-run` 只打印渲染结果；`--prefix DIR` 空白验收（全部落在
  DIR 下、不调 systemctl）。
- `deploy/space_aux_build.py`：空间辅助数据构建（space-sync 本体），
  每轮连带跑 `deploy/space_frontend.py` 前端新鲜度检查：main 上
  `gitmonitor/space/` 与已装空间代码哈希不一致时，按 guard-wake
  协议落 `space-frontend` 唤醒，守护钩子消费唤醒本机 agent 用
  artifact 工具重发（9726）；哈希一致自动清唤醒，无手工标记。
  前端更新口径正本见 deploy/README「Space frontend updates」。
- `deploy/stale_series.py`：久未更新序列（stale 本体）。
- `deploy/sync-clone.sh`：采集轮前克隆自愈（gitmonitor.service 的
  ExecStartPre 直指脚本本体，仓内 mode 100755，install.sh 装机时
  再 chmod +x 兜底，防可执行位丢失被 unit 的 `-` 前缀静默吞掉）。
  同步失败（fetch 失败、脏树挡快进、历史分叉、快进失败、克隆
  缺失）一律非零退出并把原因（含 git 原始报错）打到 stderr 进
  journal，不再恒 exit 0 吞错（ops#928 补充条）；`-` 前缀只保证
  采集轮照常跑，失败当轮在 journal 可见，不等 stale 滞后暴露。
- `deploy/install-one-click.sh`：一键封装（install.sh＋数据/空间
  就位检查＋守护钩子注册），仓内布局与打包布局（脚本在包根）
  两种都认。
- `deploy/config.example.json` / `deploy/install.py`：配置骨架与校验，
  形状与现行配置一致（repos 含 sword-world-2-5、无 org_repos）。
- `space/`：空间 git-jian-kong 源码（client/server/drizzle/构建配置）。

路径口径：部署 home 由克隆位置推导（克隆在
`<home>/workspace/<name>` 时取祖父目录，更深 checkout 取首个
`/workspace/` 前缀），不用调用方 `HOME`——sudo 重装时
`HOME=/root` 照取会渲染出 /root 下的空部署（by940528-sudo/muse-ops#928）；
`GITMONITOR_HOME` 可显式覆写，推导不出且调用方 `HOME=/root` 而
克隆不在 /root 下时 install.sh / install-one-click.sh 拒绝渲染
（exit 2）。config 默认在推导 home 的
`.config/gitmonitor/config.json`（或 `GITMONITOR_CONFIG`），
`~/` 按推导 home 展开，读 data_dir/clone；空间目录
`GITMONITOR_SPACE_DIR` 可覆写；四个 service 模板统一钉
`Environment=HOME=` 与 `Environment=GITMONITOR_CONFIG=`；
单元模板占位由 install.sh 按目标机渲染，无写死本机路径。
生产数据（读数、payload）是状态不入仓。

## 装法

1. 克隆 muse-pings 到 `~/workspace/muse-pings`。
2. 空间：用 artifact 工具从 `gitmonitor/space/` 建置空间
   git-jian-kong（`space.json` 不在仓内，建置时由工具生成）。
3. `bash gitmonitor/deploy/install-one-click.sh --host-id <本机代号>`：装四 timer、host_id 写入配置、钩子薄壳就位并打印注册参数、等一轮 timer 验收读回（`--no-wait` 跳过但明示未验收）。无 host_id 拒绝装机（空值是旧版主发布模式）。
4. guard 唤醒钩子（team-quota-timer-guard）不在本包内，另行装齐
   并实测整链（见 deploy/README.md 的 wake-file 协议）。
5. 验收以真实 timer 触发轮次读回为准（EXP-0009）：payload 新鲜、
   `collector_code.code_stale=false`、面板与空间形状一致。

## 一次性件去留（bai0 打包件判定，2026-12-24）

不入仓：`backup-7684/`（旧单元与状态备份）、`patch_board_*.py`、
`repair_replay*.py`、`post_gate_ruling.py`（一次性修补）、
`config-verify.json`、`list_functions_args.json`、
`space-repoint-check-*.json`（一次性核查产物）、
`config.this-host.json`（本机现行配置，形状已进 config.example.json）。

## 宿主切换（bai0 本机，切换不断档）

拉 main → 跑新 `install.sh`（先并行验证渲染与 timer 读回）→
四 timer 改跑仓内包部署件 → 下一轮 payload 读回
`collector_code.code_stale=false` 与新鲜度 → 面板与空间实景复验
各一次 → 旧 `~/workspace/gitmonitor-host/` 活件退役（数据目录
`data/` 保留，配置 data_dir 不变、不迁移）。
