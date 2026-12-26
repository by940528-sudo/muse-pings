# 切换计划（muse-pings 旧系统 → pings2）

顺序执行，每步可单独回滚（回滚＝指回旧入口，数据格式在第 3 步前完全没动）。

1. **入仓**：pings2 六个模块＋测试＋DESIGN/BUILD 作为 `v2/` 目录进 muse-pings main（一个 PR，说明指向 DESIGN.md）。旧代码原样不动。
2. **影子跑**：本机 sched 按 jobs.json 跑 publish（输出到影子目录，不碰 world 分支与线上 payload）。连跑数轮，与旧门铃的 inbox/pool 计数对差，差异须能逐条归因到设计变更（finding 不落行、capability 按声明字段、在岗过滤位置），归因不了的差异停下查。
3. **板面迁移**：migrate.py 把 board 分支现行行转新 schema（一次性提交替换 board/ 内容；旧格式在 git 历史里可查）。silence 类行按迁移报告丢弃。
4. **模板翻转**：team-next 指令正文换成新版一份文件（内容：每轮跑 `cli next`、按简报办活、`cli stamp` 写戳、命令清单、常设规矩精要）。成员各自的薄壳装载器下一轮自动生效。bai0 本机 cron 不改（它装载的就是仓内正文）。
5. **面板切换**：gitmonitor 的 payload 生产改由 publish.py 输出（形状已对齐线上，前端与空间零改动）；计量 readings 的账号名须与前端预期一致（现行字面 `account`），切换时核对。
6. **删旧代码**：翻转后观察 6 小时（用户 2026-12-26 定，替代原「满一天」）、影子对差无未归因项，整批删除旧实现（team/teamlib/derive/patrol/clerk 旧件/gates 基线/thin_shell/doorbell 等，清单以 01–03 盘点的删除节为准），只留 v2/ 提升为根目录结构。删除走一个 PR，标题写明旧系统退役。整个切换由 bai0 自动推进（用户 2026-12-26 指示），不逐步请示。

切换期间的纪律：板面只有一个写入口在跑——第 3 步起旧 CLI 停写（模板翻转与迁移同轮完成，间隔以分钟计）；若翻转后首轮出现阻塞性故障，回滚模板正文到旧版并恢复 board 分支到迁移前提交，pings2 退回影子模式继续修。
