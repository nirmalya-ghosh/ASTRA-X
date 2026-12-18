from astrax_engine.detection.candidates import link_candidates


def test_link_candidates_empty():
    assert link_candidates({}) == []


def test_link_candidates_match():
    tracks = link_candidates(
        {0: [dict(x=10, y=10)], 1: [dict(x=12, y=12)]}, max_distance=5
    )
    assert len(tracks) == 1
    assert tracks[0].velocity == (2, 2)
    assert tracks[0].persistence == 2


def test_link_candidates_no_match():
    frames = {0: [dict(x=10, y=10)], 1: [dict(x=100, y=100)]}
    assert not link_candidates(frames, max_distance=5)
    assert len(link_candidates(frames, max_distance=5, min_persistence=1)) == 2
