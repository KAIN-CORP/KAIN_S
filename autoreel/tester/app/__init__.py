"""AutoReel Tester: the independent QA and compliance gate (P4).

The Tester reads a Creator handoff (``ready_test/<job_id>/``), runs eight
pluggable checks, writes a strict ``TestReport`` and decides the job's fate:

- any ``fail``  -> ``rejected/`` handoff + ``TESTING -> REJECTED`` (max 2 retries)
- only ``warn`` -> human review queue (``TESTING -> NEEDS_REVIEW``)
- all ``pass``  -> approved manifest in ``ready/`` + ``TESTING -> APPROVED``

Every report is an automated risk check, not legal advice.
"""

__version__ = "0.1.0"
