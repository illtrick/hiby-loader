import hibyloader

def test_version():
    assert hibyloader.__version__.count(".") == 2
