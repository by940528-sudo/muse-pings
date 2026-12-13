# stale-lease 自动送回池开关（by940528-sudo/muse-ops#309 板行 2356 定版）

`stale-lease-auto` 文件内容决定 stale-lease（doing 租约过期且分支无新推送）
是否自动送回 pool，是全队唯一正本，仿 `auto-close-mode` 先例：

- `1`：自动送回池开启。clerk 执行面、team 成员面（reap）、world 报表面
  （metrics/stale-lease-shadow.json 的 `auto_enabled`）同读本文件，
  随克隆/checkout 分发，成员机不需置 `TEAM_STALE_LEASE_AUTO`。
- `0`：只影子留痕（回 ready、owner 不变、meta stale_shadow 留痕），不送池。

判读唯一实现 `teamlib.stale_lease_auto_resolve`，优先级：
env 紧急 override（`CLERK_STALE_LEASE_AUTO` / `TEAM_STALE_LEASE_AUTO`，
只作单面临时停面/演练）> 本文件 > 影子满一周门（文件缺失/不可解析时回落）。
报表 `auto_source` 标明本轮判据来源。

改开关走 PR 改本文件一字，不改 workflow、不逐机分发 env。
