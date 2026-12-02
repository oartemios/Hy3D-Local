"""Unit tests for scripts/texture_project.py pure logic (no Blender required)."""

import numpy as np
import pytest

import texture_project as tp


class TestBoxBlur:
    def test_constant_field_unchanged(self):
        a = np.full((16, 16), 0.5)
        assert np.allclose(tp.box_blur(a, 4), 0.5, atol=1e-6)

    def test_smooths_gradient_interior(self):
        a = np.tile(np.linspace(0, 1, 32), (32, 1))
        b = tp.box_blur(a, 4)
        assert abs(b[16, 16] - a[16, 16]) < 0.02
        assert b[16, 0] > a[16, 0] and b[16, 31] < a[16, 31]

    def test_radius_zero_identity(self):
        a = np.random.rand(8, 8)
        assert np.array_equal(tp.box_blur(a, 0), a)


class TestDelight:
    def test_removes_shading_gradient(self):
        luma = np.linspace(0.3, 0.9, 64)[:, None]
        rgb = np.repeat(luma[..., None], 3, axis=2)
        rgb[..., 0] *= 2.0
        rgb = np.clip(rgb, 0, 1)
        out = tp.delight(rgb, 64)
        ratio_in = rgb[4, :, 0] / np.maximum(rgb[4, :, 1], 1e-6)
        ratio_out = out[4, :, 0] / np.maximum(out[4, :, 1], 1e-6)
        assert ratio_out.std() <= ratio_in.std() + 1e-6

    def test_flat_image_barely_changed(self):
        rgb = np.full((32, 32, 3), 0.5)
        out = tp.delight(rgb, 32)
        assert np.allclose(out, 0.5, atol=0.02)

    def test_black_border_does_not_crush_object(self):
        # normalized masked blur: black padding must not darken the object
        rgb = np.zeros((128, 128, 3), dtype=np.float64)
        rgb[16:112, 16:112] = np.linspace(0.2, 0.6, 96)[:, None, None]
        out = tp.delight(rgb, 128)
        obj_in = rgb[40:88, 40:88]
        obj_out = out[40:88, 40:88]
        assert obj_out.mean() > obj_in.mean() * 0.9  # not crushed
        assert obj_out.std() < obj_in.std() * 0.5    # shading flattened

    def test_background_pixels_untouched(self):
        rgb = np.zeros((64, 64, 3), dtype=np.float64)
        rgb[32, 32] = 0.9
        out = tp.delight(rgb, 64)
        assert np.allclose(out[0], 0.0)


class TestFaceColorsToVertexColors:
    def test_shared_vertex_averages_adjacent_faces(self):
        faces = np.array([[0, 1, 2], [1, 3, 2]])
        face_col = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
        vc = tp.face_colors_to_vertex_colors(face_col, faces, 4)
        assert vc.dtype == np.float32
        assert np.allclose(vc[0], [1, 0, 0])       # only face 0 touches v0
        assert np.allclose(vc[1], [0.5, 0.5, 0])   # both faces touch v1
        assert np.allclose(vc[2], [0.5, 0.5, 0])
        assert np.allclose(vc[3], [0, 1, 0])

    def test_isolated_vertex_keeps_its_color(self):
        faces = np.array([[0, 1, 2]])
        vc = tp.face_colors_to_vertex_colors(np.array([[0.2, 0.4, 0.6]]), faces, 5)
        assert np.allclose(vc[0], [0.2, 0.4, 0.6])
        assert np.allclose(vc[4], 0)  # unused vertex: zero, no div-by-zero

    def test_output_range(self):
        faces = np.array([[0, 1, 2], [0, 1, 2]])
        vc = tp.face_colors_to_vertex_colors(np.full((2, 3), 0.7), faces, 3)
        assert vc.min() >= 0 and vc.max() <= 1


class TestParseArgs:
    def test_defaults(self):
        a = tp.parse_args(["hp.glb", "lp.glb", "r.png", "out", "30"])
        assert a.res == 1024 and a.unwrap == "seams" and a.margin == 16
        assert not a.delight and a.azimuth == 30.0

    def test_lp_optional(self):
        a = tp.parse_args(["hp.glb", "r.png", "out", "30"])
        assert a.lp is None and a.ref == "r.png" and a.out == "out"

    def test_all_flags(self):
        a = tp.parse_args(["hp.glb", "lp.glb", "r.png", "out", "30", "--delight",
                           "--unwrap", "none", "--normal-map", "n.png",
                           "--cage-scale", "0.08"])
        assert a.delight and a.unwrap == "none" and a.normal_map == "n.png"
        assert a.cage_scale == 0.08
