"""The pieces the installed package and the desktop app rely on."""
from openpnid import paths
from suite import server


def test_the_page_offers_quit_only_in_the_desktop_app(monkeypatch):
    c = server.shell.test_client()
    assert c.get("/api/app").get_json() == {"desktop": False}
    assert c.post("/api/quit").status_code == 403          # run from a terminal: Ctrl+C, not the page


def test_work_goes_where_openpnid_home_says(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENPNID_HOME", str(tmp_path))
    assert paths.work_dir() == tmp_path


def test_from_a_checkout_work_stays_in_out(monkeypatch):
    monkeypatch.delenv("OPENPNID_HOME", raising=False)
    assert paths.work_dir() == paths.ROOT / "out"


def test_the_help_pages_are_found():
    d = paths.docs_dir()
    for name in ("使用说明.html", "HSG253-方法论.html", "ISA5.1-HGT20505-仪表代号速查表.md"):
        assert (d / name).is_file(), name


def test_the_isolation_module_has_a_drawing_without_data():
    from eip import SAMPLE_C01
    assert SAMPLE_C01.is_file() and SAMPLE_C01.with_suffix(".svg").is_file()
    assert "data" not in SAMPLE_C01.parts
