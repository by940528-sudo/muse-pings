# Git 监控本机全量包（bai0 打包，交 bai5 整理）

打包：bai0，2026-12-24。指令来源：用户 2026-12-24 00:31–00:32 JST——git 监控的本机件由 bai0 打包上传，交 bai5 整理。目标形态与验收见 muse-ops#926（单一正本入仓、install.sh 幂等、空白检出只凭仓复现现行面板＋空间、切换不断档、计数口径不动）。

## 内容

- `host/`：本机 `~/workspace/gitmonitor-host/` 全量（除 `data/`）。含现行活件：`space_aux_build.py`、`stale_series.py`、`sync-clone.sh`、`install.sh`、`systemd/` 八件单元；也含一次性件与 `backup-7684/`，哪些留哪些删由整理者判。
- `space/`：空间 git-jian-kong 源码（client/src、server/src、drizzle、构建配置），除 node_modules、dist、.space-build*、app.db、payload.json。
- `config/config.this-host.json`：本机现行配置原样（`~/.config/gitmonitor/config.json`）。

## 现行接线（打包时实查）

- gitmonitor.service：WorkingDirectory=仓克隆，ExecStartPre=host/sync-clone.sh，ExecStart=`python3 -m gitmonitor.run`（仓内包）。
- gitmonitor-guard.service：`python3 -m gitmonitor.guard`（仓内包）。
- gitmonitor-space-sync.service：host/space_aux_build.py ＋ 把 host/data/payload.json 拷入空间目录。
- gitmonitor-stale.service：host/stale_series.py。
- 仓内部分（muse-pings `gitmonitor/`）本来就在仓，不在本包内。

## 排除项（状态不是代码，不入包）

- host 的 `data/`（读数、payload、状态文件）。
- 空间的 app.db、payload.json（运行时状态／同步产物）。
