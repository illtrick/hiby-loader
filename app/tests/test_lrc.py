from hibyloader.lrc import parse

def test_synced_basic():
    r = parse("[01:02.34] hello world")
    assert r["synced"] and r["lines"] == [[62.34, "hello world"]]

def test_timestamp_forms():
    r = parse("[0:05] a\n[00:06.1] b\n[00:07.123] c")
    assert r["synced"]
    assert [round(t, 3) for t, _ in r["lines"]] == [5.0, 6.1, 7.123]

def test_multi_stamp_line():
    r = parse("[00:12.00][00:44.00] chorus")
    assert r["lines"] == [[12.0, "chorus"], [44.0, "chorus"]]

def test_metadata_skipped():
    r = parse("[ar:HUNTR/X]\n[ti:Takedown]\n[00:01.00] go")
    assert r["lines"] == [[1.0, "go"]]

def test_plain_text():
    r = parse("just words\nmore words")
    assert not r["synced"] and r["lines"] == [[0, "just words"], [0, "more words"]]

def test_empty():
    r = parse("")
    assert not r["synced"] and r["lines"] == []

def test_crlf_and_sorting():
    r = parse("[00:10.00] second\r\n[00:05.00] first\r\n")
    assert r["lines"] == [[5.0, "first"], [10.0, "second"]]
