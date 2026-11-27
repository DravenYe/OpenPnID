"""Test isolation.

Two kinds of shared state have bitten this suite:

* **The runtime symbol registry.** Importing a foreign drawing registers its
  symbols for the session, and `catalog.spec()` resolves a DEXPI class by
  scanning the placeable symbols. A leftover import can therefore change a
  later test. Individual tests clearing up in a `finally` is not enough — it
  only takes one that forgets.
* **The clock.** `proteus.dumps()` stamps the file with the current time, so
  two exports a second apart differ. That showed up as an intermittent
  failure in the snapshot round-trip.

  It was first "fixed" by patching `proteus.dumps` here. That never worked:
  every test module does `from openpnid.proteus import dumps`, binding the
  real function at import time, so replacing the module attribute afterwards
  changed nothing. The failure stayed rare only because one test compares two
  exports and they rarely straddled a second. Patching `proteus._now`
  instead sits below every caller, whatever it imported and however.
"""
from datetime import datetime, timezone

import pytest

from openpnid import proteus, shapes

FROZEN = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    from openpnid import server
    # The editor saves its drawing after every edit; tests must not write into out/.
    monkeypatch.setattr(server, "AUTOSAVE", tmp_path / "autosave")
    # One sheet per test: the editor's project would otherwise collect sheets.
    server._set_project("测试工程", [server._drawing])
    shapes.forget_runtime()
    monkeypatch.setattr(proteus, "_now", lambda: FROZEN)
    yield
    shapes.forget_runtime()
