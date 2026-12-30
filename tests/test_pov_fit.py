"""Auto POV geometry solver framing across cabinet resolutions."""

from pathlib import Path

import numpy as np
import pytest

POV_FIT = Path(__file__).resolve().parents[1] / "spike2_vpx" / "pov_fit"


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend(str(POV_FIT))
    import config
    import fit
    import geometry
    import predictor
    return config, fit, geometry, predictor


def configure(monkeypatch, config, long_edge, short_edge):
    for name, value in {
        "SCREEN_W_CM": 70.0, "SCREEN_H_CM": 40.0, "SCREEN_INCLINATION": 6.0,
        "EYE": (0.0, -35.0, 30.0), "RES_LONG": long_edge, "RES_SHORT": short_edge,
        "TOP_MARGIN_PX": round(10 * short_edge / 1080),
        "BOTTOM_OVERSHOOT_PX": round(2 * short_edge / 1080),
    }.items():
        monkeypatch.setattr(config, name, value)


def sample_targets(fit):
    table = fit.P.Table(0.0, 0.0, 952.0, 2115.0)
    targets = fit.Targets()
    targets.top_pts = np.array([
        [476.0, 80.0, 300.0], [300.0, 120.0, 230.0], [650.0, 140.0, 210.0],
        [200.0, 900.0, 120.0], [760.0, 900.0, 120.0],
    ])
    targets.bottom_pts = np.array([
        [476.0, 2115.0, 0.0], [400.0, 2100.0, 8.0], [560.0, 2090.0, 12.0],
    ])
    targets.side_pts = np.array(
        [[0.0, y, 120.0] for y in range(0, 2116, 120)]
        + [[952.0, y, 120.0] for y in range(0, 2116, 120)]
    )
    targets.bottom_mode = "apron"
    targets.side_mode = "rails"
    targets.wall_back_z, targets.wall_front_z = 400.0, 200.0
    targets.caps, targets.bottom_parts, targets.wall_parts = [], [], []
    return table, targets


@pytest.mark.parametrize("long_edge,short_edge", [
    (1920, 1080), (2560, 1440), (3840, 2160), (3440, 1440), (1920, 1200), (1280, 1024),
])
def test_solve_frames_targets_and_fills_screen(monkeypatch, modules, long_edge, short_edge):
    config, fit, _geometry, predictor = modules
    configure(monkeypatch, config, long_edge, short_edge)
    table, targets = sample_targets(fit)
    cab = fit.cabinet()
    view, info = fit.solve(table, cab, targets, {})
    assert all(np.isfinite([view.scale_x, view.scale_y, view.vofs, view.hofs,
                            view.window_top, view.window_bot]))
    top = predictor.project(table, cab, view, targets.top_pts)[:, 1]
    assert top.min() == pytest.approx(config.TOP_MARGIN_PX, abs=0.05)
    assert info["top_v"] == pytest.approx(top.min(), abs=0.05)
    bottom = predictor.project(table, cab, view, targets.bottom_pts)[:, 1]
    assert bottom.max() == pytest.approx(long_edge + config.BOTTOM_OVERSHOOT_PX, abs=0.05)
    sides = predictor.project(table, cab, view, targets.side_pts)
    visible = (sides[:, 1] >= 0) & (sides[:, 1] <= long_edge)
    assert visible.any()
    distance = np.abs(sides[visible, 0] - short_edge / 2).min()
    # width_scale adds about one pixel of overlap at the rim edges.
    assert distance == pytest.approx(short_edge / 2 + 0.5, abs=0.5)


def test_solve_is_consistent_across_same_aspect_resolutions(monkeypatch, modules):
    config, fit, _geometry, _predictor = modules
    views = []
    for long_edge, short_edge in ((1920, 1080), (2560, 1440), (3840, 2160)):
        configure(monkeypatch, config, long_edge, short_edge)
        table, targets = sample_targets(fit)
        view, _ = fit.solve(table, fit.cabinet(), targets, {})
        views.append(view)
    for view in views[1:]:
        assert view.scale_x == pytest.approx(views[0].scale_x, rel=0.005)
        assert view.scale_y == pytest.approx(views[0].scale_y, rel=0.005)
        assert view.window_bot == pytest.approx(views[0].window_bot, abs=0.5)


def test_hull_preserves_screen_extremes(modules):
    _config, fit, _geometry, predictor = modules
    table = fit.P.Table(0.0, 0.0, 952.0, 2115.0)
    cab = fit.P.Cabinet(70.0, 40.0, 6.0, (0.0, -35.0, 30.0), 1920, 1080)
    view = fit.P.View(scale_x=1.1, scale_y=1.05, vofs=2.0, window_top=400.0, window_bot=180.0)
    rng = np.random.default_rng(7)
    points = np.c_[rng.uniform(0, 952, 400), rng.uniform(0, 2115, 400), rng.uniform(0, 450, 400)]
    hull = fit._hull_yz(points)
    assert len(hull) < len(points)
    assert predictor.project(table, cab, view, hull)[:, 1].min() == pytest.approx(
        predictor.project(table, cab, view, points)[:, 1].min(), abs=1e-4)
    assert predictor.project(table, cab, view, hull)[:, 1].max() == pytest.approx(
        predictor.project(table, cab, view, points)[:, 1].max(), abs=1e-4)


def test_triangle_sampling_stays_bounded(modules):
    _config, _fit, geometry, _predictor = modules
    # Long skinny side wall: recursive subdivision used to make hundreds of thousands of points.
    wall = np.array([[[0.0, 0.0, 120.0], [0.0, 2255.0, 120.0], [-42.0, 2255.0, 350.0]],
                     [[0.0, 0.0, 120.0], [-42.0, 2255.0, 350.0], [-42.0, 0.0, 350.0]]])
    points = geometry._sample_triangles(wall)
    assert 100 < len(points) < 20_000
    assert points[:, 1].max() > 2000
    # Huge triangle is capped rather than exploding memory/time.
    giant = np.array([[[0.0, 0.0, 0.0], [50_000.0, 0.0, 0.0], [0.0, 50_000.0, 0.0]]])
    points = geometry._sample_triangles(giant)
    assert 1000 < len(points) < 200_000
