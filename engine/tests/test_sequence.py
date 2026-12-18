from types import SimpleNamespace as Row
from astrax_engine.analysis.sequence import select_tracks


def test_stationary_gap_and_mixed():
    frames = [Row(id=i, date_obs=None) for i in range(5)]

    def point(i, x):
        return Row(frame_id=i, x_centroid=x, y_centroid=1, ra=None, metadata_json={})

    rows = (
        [point(i, 90) for i in range(5)]
        + [point(i, i * 3) for i in (0, 1, 4)]
        + [point(10, 10)]
    )
    result = select_tracks(frames, rows, 3, 2)
    assert [r.frame_id for r in result] == [10, 0, 1, 4]
    assert result[-1].motion_speed == 3 and result[-1].persistence_score == 0.6
    assert len(select_tracks(frames, rows, 4, 2)) == 1
