from tubefab_core.chains import chains_from_segments


def test_hoop_with_branch_splits_at_junction():
    segs = [((0, 0, 0), (0, 0, 10)), ((0, 0, 10), (10, 0, 10)), ((10, 0, 10), (10, 0, 0)),
            ((5, 0, 10), (5, 5, 0))]   # branch starts mid-span: not a node -> separate chain
    ch = chains_from_segments(segs)
    lens = sorted(len(c) for c in ch)
    assert lens == [2, 4]


def test_junction_node_splits():
    segs = [((0, 0, 0), (5, 0, 0)), ((5, 0, 0), (10, 0, 0)), ((5, 0, 0), (5, 5, 0))]
    ch = chains_from_segments(segs)
    assert len(ch) == 3 and all(len(c) == 2 for c in ch)


def test_reversed_segments_and_order():
    segs = [((10, 0, 0), (10, 10, 0)), ((0, 0, 0), (10, 0, 0)), ((0, 10, 0), (10, 10, 0))]
    ch = chains_from_segments(segs)
    assert len(ch) == 1 and len(ch[0]) == 4
    assert {ch[0][0], ch[0][-1]} == {(0, 0, 0), (0, 10, 0)}
