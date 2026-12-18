from hibyloader.norm import normalize, similarity

def test_normalize_cases():
    assert normalize("Golden (from KPop Demon Hunters)") == "golden"
    assert normalize("Beyoncé") == "beyonce"
    assert normalize("Baby Beluga (Remastered 2011)") == "baby beluga"
    assert normalize("Party Hard feat. Someone") == "party hard"
    assert normalize("Takedown [Sped Up] ft. X") == "takedown"
    assert normalize("What's Up?  / Where?") == "what s up where"
    assert normalize("") == ""

def test_similarity():
    assert similarity("Golden", "Golden (Sing-Along)") == 1.0        # parens stripped
    assert similarity("Takedown", "Fakedown") < 0.92
    assert similarity("a", "") == 0.0
    # token containment shortcut: all tokens of shorter in longer -> >= 0.90
    assert similarity("Night Night", "Bluey Night Night Song") >= 0.90
    assert similarity("x", "y") == similarity("y", "x")
