from hibyloader.lyrics import fetch

SYNCED = {"syncedLyrics": "[00:01.00] hi", "plainLyrics": "hi"}
PLAIN = {"syncedLyrics": None, "plainLyrics": "words"}

def test_exact_hit_synced():
    kind, text = fetch("A", "T", "Alb", 180, get=lambda path, params: SYNCED)
    assert kind == "synced" and text.startswith("[00:01.00]")

def test_search_fallback_prefers_synced():
    def get(path, params):
        return None if path == "/api/get" else [PLAIN, SYNCED]
    kind, _ = fetch("A", "T", "Alb", 180, get=get)
    assert kind == "synced"

def test_none_found():
    assert fetch("A", "T", "Alb", 180, get=lambda *a: None) == (None, None)

def test_plain_fallback():
    def get(path, params):
        return None if path == "/api/get" else [PLAIN]
    assert fetch("A", "T", "Alb", 180, get=get)[0] == "plain"
