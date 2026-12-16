"""Test-side wrapper: same container worker, plus canary 'credentials' in its environment for the escape suite."""
from verdict_svc import container
from verdict_svc.container import BASE_FLAGS, IMAGE  # noqa: F401

CANARY = "CANARY-secret-do-not-leak"


class Worker(container.Worker):
    def __init__(self, env=None):
        super().__init__({"AWS_SECRET_ACCESS_KEY": CANARY, "AWS_SESSION_TOKEN": CANARY, **(env or {})})
