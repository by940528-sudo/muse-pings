"""reconciler — derive 单引擎执行面（ops#653）。

判据在 rules、动作按类在本包（review/close/hygiene/commands/
misc/common/apply）、入口在 entry。包级名字供测试与调用方直引。
"""
import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _ROOT)
_sys.path.insert(0, _os.path.join(_ROOT, "clerk"))
import bookkeep  # noqa: E402,F401
import facts  # noqa: E402,F401
import ghsource  # noqa: E402,F401
import mech  # noqa: E402,F401
import teamlib  # noqa: E402,F401
import xrepos  # noqa: E402,F401
from . import apply  # noqa: E402,F401
from facts import (  # noqa: E402,F401
    MACHINE_RE, _MACHINE_TOKEN, SIGNER_RE, _SIGNER_PREFIX_RE,
    VERDICT_REST_RE, clean_body, find_command, has_command, REPO_ALIASES,
    _CROSS_REF_RE, _CROSS_BOARD_ROW_RE, _INLINE_CODE_RE, cross_ref_lint,
    parse_verdict, MACHINE_LINE_WINDOW, parse_machine_line, parse_signer,
    REREVIEW_REQUEST_MARKS, parse_rework_done, parse_block_line,
)
from rules.predicates import (  # noqa: E402,F401
    PREFIX, JST, MECH_RE, T1_SEC, BLOCKED_OBJ_RE, DURATION_RE, log, jst,
    _members, parse_duration, fmt_duration, parse_ask, parse_blocked,
    thread_ref, _round_src_key, ALLOWED_ASSOC, event_authorized,
    _needs_human_src, _src_already_built, _handoff_srcs, parse_command_signer,
    _cmd_src_key, _cmd_seen, _with_cmd_src, _signer_rows, _cmd_rest,
    ASK_ROW_RE, _epoch, parse_ask_row, SCAN_CYCLE_SEC, _silence_ask_row,
    _silence_esc_row, SILENCE_GRACE_MIN, SILENCE_REF, _silence_threshold,
    _branch_pushed_from_xrepo, TRANSFER_DIR, TRANSFER_TTL_SEC, TRANSFER_KEEP,
    TRANSFER_NAME_RE, parse_transfer_name, SLASH_SCAN_WINDOW_SEC,
    _comment_epoch, BOOKKEEP_PER_RUN, XREPO_REPOS, _xrepo_linked,
    _xrepo_expected_reviewer, _xrepo_verdicts, _xrepo_row_covers,
    _open_rework_rows, _author_rereview_request, _rework_submitted,
    _rounds_skip_set, _pool_review_covers_head, _rounds_carrier,
    _xrepo_round_cmds, _clerk_review_src_pr, _clerk_esc_src_pr,
    _is_clerk_auto_review_src, OPS_ISSUE_COVERAGE_T0, _iso_epoch,
    COMMENT_ESCALATION_T0, _ESCALATION_RE, _ESCALATION_DONE_RE,
    _ESCALATION_NEG_RE, _ESCALATION_STRONG_RE, _ESCALATION_DESCRIPTIVE_RE,
    _NEG_PREFIX, _LANDED_ROW_RE, _escalation_hit, _escalation_covered,
    USER_MENTION_T0, _USER_MENTION_RE, _AGENT_SIGNER_RE, _MACHINE_POST_MARKS,
    user_mention_targets, _B_PROPOSAL_MARKER_RE, _close_facts,
    _proposal_records, parse_handoff, _pr_closed_now, _ESCALATION_QUOTED_RE,
    _escalation_clean, _ESCALATION_CLOSURE_RE, _ESCALATION_NEW_MATTER_RE,
    _CITED_ROW_RE, _escalation_self_closure, ORIGIN_CHECK_T0,
    ORIGIN_CHECK_GRACE_SEC, ORIGIN_DERIVED_RE, _ORIGIN_VALUE_RE, _WO_HEAD_RE,
    origin_missing, parse_done_human, done_human_authorized, user_mention_item,
    parse_acceptor_name, src_issue_number,
)
from .common import (  # noqa: E402,F401
    emit_rest_counts, noop, needs_human, board_view, board_view_action, status_block_action, _tag_round_group, emit, full_scan_succeeded, _prev_full_scan_at, double_write_action,
)
from rules.command import (  # noqa: E402,F401 共用 guard 单点
    command_from_cli, command_from_comment, guard_command,
)
from .review import (  # noqa: E402,F401
    rounds_actions, pr_decide_parties, reconcile_decide_default,
)
from .xrepo import (  # noqa: E402,F401
    reconcile_xrepo_verdict_rows, reconcile_xrepo_rounds, reconcile_xrepo_ci_rows, reconcile_review_dedup, reconcile_merged_verdict_audit,
)
from .commands import (  # noqa: E402,F401
    apply_command, command_actions, reconcile_ask, reconcile_blocked, reconcile_hold, reconcile_ready, reconcile_done_human, reconcile_handoff, reconcile_slash_scan,
)


def reconcile_verdict(ev, rows, now, stamps=None):
    return command_actions(command_from_comment(ev, "verdict"),
                           rows, now, stamps)


def _close_command_actions(ev, rows, now):
    return command_actions(command_from_comment(ev, "close"),
                           rows, now)


def reconcile_round(ev, rows, now, stamps=None):
    return command_actions(command_from_comment(ev, "round"),
                           rows, now, stamps)
from .hygiene import (  # noqa: E402,F401
    reconcile_aging, reconcile_silence, reconcile_archive, reconcile_reap, reconcile_transfer_cleanup,
)
from .misc import (  # noqa: E402,F401
    reconcile_scan, reconcile_light_sample_scan, reconcile_recap_scan, reconcile_bookkeep_scan, reconcile_xrepo, reconcile_ops_issue_coverage, reconcile_origin_check_scan, reconcile_comment_escalation, reconcile_ops_comment_escalation, reconcile_user_mention_event, reconcile_user_mention_scan, _escalation_action, _user_mention_action,
)
from .close import (  # noqa: E402,F401
    _close_scan_inputs, _close_scan_actions,
)
from .entry import (  # noqa: E402,F401
    load_stamps_branch, normalize_event, _reconcile_inner, reconcile, main,
)
