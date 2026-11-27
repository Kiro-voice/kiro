import os

os.environ["KIRO_LLM_ENABLED"] = "0"  # tests never call the network
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

import pytest

from kiro.db.seed import seed
from kiro.db.store import Ledger
from kiro.dialogue.manager import Kiro, TurnMeta


@pytest.fixture()
def ledger():
    led = Ledger("sqlite:///:memory:")
    seed(led, "shop")
    return led


@pytest.fixture()
def kiro(ledger):
    return Kiro(ledger, "shop")


@pytest.fixture()
def say(kiro):
    def _say(text, trigger="tap", speaker="shopkeeper", mode=None, final=True, **kw):
        meta = TurnMeta(mode=mode or kiro.session.mode, trigger=trigger, speaker=speaker, final=final, **kw)
        return kiro.handle_text(text, meta)

    return _say
