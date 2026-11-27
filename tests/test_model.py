from openpnid.model import Drawing


def test_connect_creates_a_segment_not_just_a_line():
    d = Drawing()
    d.place("Tank", 0, 0, tag="T-101")
    d.place("BallValve", 40, 0, tag="V-101")
    pipe = d.connect("Tank-1", "out", "BallValve-1", "in", line_number="1001")
    assert pipe.id.startswith("PipingNetworkSystem")
    assert len(d.pipes) == 1


def test_open_ports_are_reported():
    d = Drawing()
    d.place("ReciprocatingPump", 0, 0, tag="P-101")
    kinds = {i["kind"] for i in d.issues()}
    assert "open_port" in kinds
    assert "no_piping" in kinds


def test_refuse_duplicate_pipe():
    d = Drawing()
    d.place("Tank", 0, 0)
    d.place("BallValve", 40, 0)
    d.connect("Tank-1", "out", "BallValve-1", "in")
    try:
        d.connect("BallValve-1", "in", "Tank-1", "out")
        assert False, "should have refused"
    except ValueError:
        pass
