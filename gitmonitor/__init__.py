"""Git monitor data pipeline, rewritten from scratch.

Design: DESIGN.md (by940528-sudo/muse-ops#810). This package is built and
verified independently first; the old pipeline is deleted wholesale only
at cutover, with no dual track and no migrated history. The publish gate
is invariants.check_windows (DESIGN.md section 7).
"""
