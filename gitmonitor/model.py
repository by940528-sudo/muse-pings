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

# One pool only (user ruling 2026-12-23, ops#914): every personal
# credential channel (member PATs and the clerk PAT) draws on the
# same GitHub account counters -- /rate_limit read through two
# different credential channels returns identical counters
# (ops#913) -- so clerk and members are a single accounting pool,
# not two pools merged for display. Decide row 6915 is void: the
# org channel (tssl-org) is excluded from usage counting entirely
# (see EXCLUDED_CREDENTIAL_LABELS); org issue/PR display is
# unaffected. Legacy stored readings/stamps labelled members/clerk
# normalize into the single pool at aggregation; org-labelled data
# is refused by the gate.
POOLS = ("account",)
LEGACY_POOLS = {"members": "account", "clerk": "account"}
RESERVED_POOLS = ("org",)
# Credential labels whose calls never enter usage counting: no
# attribution stamp, no segment, no quarantine error -- excluded
# by ruling, not unregistered. Their consumption still moves the
# shared account counter, so it lands in the unattributed residual
# of the single pool, never in any actor's attribution.
EXCLUDED_CREDENTIAL_LABELS = frozenset({"tssl-org"})


def normalize_pool(pool):
    """Stored pool label -> current pool, or None if not countable."""
    if pool in POOLS:
        return pool
    return LEGACY_POOLS.get(pool)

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


# The two offset core counters (DESIGN.md section 2): "a" is the
# counter /rate_limit reports, "b" is the second counter only the
# issues-endpoint probe sees. Their reset phases drift over time
# (a window re-anchors after idle), so phase alone cannot identify
# a counter -- the identity is recorded at read time and carried
# through to the published window. "" = legacy reading taken
# before identities were recorded; consumers fall back to phase
# clustering for those windows only.
COUNTERS = ("a", "b")


@dataclass(frozen=True)
class Reading:
    """One authoritative counter reading for one pool."""

    pool: str
    observed_at: int  # epoch seconds
    reset_at: int  # epoch seconds; window key together with pool
    limit: int
    remaining: int
    used: int
    run_id: str = ""  # collection round id (DESIGN.md section 2)
    counter: str = ""  # "a" | "b" | "" (legacy, unrecorded)


@dataclass(frozen=True)
class AttributionStamp:
    """One API call, bound to a pool by the credential actually used."""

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
    """One reset window of one pool, with its readings and attribution."""

    pool: str
    reset_at: int
    # Counter identity derived from the window's readings at
    # aggregation: "a"/"b" when every identified reading agrees,
    # "" when no reading carries an identity (legacy) or the
    # readings conflict (disclosed as a gate violation there).
    counter: str = ""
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
