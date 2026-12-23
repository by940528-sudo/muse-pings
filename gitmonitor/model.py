"""Data model for the Git monitor rewrite (by940528-sudo/muse-ops#810).

Pure data types only: no I/O, no reference to the previous implementation.
See DESIGN.md for the governing requirements.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Nominal length of one rate-limit reset window, in seconds.
WINDOW_SECONDS = 3600
# Window-length tolerance, fixed value (DESIGN.md section 9, decide
# row 6709).
DEFAULT_WINDOW_TOLERANCE = 300
# Gap threshold, fixed value (DESIGN.md section 9, decide row 6709):
# samples further apart than this used to break the curve segment
# instead of being joined (2.5x the ~5 minute collection period).
# Superseded for the remaining-quota curve by user ruling
# 2026-12-22 (ops#887): the curve now joins across gaps, so this
# value is retained as the recorded 6709 fixed value only and no
# longer shapes any published series.
DEFAULT_GAP_SECONDS = 750

# One account, one counter (ops#913 comment 7976524523): GitHub
# core rate limits are per account, not per token -- every PAT of
# the account (member, clerk and org-channel alike) draws on the
# same counter, proven by two different credentials returning
# identical /rate_limit counters. "members"/"clerk" therefore
# survive only as SOURCE labels (which credential sampled a
# reading / bound a stamp: provenance for attribution), never as
# separate metering pools: aggregation merges both sources into
# one account window per reset, its total recorded once, never
# once per source. "org" stays reserved (decide row 6915) until
# an independently proven bucket -- a different account -- passes
# the enablement gate in DESIGN.md section 1; data labelled org
# is refused by the gate.
POOLS = ("members", "clerk")  # source labels, not metering pools
ACCOUNT_POOL = "account"  # the one published pool
# Sources accepted inside an account window: the two live source
# labels, plus "account" itself for readings rebuilt from a
# published account payload (rebuild.py).
SOURCE_POOLS = POOLS + (ACCOUNT_POOL,)
RESERVED_POOLS = ("org",)

# Category enum, fixed by decide row 6709 (DESIGN.md section 9). The
# emission side (collector) and the publish gate (invariants) share
# this one list; unattributed is a separate residual field, never a
# category. A stamp outside this enum is a gate violation.
CATEGORIES = (
    "issues_pulls_read",
    "issues_pulls_write",
    "repo_read",
    "repo_write",
    "other_read",
    "other_write",
    "other",
    "unclassified",  # reserved defect signal; normally always zero
)


@dataclass(frozen=True)
class Reading:
    """One authoritative /rate_limit reading of the account counter.

    pool is the source label of the credential that sampled it
    (members/clerk, or account when rebuilt from the payload);
    the window key is reset_at alone -- same reset, same counter,
    whatever the source."""

    pool: str
    observed_at: int  # epoch seconds
    reset_at: int  # epoch seconds; the window key
    limit: int
    remaining: int
    used: int
    run_id: str = ""  # collection round id (DESIGN.md section 2)


@dataclass(frozen=True)
class AttributionStamp:
    """One API call; pool is the source label of the credential used."""

    ts: int  # epoch seconds, request time
    pool: str
    actor: str  # member code or clerk identity
    category: str
    count: int = 1
    event_id: str = ""  # inbox event id; collector dedupes on it
    credential_label: str = ""  # bucket label the pool was bound from
    # Reset epoch of the counter window the call actually hit
    # (segment key reset): GitHub core is at least two
    # counters with offset reset windows and /rate_limit reports
    # only one, so a stamp joins the window of its own counter,
    # never the flush-time window of the other counter. 0 = legacy
    # stamp without segment reset; ts alone cannot identify the
    # counter (both hourly grids cover every instant), so those
    # join no window and surface as stamp_counter_ambiguous.
    segment_reset: int = 0


@dataclass
class Window:
    """One reset window of the account counter (pool="account").

    Readings/stamps inside keep their source labels; total is the
    shared counter's max sampled used, attribution sums every
    source, unattributed is the single residual."""

    pool: str
    reset_at: int
    readings: list[Reading] = field(default_factory=list)
    stamps: list[AttributionStamp] = field(default_factory=list)
    # Filled by aggregation; kept explicit so the publish gate can verify
    # the published numbers against the raw inputs.
    total: int | None = None
    by_actor: dict[str, int] = field(default_factory=dict)
    by_category: dict[str, int] = field(default_factory=dict)
    unattributed: int | None = None

    @property
    def start(self) -> int:
        return self.reset_at - WINDOW_SECONDS

    def aggregate(self) -> "Window":
        """Derive total and attribution from raw inputs (DESIGN.md 2/4).

        Total is the max used reading; attribution never modifies it.
        Unattributed is the single residual, never clamped.
        """
        self.total = max((r.used for r in self.readings), default=0)
        self.by_actor = {}
        self.by_category = {}
        for s in self.stamps:
            self.by_actor[s.actor] = self.by_actor.get(s.actor, 0) + s.count
            self.by_category[s.category] = (
                self.by_category.get(s.category, 0) + s.count
            )
        self.unattributed = self.total - sum(self.by_actor.values())
        return self
