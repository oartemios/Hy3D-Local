"""Unit tests for scripts/bake_maps.py pure logic (no Blender required)."""

import numpy as np
import pytest

import bake_maps as bm


class TestParseArgs:
    def test_defaults(self):
        a = bm.parse_args(["hp.glb", "lp.glb", "out"])
        assert a.res == 1024
        assert a.map_list == ["normal", "ao", "curvature", "orm"]
        assert a.ao_samples == 32
        assert a.margin == 16
        assert not a.denoise

    def test_orm_pulls_in_ao(self):
        # ORM is assembled from the AO channel; asking for orm without ao
        # must still bake AO, in the right position of the pipeline.
        a = bm.parse_args(["hp.glb", "lp.glb", "out", "--maps", "normal,orm"])
        assert a.map_list == ["normal", "ao", "orm"]

    def test_unknown_map_rejected(self):
        with pytest.raises(SystemExit):
            bm.parse_args(["hp.glb", "lp.glb", "out", "--maps", "normal,displacement"])


class TestCageRay:
    def test_scales_with_bbox(self):
        cage, ray = bm.cage_ray_values(0.05, 0.2, 2.0)
        assert cage == pytest.approx(0.1)
        assert ray == pytest.approx(0.4)

    def test_ray_never_below_cage(self):
        cage, ray = bm.cage_ray_values(0.5, 0.1, 1.0)
        assert ray > cage

    def test_degenerate_bbox(self):
        with pytest.raises(ValueError):
            bm.cage_ray_values(0.05, 0.2, 0.0)


class TestPackOrm:
    def test_channel_order(self):
        ao = np.full((4, 4), 0.5, dtype=np.float64)
        orm = bm.pack_orm(ao, roughness=0.7, metalness=0.2)
        assert orm.shape == (4, 4, 3)
        assert orm.dtype == np.float32
        assert np.allclose(orm[..., 0], 0.5)
        assert np.allclose(orm[..., 1], 0.7)
        assert np.allclose(orm[..., 2], 0.2)

    def test_takes_first_channel_of_rgb(self):
        ao = np.zeros((2, 2, 3), dtype=np.float32)
        ao[..., 0] = 0.25
        ao[..., 1] = 0.9  # must be ignored
        orm = bm.pack_orm(ao, 0.5, 0.0)
        assert np.allclose(orm[..., 0], 0.25)

    def test_bad_constants(self):
        with pytest.raises(ValueError):
            bm.pack_orm(np.zeros((2, 2)), 1.5, 0.0)

    def test_bad_shape(self):
        with pytest.raises(ValueError):
            bm.pack_orm(np.zeros(8), 0.5, 0.0)


class TestBuildReport:
    def test_shape_and_totals(self):
        a = bm.parse_args(["hp.glb", "lp.glb", "out"])
        r = bm.build_report(a, {"normal": "out/normal_1024.png",
                                "ao": "out/ao_1024.png"},
                            {"setup": 0.1, "normal": 0.3, "ao": 2.1})
        assert r["maps"] == ["ao", "normal"]
        assert r["total_seconds"] == pytest.approx(2.5)
        assert r["peak_rss_mb"] > 0
        assert r["denoise"] is False

    def test_denoise_flag_reported(self):
        a = bm.parse_args(["hp.glb", "lp.glb", "out", "--denoise"])
        r = bm.build_report(a, {"ao": "x"}, {"ao": 1.0})
        assert r["denoise"] is True
