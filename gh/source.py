#!/usr/bin/env python3
"""gh.source — 事件源只读富化与关联单号解析
（by940528-sudo/muse-ops#649）。

linked_issue_numbers/ops_linked_numbers/close_when_pr_refs 为
关联口径唯一实现；GhSource 用 REST 只读接口取单据正文/PR 头/
当前状态/transfer 清单，输出与回放夹具同形 dict。只读硬约束：
本模块只有 GET，传输走 gh.transport，单测可注入假 api。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
import schema  # noqa: E402  首部声明解析单点


def linked_issue_numbers(body):
    """PR 正文 -> 关联单号（机械关单的关联口径，全队唯一实现）：
    Closes/Fixes/Resolves #N 关键字（正文任意处）＋首部区机读行/
    「单：#N」声明（同仓写法）。首部声明解析走 facts 单点；
    「单：」须行首或字段分隔锚定，「清单：…」子串与正文深处提及
    不认（B4）；带仓写法「单：<仓>#N」不是同仓单号，不在此返回（derive 侧认全形）。
    enrich_payload（本仓事件富化）与 gh.xrepo 跨仓对账共用本函数。"""
    nums = [int(x) for x in re.findall(
        r"(?:closes|fixes|resolves)\s+#(\d+)", body or "", re.I)]
    # 首部「单：」声明解析单点 facts（ops#574 板行 4175）：本函数
    # 只收同仓写法（repo=None），带仓写法不冒充同仓单号。
    decl = schema.parse_head_single_declaration(body)
    if decl and decl[0] is None:
        nums.append(decl[1])
    return list(dict.fromkeys(nums))


def ops_linked_numbers(repo, title, body):
    """已合入 PR -> 显式关联的 muse-ops 单号（ops#305：文本
    关联已删）：只认 Closes/Fixes/Resolves by940528-sudo/
    muse-ops#N 全称与行首「关联：by940528-sudo/muse-ops#N」；
    muse-ops 本仓 PR 另走 linked_issue_numbers（Closes／机读行
    同仓口径）。标题/正文顺带提 ops#N 不算关联。事实提取单点
    在此（ops#612 R4），gh.xrepo 只消费结论。"""
    text = f"{title or ''}\n{body or ''}"
    nums = [int(x) for x in re.findall(
        r"(?i)\b(?:closes|fixes|resolves)\s+"
        r"by940528-sudo/muse-ops#(\d+)", text)]
    nums += [int(x) for x in re.findall(
        r"(?m)^关联\s*[:：]\s*by940528-sudo/muse-ops#(\d+)\s*$",
        text)]
    if repo == "muse-ops":
        nums += linked_issue_numbers(text)
    return list(dict.fromkeys(nums))


def close_when_pr_refs(body):
    """单据正文 close_when 机读头点名的 PR -> [(仓短名, 号)]。
    事实提取单点在此（ops#612 R4），gh.xrepo 只消费结论。"""
    return [(repo, int(num)) for repo, num in re.findall(
        r"pr_merged\(by940528-sudo/([\w-]+)#(\d+)", body or "")]


class GhSource:
    """只读事件源。api 为 (method, repo_full, path) -> (status, data)。"""

    def __init__(self, api=None):
        if api is None:
            from . import transport
            api = transport.call_api
        self._api = api
        self.degraded = []  # 降级逐项记录，调用方随运行结果披露

    def _get(self, repo, path):
        status, data = self._api("GET", repo, path)
        if status != 200:
            raise RuntimeError(f"GhSource GET {path} -> {status}")
        return data

    def issue_body(self, repo, number):
        data = self._get(repo, f"issues/{number}")
        return (data or {}).get("body") or ""

    def issue_meta(self, repo, number):
        """单据正文＋创建时间一次取齐（created_at 供 PR 证据
        时间门 ops#467，不增请求）。"""
        data = self._get(repo, f"issues/{number}") or {}
        return {"body": data.get("body") or "",
                "created_at": data.get("created_at") or ""}

    def pr_head(self, repo, number):
        data = self._get(repo, f"pulls/{number}")
        return ((data or {}).get("head") or {}).get("sha") or ""

    def pr_current(self, repo, number):
        data = self._get(repo, f"pulls/{number}") or {}
        return {"state": data.get("state") or "",
                "merged": bool(data.get("merged"))}

    def transfer_files(self, repo):
        """transfer/ 暂存区清单 [{name, sha}]（ops#87，文员 48 小时
        清理用）。目录不存在（404）返回 []；其他失败返回 None——
        plan 对 None 出声跳过，不把取不到误判成空目录。只列文件，
        子目录不入清单（口径：暂存区不建子目录）。"""
        status, data = self._api("GET", repo, "contents/transfer")
        if status == 404:
            return []
        if status != 200 or not isinstance(data, list):
            return None
        return [{"name": x["name"], "sha": x.get("sha")}
                for x in data if x.get("type") == "file" and x.get("name")]

    def build_schedule_payload(self, repo):
        """schedule 事件的真实载荷：定时扫描只读板与戳，不读评论，
        载荷只需仓名。repository.name 用仓短名以对齐 normalize_event
        的既有口径。另挂 transfer_files 清单供暂存区过期清理。"""
        short = repo.rsplit("/", 1)[-1]
        return {"repository": {"name": short, "full_name": repo},
                "transfer_files": self.transfer_files(repo)}

    def enrich_payload(self, payload, event_name, repo):
        """把真实载荷缺的字段从 API 补齐（就地修改并返回 payload）：
        - pull_request merged：按 PR 正文 Closes #N 补 issue_bodies；
        - pull_request opened/synchronize/reopened/edited：现查 PR
          当前 state/merged 挂 pr_current，供 plan 处理前校验防
          迟到事件复活审查行（板行 1713）；现查失败记降级，
          plan 退对账快照/载荷状态判读；
        - issue_comment（PR 线程）：补 pr_head 供 /verdict 绑头校验。
        逐项补、逐项记降级：单项失败只丢该项（已取到的正文保留），
        失败计数进 self.degraded 随运行结果披露，不整段吞错。"""
        if event_name == "pull_request":
            pr = payload.get("pull_request") or {}
            if payload.get("action") == "closed" and pr.get("merged"):
                bodies, created_ats = {}, {}
                for no in linked_issue_numbers(pr.get("body")):
                    try:
                        meta = self.issue_meta(repo, no)
                        bodies[str(no)] = meta["body"]
                        created_ats[str(no)] = meta["created_at"]
                    except Exception as e:
                        self.degraded.append(
                            f"单 #{no} 正文补齐失败（{type(e).__name__}: {e}）")
                if bodies:
                    payload["issue_bodies"] = bodies
                    payload["issue_created_ats"] = created_ats
            elif payload.get("action") in ("opened", "synchronize",
                                            "reopened", "edited"):
                try:
                    payload["pr_current"] = self.pr_current(
                        repo, pr.get("number"))
                except Exception as e:
                    self.degraded.append(
                        f"PR #{pr.get('number')} 当前状态补齐失败"
                        f"（{type(e).__name__}: {e}）")
        elif event_name == "issue_comment":
            issue = payload.get("issue") or {}
            if "pull_request" in issue:
                try:
                    payload["pr_head"] = self.pr_head(
                        repo, issue.get("number"))
                except Exception as e:
                    self.degraded.append(
                        f"PR #{issue.get('number')} 当前头补齐失败"
                        f"（{type(e).__name__}: {e}）")
        return payload

