#!/usr/bin/env python3
"""clerk -- 文员入口（by940528-sudo/muse-ops#313，设计 §9 Phase 5 任务 2）。

clerk.py 已拆三块，本文件只作入口转发、不留判读/动作定义：
- clerk_routing：事件路由（normalize_event、plan 分发、main 入口；
  双腿触发事件+轮询兜底形态不变，见 .github/workflows/clerk.yml）
- clerk_predicates：谓词库（机读行/命令/署名解析、行与事件谓词、常量）
- clerk_actions：动作执行（plan_* 动作规划、emit/apply_shadow 输出）

既有调用面（workflow 跑 `python3 clerk/clerk.py`、单测 import clerk
取 plan_*/parse_* 等）经下方转发保持不变；新代码请直接 import 对应
三块模块。运行模式与行为口径见 clerk_routing.main 及三块模块头。

用法（Actions 见 .github/workflows/clerk.yml；本地回放见 clerk/tests/）：
  python3 clerk/clerk.py --event-name pull_request \
      --event-file "$GITHUB_EVENT_PATH" --board-dir board
  python3 clerk/clerk.py --dry-run --event-name issue_comment \
      --event-file fixtures/comment-230.json --board-dir fixtures/board-b \
      --now 1796837700
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bookkeep  # noqa: E402,F401  旧调用面转发
import ghsource  # noqa: E402,F401
import iolive  # noqa: E402,F401
import mech  # noqa: E402,F401
import teamlib  # noqa: E402,F401
import xrepos  # noqa: E402,F401
from clerk_predicates import (  # noqa: E402,F401
    PREFIX, JST, MECH_RE, T1_SEC,
    MACHINE_RE, _MACHINE_TOKEN, SIGNER_RE, _SIGNER_PREFIX_RE, VERDICT_REST_RE,
    BLOCKED_OBJ_RE, DURATION_RE, clean_body, find_command,
    has_command, REPO_ALIASES, _CROSS_REF_RE, _BOARD_ROW_RE,
    _INLINE_CODE_RE, cross_ref_lint, parse_verdict, log,
    jst, B_PROPOSAL_SRC_PREFIX, is_b_proposal_row, NOROW_SRC_RE,
    is_norow_check_row, quota_allows_new_work,
    auto_assign_eligible, _members, MACHINE_LINE_WINDOW, parse_machine_line,
    parse_signer, parse_duration, fmt_duration, parse_ask,
    parse_blocked, parse_stamp, load_stamps, next_row_id,
    thread_ref, parse_board, load_board, _round_src_key,
    ALLOWED_ASSOC, event_authorized, REVIEW_TITLE_MARKS, is_review_row,
    _needs_human_src, _src_already_built, _handoff_srcs, parse_command_signer,
    _cmd_src_key, _meta_srcs, _cmd_seen, _with_cmd_src,
    _signer_rows, _cmd_rest, _human_done_entries, ASK_ROW_RE,
    _epoch, parse_ask_row, SCAN_CYCLE_SEC, _is_silence_row,
    _silence_ask_row, _silence_esc_row, SILENCE_GRACE_MIN, SILENCE_REF,
    _silence_threshold, _branch_pushed_from_xrepo, TRANSFER_DIR, TRANSFER_TTL_SEC,
    TRANSFER_KEEP, TRANSFER_NAME_RE, parse_transfer_name, SLASH_SCAN_WINDOW_SEC,
    _comment_epoch, BOOKKEEP_PER_RUN, XREPO_REPOS,
    _xrepo_linked, _xrepo_expected_reviewer, _xrepo_verdicts, _xrepo_row_covers,
    REREVIEW_REQUEST_MARKS, parse_rework_done, _open_rework_rows, _author_rereview_request, _rework_submitted,
    _rounds_skip_set, _pool_review_covers_head, _rounds_carrier, _xrepo_round_cmds,
    _clerk_review_src_pr, _clerk_esc_src_pr, _is_clerk_auto_review_src,
    OPS_ISSUE_COVERAGE_T0, _iso_epoch,
    COMMENT_ESCALATION_T0, _ESCALATION_RE, _ESCALATION_DONE_RE, _ESCALATION_NEG_RE,
    _ESCALATION_STRONG_RE, _ESCALATION_DESCRIPTIVE_RE, _NEG_PREFIX, _LANDED_ROW_RE,
    _escalation_hit, _escalation_covered, USER_MENTION_T0, _USER_MENTION_RE,
    _AGENT_SIGNER_RE, _MACHINE_POST_MARKS, user_mention_targets, _B_PROPOSAL_MARKER_RE,
    _close_facts, _proposal_records, parse_handoff, _pr_closed_now,
    _ESCALATION_QUOTED_RE, _escalation_clean, _ESCALATION_CLOSURE_RE,
    _ESCALATION_NEW_MATTER_RE, _CITED_ROW_RE, _escalation_self_closure,
    ORIGIN_CHECK_T0, ORIGIN_CHECK_GRACE_SEC, ORIGIN_DERIVED_RE, _ORIGIN_VALUE_RE, _WO_HEAD_RE, origin_missing,
)
from clerk_actions import (  # noqa: E402,F401
    emit_rest_counts, noop, needs_human, board_view,
    board_view_action, status_block_action, _tag_round_group, rounds_actions,
    plan_round, plan_verdict, plan_ask, plan_blocked,
    plan_hold, plan_ready, plan_close_cmd, plan_done_human,
    plan_aging, plan_silence, plan_archive, plan_lease_expired,
    plan_transfer_cleanup, plan_slash_scan, plan_scan, plan_light_sample_scan,
    plan_recap_scan,
    plan_bookkeep_scan, plan_xrepo_verdict_rows,
    plan_xrepo_rounds, plan_xrepo_ci_rows, plan_review_dedup, plan_xrepo_reconcile,
    plan_ops_issue_coverage, plan_origin_check_scan, _escalation_action, plan_comment_escalation, plan_ops_comment_escalation,
    full_scan_succeeded, _prev_full_scan_at, double_write_action,
    pr_decide_parties, plan_merged_verdict_audit, _board_done_substantive,
    _user_mention_action, plan_user_mention_event, plan_user_mention_scan, plan_close_when, plan_decide_default,
    plan_handoff, plan_board_done_close, emit, apply_shadow,
)
from clerk_routing import (  # noqa: E402,F401
    load_stamps_branch, normalize_event, _plan_inner, plan,
    main,
)


if __name__ == "__main__":
    sys.exit(main())
