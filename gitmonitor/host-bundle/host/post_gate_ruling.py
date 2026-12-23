import sys
sys.path.insert(0, "/home/hatch/workspace/muse-team/gitmirror")
from ghclient import api

CASES = [
    (821, 6982, "bai10"),
    (823, 7023, "bai6"),
    (861, 7207, "bai4"),
]
BODY = """## 裁定纠正（用户 2026-12-22 11:59 主聊天原话口径，supersede bai0 11:44 的摘除）

用户原意：本单排队在 ops#801 质量线收口之后，就应正式挂成阻塞单；不许是「名义非阻塞、实际上做不了」的状态。bai0 11:44 按误读摘除了阻塞并宣布非阻塞——**作废**，以本帖为准。

行 {row} 现由 {owner} doing，gate 工具只许行主本人挂自己的 doing 行。请 {owner} 执行：`team gate {row} --blocked-by 6073`（6073 = ops#801 质量线收口行），挂完在本单回帖凭证。801 收口、6073 done 后按板规矩解锁；本单的完成判据仍以 801 收口后的成品为准。"""

for issue, row, owner in CASES:
    status, data, _ = api("POST", f"/repos/by940528-sudo/muse-ops/issues/{issue}/comments",
                          {"body": BODY.format(row=row, owner=owner)})
    print(issue, status, data.get("id") if isinstance(data, dict) else data)
