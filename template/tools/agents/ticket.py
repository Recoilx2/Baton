#!/usr/bin/env python3
"""ticket.py: the GitHub contract as one command.

Every label change, claim, handoff, review, merge and close goes through this
script, so every harness does them the same way. Standard library only; it
shells out to `gh` and `git`. Run `ticket.py -h` for the commands.

Signature: pass --as "<role>" or set AGENT_SIGNATURE (role may carry an
instance tag, implementer#2, for parallel sub-agents). Old long signatures
("<role> · <harness> · <model>") still parse; writing uses the role alone.
Role: orchestrator or implementer. Roles aren't tied to harnesses: which
harness and model plays a role is recorded in project.json's `roles` table.
Every command checks everything first and writes only when all checks pass.
"""
from __future__ import annotations

import sys
import time  # noqa: F401  (tests reach ticket.time)
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mirror  # noqa: E402,F401  (the disposable local tracker copy)

# The code lives in the ticketlib package (see MAINTAINING.md); every name is
# re-exported here so `ticket.X` keeps working for tests and relay.py.
from ticketlib.model import *  # noqa: E402,F401,F403
from ticketlib.approval import *  # noqa: E402,F401,F403
from ticketlib.github import *  # noqa: E402,F401,F403
from ticketlib.verify import *  # noqa: E402,F401,F403
from ticketlib.claims import *  # noqa: E402,F401,F403
from ticketlib.batch import *  # noqa: E402,F401,F403
from ticketlib.nextjob import *  # noqa: E402,F401,F403
from ticketlib.decisions import *  # noqa: E402,F401,F403
from ticketlib.review import *  # noqa: E402,F401,F403
from ticketlib.merge import *  # noqa: E402,F401,F403
from ticketlib.tickets import *  # noqa: E402,F401,F403
from ticketlib.reports import *  # noqa: E402,F401,F403
from ticketlib.audit import *  # noqa: E402,F401,F403
from ticketlib.cli import *  # noqa: E402,F401,F403
from ticketlib.cli import main  # noqa: E402


if __name__ == "__main__":
    sys.exit(main())
