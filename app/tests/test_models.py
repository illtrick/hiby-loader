from hibyloader.models import Resolved, TrackInfo

def test_resolved_to_dict_round_trips():
    r = Resolved(kind="album", name="X", tracks=[TrackInfo("id1", "T", ["A"], 1000, 1)])
    d = r.to_dict()
    assert d["tracks"][0]["title"] == "T" and d["truncated"] is False
