from hibyloader.fsnames import fs_safe

def test_fs_safe():
    assert fs_safe("What's Up? / Where?") == "What's Up_ _ Where_"
    assert fs_safe("AC/DC") == "AC_DC"
    assert fs_safe('a\\b:c*d?e"f<g>h|i') == "a_b_c_d_e_f_g_h_i"
    assert fs_safe("ends with dot.") == "ends with dot"
    assert fs_safe("  pad  ") == "pad"
    assert fs_safe("...") == "_"          # never empty
    assert fs_safe("") == "_"
