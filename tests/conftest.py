"""Keep the test run off the drawer's own autosave.

Every POST to the editor saves the drawing to out/autosave — the copy the
page offers back as "上次做到一半的图". The tests post a great deal, so a test
run used to replace the real one with whatever the last test drew.
"""
import pytest


@pytest.fixture(autouse=True, scope="session")
def _private_autosave(tmp_path_factory):
    from openpnid import server
    real = server.AUTOSAVE
    server.AUTOSAVE = tmp_path_factory.mktemp("autosave")
    yield
    server.AUTOSAVE = real
