"""Scheduler stub. Automatic runs stay off until a later workflow asks for them."""

from __future__ import annotations

import logging

log = logging.getLogger("jevarroperator.scheduler")


class Scheduler:
    def __init__(self, enabled: bool = False):
        self.enabled = enabled

    def start(self) -> None:
        if self.enabled:
            log.info("Scheduler is enabled, but no automatic jobs are registered yet.")
        else:
            log.info("Scheduler is disabled. Jobs run only when started from the Web UI.")

    def stop(self) -> None:
        return None
