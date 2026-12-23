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
- `deploy/space_aux_build.py`：空间辅助数据构建（space-sync 本体）。
- `deploy/stale_series.py`：久未更新序列（stale 本体）。
- `deploy/sync-clone.sh`：采集轮前克隆自愈（gitmonitor.service 的
  ExecStartPre）。
- `deploy/config.example.json` / `deploy/install.py`：配置骨架与校验，
  形状与现行配置一致（repos 含 sword-world-2-5、无 org_repos）。
- `space/`：空间 git-jian-kong 源码（client/server/drizzle/构建配置）。

路径口径：脚本从 `~/.config/gitmonitor/config.json`（或
`GITMONITOR_CONFIG`）读 data_dir/clone，空间目录
`GITMONITOR_SPACE_DIR` 可覆写；单元模板占位由 install.sh 按目标机
渲染，无写死本机路径。生产数据（读数、payload）是状态不入仓。

## 装法

1. 克隆 muse-pings 到 `~/workspace/muse-pings`。
2. 空间：用 artifact 工具从 `gitmonitor/space/` 建置空间
   git-jian-kong（`space.json` 不在仓内，建置时由工具生成）。
3. `bash gitmonitor/deploy/install.sh`，读回四 timer enabled+active。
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
