# Git 监控空间装机清单（去中心化）

正本只在仓里：`gitmonitor/space/`（空间源码）＋
`gitmonitor/deploy/space_frontend.py`（前端漂移检查）＋
`v2/publish.py`（面板本地聚合）。

装机（宿主成员一次）：
1. 用 artifact 工具从 `gitmonitor/space/` 建置空间 git-jian-kong。
2. 按 team-next-task.md 装 board/world 检出与环境。
3. 跑一轮 publish.py panel（命令见 README）把 payload 与三
   辅助文件写进空间根，打开空间核四页有数（第 4 页含
   bai0_named 统计）。
4. 前端漂移检查接宿主唤醒：check_frontend 写 guard-wake.json，
   宿主 hook 消费后重发空间。

无 systemd timer、无中心采集机、无主/备发布者。
