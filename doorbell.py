#!/usr/bin/env python3
"""旧入口转发垫片：薄壳兜底仍指向 doorbell/team 的成员，
转发到现行装载器哑层（同步装机落戳），不维护第二套逻辑。
删旧入口前须逐成员读回壳指向、全员 ack——垫片是 ack 前的
不变量，成员壳更新后本文件整类删。"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import thin_shell


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--as", dest="member", required=True)
    ap.add_argument("--root", default=os.path.dirname(
        os.path.abspath(__file__)))
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)
    text, state = thin_shell.load_body(
        args.member, root, thin_shell.default_state_dir())
    note = thin_shell.auto_stamp(
        args.member, root, state["template_ver"])
    alert = thin_shell._join_alert(state["alert"], note) if note \
        else state["alert"]
    note = thin_shell.readiness(args.member, root,
                                state["template_ver"])
    if note:
        alert = thin_shell._join_alert(alert, note)
    thin_shell.ensure_alert_row(
        args.member, root, thin_shell.default_state_dir(), alert)
    print(f"[doorbell-shim] template_ver={state['template_ver']} "
          f"alert={alert or 'none'}")
    return 0  # 降级存活不计失败：轮次不因工具故障被调度暂停


if __name__ == "__main__":
    raise SystemExit(main())
