import sys
from pathlib import Path

import numpy as np
import pytest

etabs_api_path = Path(__file__).parent.parent / 'src' / 'etabs_api'
sys.path.insert(0, str(etabs_api_path))

import frame_obj_funcs as fof

pytestmark = pytest.mark.unit


def test_get_beam_continuity():
    # first
    col_dim = [50, 50, 300]
    beams_in_axis_plus_dimensions = [(40, 50, 964)] 
    beams_in_axis_minus_dimensions = [] 
    ret = fof.get_beam_continuity(
        beams_in_axis_plus_dimensions,
        beams_in_axis_minus_dimensions,
        col_dim,
        axis=2,
        )
    assert not ret
    beams_in_axis_plus_dimensions = [(40, 50, 964)]
    beams_in_axis_minus_dimensions = [(40, 50, 964)]
    ret = fof.get_beam_continuity(
        beams_in_axis_plus_dimensions,
        beams_in_axis_minus_dimensions,
        col_dim,
        axis=3,
        )
    assert ret
    # Second
    col_dim = [70, 80, 300]
    beams_in_axis_plus_dimensions = [(60, 80, 456)] 
    beams_in_axis_minus_dimensions = [(60, 80, 926)] 
    ret = fof.get_beam_continuity(
        beams_in_axis_plus_dimensions,
        beams_in_axis_minus_dimensions,
        col_dim,
        axis=2,
        )
    assert ret
    beams_in_axis_plus_dimensions = [(60, 80, 568)]
    beams_in_axis_minus_dimensions = [(60, 80, 95)]
    ret = fof.get_beam_continuity(
        beams_in_axis_plus_dimensions,
        beams_in_axis_minus_dimensions,
        col_dim,
        axis=3,
        )
    assert not ret
    # Third
    col_dim = [50, 50, 300]
    beams_in_axis_plus_dimensions = [(50, 70, 926)] 
    beams_in_axis_minus_dimensions = [] 
    ret = fof.get_beam_continuity(
        beams_in_axis_plus_dimensions,
        beams_in_axis_minus_dimensions,
        col_dim,
        axis=2,
        )
    assert not ret
    beams_in_axis_plus_dimensions = [(40, 50, 582)]
    beams_in_axis_minus_dimensions = []
    ret = fof.get_beam_continuity(
        beams_in_axis_plus_dimensions,
        beams_in_axis_minus_dimensions,
        col_dim,
        axis=3,
        )
    assert not ret

def test_get_column_continuity():
    # first
    bot_col_dim = [50, 50, 300]
    top_col_dim = [40, 40, 300]
    axis_2, axis_3 = fof.get_column_continuity(
        bot_col_dim,
        top_col_dim,
        )
    assert axis_2
    assert axis_3
    # Second
    bot_col_dim = [70, 80, 300]
    top_col_dim = [70, 80, 70]
    axis_2, axis_3 = fof.get_column_continuity(
        bot_col_dim,
        top_col_dim,
        )
    assert axis_2
    assert not axis_3

def test_get_joint_shear_vu_due_to_beams_mn_or_mpr():
    axis_plus_as_top = 2000
    axis_plus_as_bot = 2000
    axis_minus_as_top = 2500
    axis_minus_as_bot = 2000
    ductility = 'Intermediate'
    fy = 400
    vu1 = fof.get_joint_shear_vu_due_to_beams_mn_or_mpr(axis_plus_as_top, axis_plus_as_bot, axis_minus_as_top, axis_minus_as_bot, ductility, fy)
    assert vu1 == (2000 + 2500) * 400
    ductility = 'high'
    vu1 = fof.get_joint_shear_vu_due_to_beams_mn_or_mpr(axis_plus_as_top, axis_plus_as_bot, axis_minus_as_top, axis_minus_as_bot, ductility, fy)
    np.testing.assert_allclose(vu1, (2000 + 2500) * 1.25 * 400, atol=.01)

def test_get_beam_section_mpr():
    ass = [5.9, 18.1, 9.1, 23.8]
    widths = [25, 25, 30, 30]
    mprs = [950871, 2393806, 1429014, 3049363]
    fy = 4000
    d = 35
    fc = 250
    ductility = 'High'
    for as_, mpr, width in zip(ass, mprs, widths):
        ret = fof.get_beam_section_mpr(as_, d, fy, fc, width, ductility)
        np.testing.assert_allclose(ret, mpr, atol=10000)

def test_get_vu_column_due_to_beams_mn_or_mpr():
    axis_plus_mn_top = 1429014
    axis_plus_mn_bot = 3049363
    axis_minus_mn_top = 950871
    axis_minus_mn_bot = 2393806
    h_column_bot = 300
    h_column_top = 300
    ret = fof.get_vu_column_due_to_beams_mn_or_mpr(
        axis_plus_mn_top, axis_plus_mn_bot, axis_minus_mn_top, axis_minus_mn_bot,
        h_column_bot, h_column_top, moment_mode="max",
    )
    # max(Mn1, Mn2) / (L1 + L2) — no factor of two (Mohaseb2000 / 352R Fig. 15)
    np.testing.assert_allclose(ret, 4000234 / 600, atol=1)

    summed = fof.get_vu_column_due_to_beams_mn_or_mpr(
        axis_plus_mn_top, axis_plus_mn_bot, axis_minus_mn_top, axis_minus_mn_bot,
        h_column_bot, h_column_top,
    )
    np.testing.assert_allclose(summed, (3822820 + 4000234) / 600, atol=1)

def test_get_vu_column_uses_both_moments_over_the_total_column_length():
    # Mohaseb2000: V_col = (Mn1 + Mn2) / (L1 + L2), no factor of two.
    moments = (1429014, 3049363, 950871, 2393806)
    mn1 = moments[0] + moments[3]
    mn2 = moments[1] + moments[2]

    got = fof.get_vu_column_due_to_beams_mn_or_mpr(*moments, 3000, 3000)
    np.testing.assert_allclose(got, (mn1 + mn2) / 6000, rtol=1e-9)

    # Roof joint: L1 = 0, so the same expression reduces to M / L2.
    roof = fof.get_vu_column_due_to_beams_mn_or_mpr(*moments, 3000, 0)
    np.testing.assert_allclose(roof, (mn1 + mn2) / 3000, rtol=1e-9)


def test_get_vu_column_max_mode_takes_the_governing_direction():
    moments = (1429014, 3049363, 950871, 2393806)
    mn1 = moments[0] + moments[3]
    mn2 = moments[1] + moments[2]

    got = fof.get_vu_column_due_to_beams_mn_or_mpr(
        *moments, 3000, 3000, moment_mode="max"
    )
    np.testing.assert_allclose(got, max(mn1, mn2) / 6000, rtol=1e-9)

    with pytest.raises(ValueError, match="moment_mode"):
        fof.get_vu_column_due_to_beams_mn_or_mpr(*moments, 3000, 3000, moment_mode="gi")

def test_roof_joint_is_not_a_continuous_column():
    inp = dict(
        fc=25.0, fy=400.0,
        b_col=500.0, h_col=500.0, confinement_column_width=500.0,
        h_col_top=3000.0, h_col_bottom=3000.0,
        b_beam_plus=300.0, h_beam_plus=500.0,
        d_beam_plus_top=440.0, d_beam_plus_bot=440.0,
        as_beam_plus_top=1500.0, as_beam_plus_bot=800.0,
        l_beam_plus=5000.0,
        b_beam_minus=300.0, h_beam_minus=500.0,
        d_beam_minus_top=440.0, d_beam_minus_bot=440.0,
        as_beam_minus_top=1500.0, as_beam_minus_bot=800.0,
        l_beam_minus=5000.0,
        transverse_beam_widths_face1=[400.0],
        transverse_beam_widths_face2=[400.0],
        beam_continuous_override=True,
    )
    interior = fof.joint_shear_check(fof.JointShearInputs(**inp))
    roof = fof.joint_shear_check(
        fof.JointShearInputs(
            **{**inp, "h_col_top": 0.0, "column_above_exists": False}
        )
    )

    assert interior.column_continuous is True
    assert interior.alpha == pytest.approx(1.7)
    assert roof.column_above_exists is False
    assert roof.column_continuous is False
    # Confined + continuous beams, column not continuous → α = 1.2
    assert roof.alpha == pytest.approx(1.2)
    # V_col = (Mn1 + Mn2)/L with no factor of two: the roof joint only has the
    # column below, so its denominator is halved → twice the interior V_col.
    assert roof.v_col == pytest.approx(2 * interior.v_col)


def test_confinement_uses_the_loading_direction_dimension():
    # Transverse beams brace the faces normal to the perpendicular axis, whose
    # width is the column dimension along the loading direction.
    assert fof.get_joint_confinement([600.0], [600.0], column_width=800.0, confinement_ratio=0.75) is True
    assert fof.get_joint_confinement([500.0], [500.0], column_width=800.0, confinement_ratio=0.75) is False
    assert fof.get_joint_confinement([300.0], [300.0], column_width=400.0, confinement_ratio=0.75) is True

def test_get_max_allowed_rebar_distance_due_to_crack_control():
    transver_rebar_sizes=(10,10,10,10,12,12)
    all_fy = (400,400,400,400,420,420)
    cover = 40
    allows = (274, 274, 274, 274, 250, 250)

    for transver_rebar_size, fy, allow in zip(
        transver_rebar_sizes, all_fy, allows
    ):
        ret = fof.get_max_allowed_rebar_distance_due_to_crack_control(
            transver_rebar_size=transver_rebar_size,
            fy=fy,
            cover=cover,
        )
        np.testing.assert_allclose(ret, allow, atol=1)

def test_get_rebar_distance_in_section_width():
    widths=(500,500,400,400,900,900)
    transver_rebar_sizes=(10,10,10,10,12,12)
    cover = 40
    all_rebar_size = (12,12,16,26,25,25)
    all_number_of_rebars = (3,2,2,2,4,5)
    dists = (194, 388, 284, 274, 257, 192.75)
    for beam_width, transver_rebar_size, rebar_size, number_of_rebars, dist in zip(
        widths, transver_rebar_sizes, all_rebar_size, all_number_of_rebars, dists
    ):
        ret = fof.get_rebar_distance_in_section_width(
            section_width=beam_width,
            transver_rebar_size=transver_rebar_size,
            cover=cover,
            rebar_size=rebar_size,
            number_of_rebars=number_of_rebars,
        )
        np.testing.assert_allclose(ret, dist, atol=1)

def test_check_max_allowed_rebar_distance_due_to_crack_control():
    beam_widths=(500,500,400,400,900,900)
    transver_rebar_sizes=(10,10,10,10,12,12)
    all_fy = (400,400,400,400,420,420)
    cover = 40
    all_rebar_size = (12,12,16,26,25,25)
    all_number_of_rebars = (3,2,2,2,4,5)
    results = (True, False, False, False, False, True)
    dists = (194, 388, 284, 274, 257, 192.75)
    allows = (274, 274, 274, 274, 250, 250)

    for beam_width, transver_rebar_size, fy, rebar_size, number_of_rebars, result, dist, allow in zip(
        beam_widths, transver_rebar_sizes, all_fy, all_rebar_size, all_number_of_rebars, results, dists, allows
    ):
        ret = fof.check_max_allowed_rebar_distance_due_to_crack_control(
            beam_width=beam_width,
            transver_rebar_size=transver_rebar_size,
            fy=fy,
            cover=cover,
            rebar_size=rebar_size,
            number_of_rebars=number_of_rebars,
        )
        # print(f"{beam_width=}, {fy=}, {number_of_rebars=}, {rebar_size=}, {ret}, {dist=}, {allow=}")
        np.testing.assert_allclose(ret[1], dist, atol=1)
        np.testing.assert_allclose(ret[2], allow, atol=1)
        assert ret[0] == result

def test_control_mn_end_in_beam():
    as_tops = (1700, 2500, 1800, 2500)
    as_bots = (1600, 2000, 1900, 3000)
    ds = (440, 440, 540, 540)
    fy = 400
    fc = 30
    section_width = 400
    mns = ((276465333.3, 261461333.3), (390833333.3, 320533333.3), (363312000.0, 382001333.3), (490833333.3, 577200000))
    ductility = "high"
    for d, mn, as_top, as_bot in zip(ds, mns, as_tops, as_bots):
        ret, mn_top, mn_bot = fof.control_mn_end_in_beam(
            as_top=as_top,
            as_bot=as_bot,
            fy=fy,
            fc=fc,
            section_width=section_width,
            d_top=d,
            ductility=ductility,
        )
        assert ret
        np.testing.assert_allclose(mn_top, mn[0], atol=1000)
        np.testing.assert_allclose(mn_bot, mn[1], atol=1000)

def test_get_b_joint_shear_of_column():
    column_len_in_direction_of_investigate = 600
    column_len_perpendicular_of_investigate = 400
    beams_width = [200, 300]
    beams_c = [100, 50]
    b = fof.get_b_joint_shear_of_column(
        column_len_in_direction_of_investigate=column_len_in_direction_of_investigate,
        column_len_perpendicular_of_investigate=column_len_perpendicular_of_investigate,
        beams_width=beams_width,
        beams_c=beams_c,
    )
    np.testing.assert_allclose(b, 400, atol=.01)
    beams_c = [0, 0]
    b = fof.get_b_joint_shear_of_column(
        column_len_in_direction_of_investigate=column_len_in_direction_of_investigate,
        column_len_perpendicular_of_investigate=column_len_perpendicular_of_investigate,
        beams_width=beams_width,
        beams_c=beams_c,
    )
    np.testing.assert_allclose(b, 250, atol=.01)


# ---------------------------------------------------------------------------
# Tests for joint shear check (ACI 318-19 §18.8)
# ---------------------------------------------------------------------------

def test_get_joint_confinement():
    b_col_perp = 500  # mm
    min_w = 0.75 * b_col_perp  # 375 mm

    # Both faces confined
    assert fof.get_joint_confinement([400], [380], b_col_perp) is True

    # One face below threshold → not confined
    assert fof.get_joint_confinement([400], [370], b_col_perp) is False

    # Both faces below threshold
    assert fof.get_joint_confinement([300], [300], b_col_perp) is False

    # No beams on one face
    assert fof.get_joint_confinement([400], [], b_col_perp) is False
    assert fof.get_joint_confinement([], [], b_col_perp) is False

    # Multiple beams on a face – at least one qualifying is enough
    assert fof.get_joint_confinement([200, 400], [375], b_col_perp) is True
    assert fof.get_joint_confinement([200, 300], [375], b_col_perp) is False

    # Custom confinement_ratio
    assert fof.get_joint_confinement([600], [600], b_col_perp, confinement_ratio=0.5) is True
    assert fof.get_joint_confinement([200], [200], b_col_perp, confinement_ratio=0.5) is False


def test_joint_shear_check_intermediate_not_confined():
    """
    Reference: screenshot example (kgf/cm² converted to SI).
    fc=300 kgf/cm²≈29.4 MPa, fy=4000 kgf/cm²≈392 MPa
    b_col=h_col=500mm, b_beam=450mm, d=385mm
    As_top=As_bot=1400 mm² both beams
    Column continuous, Beam continuous, Not confined → α=1.2, φ=0.75
    """
    inp = fof.JointShearInputs(
        ductility='intermediate',
        fc=29.4, fy=392.0,
        b_col=500, h_col=500, confinement_column_width=500,
        h_col_top=3700, h_col_bottom=3700,
        b_beam_plus=450, h_beam_plus=450,
        d_beam_plus_top=385, d_beam_plus_bot=385,
        as_beam_plus_top=1400, as_beam_plus_bot=1400,
        l_beam_plus=5000,
        b_beam_minus=450, h_beam_minus=450,
        d_beam_minus_top=385, d_beam_minus_bot=385,
        as_beam_minus_top=1400, as_beam_minus_bot=1400,
        l_beam_minus=5000,
        transverse_beam_widths_face1=[],
        transverse_beam_widths_face2=[],
        column_continuous_override=True,
        beam_continuous_override=True,
        confined_override=False,
    )
    r = fof.joint_shear_check(inp)

    assert r.column_continuous is True
    assert r.beam_continuous is True
    assert r.confined is False
    np.testing.assert_allclose(r.alpha, 1.2)
    np.testing.assert_allclose(r.phi, 0.75)

    # A_j: b_e = min(450+500, 450+2*25, 500) = min(950, 500, 500) = 500
    np.testing.assert_allclose(r.b_e, 500.0, atol=0.1)
    np.testing.assert_allclose(r.a_j, 500.0 * 500.0, atol=1.0)

    # Mn (intermediate → phi=1.0 in mpr):  ρ=1400/(450*385), Mn=As*fy*d*(1-0.59*ρ*fy/fc)
    rho = 1400 / (450 * 385)
    mn_expected = 1400 * 392 * 385 * (1 - 0.59 * rho * 392 / 29.4)
    np.testing.assert_allclose(r.mn_plus_top, mn_expected, rtol=1e-5)
    np.testing.assert_allclose(r.mn_minus_bot, mn_expected, rtol=1e-5)

    # T1 = (As_plus_top + As_minus_bot) * fy = (1400+1400)*392
    np.testing.assert_allclose(r.t1, 2 * 1400 * 392, rtol=1e-5)
    np.testing.assert_allclose(r.t1, r.t2, rtol=1e-5)  # symmetric

    # V_col = max(Mn1, Mn2) / L_avg  where Mn1=Mn2=2*mn_expected, L_avg=3700
    np.testing.assert_allclose(r.v_col, 2 * mn_expected / 3700, rtol=1e-4)

    v_u_expected = r.t1 - r.v_col
    np.testing.assert_allclose(r.v_u, v_u_expected, rtol=1e-5)

    # V_n = 1.2 * 1.0 * sqrt(29.4) * 250000
    v_n_expected = 1.2 * 1.0 * np.sqrt(29.4) * 250000
    np.testing.assert_allclose(r.v_n, v_n_expected, rtol=1e-4)

    ratio_expected = v_u_expected / (0.75 * v_n_expected)
    np.testing.assert_allclose(r.ratio, ratio_expected, rtol=1e-4)
    assert r.passed == (ratio_expected <= 1.0)


def test_joint_shear_check_high_confined():
    """
    Special Moment Frame (high ductility), confined joint.
    Col continuous, beams continuous → α=1.7, φ=0.85, phi_mpr=1.25
    """
    inp = fof.JointShearInputs(
        ductility='high',
        fc=35.0, fy=420.0,
        b_col=600, h_col=600, confinement_column_width=600,
        h_col_top=3200, h_col_bottom=3200,
        b_beam_plus=350, h_beam_plus=600,
        d_beam_plus_top=535, d_beam_plus_bot=535,
        as_beam_plus_top=2000, as_beam_plus_bot=1000,
        l_beam_plus=6000,
        b_beam_minus=350, h_beam_minus=600,
        d_beam_minus_top=535, d_beam_minus_bot=535,
        as_beam_minus_top=2000, as_beam_minus_bot=1000,
        l_beam_minus=6000,
        transverse_beam_widths_face1=[460],   # ≥ 0.75*600=450 → confined
        transverse_beam_widths_face2=[480],
        column_continuous_override=True,
        beam_continuous_override=True,
    )
    r = fof.joint_shear_check(inp)

    assert r.confined is True
    np.testing.assert_allclose(r.alpha, 1.7)
    np.testing.assert_allclose(r.phi, 0.85)

    # b_e: b_beam_avg=350, x=(600-350)/2=125
    # candidates: 350+600=950, 350+2*125=600, 600 → min=600
    np.testing.assert_allclose(r.b_e, 600.0, atol=0.1)
    np.testing.assert_allclose(r.a_j, 600.0 * 600.0, atol=1.0)

    # Mpr (high): phi=1.25
    phi_m = 1.25
    rho_top = 2000 / (350 * 535)
    mpr_top = 2000 * phi_m * 420 * 535 * (1 - 0.59 * rho_top * phi_m * 420 / 35)
    np.testing.assert_allclose(r.mn_plus_top, mpr_top, rtol=1e-5)

    # T1 = max(As_top+As_bot, As_bot+As_top)*1.25*fy = (2000+1000)*1.25*420
    np.testing.assert_allclose(r.t1, (2000 + 1000) * 1.25 * 420, rtol=1e-5)

    v_n_expected = 1.7 * 1.0 * np.sqrt(35) * (600 * 600)
    np.testing.assert_allclose(r.v_n, v_n_expected, rtol=1e-4)
    np.testing.assert_allclose(r.phi_v_n, 0.85 * v_n_expected, rtol=1e-4)

    ratio_expected = r.v_u / r.phi_v_n
    np.testing.assert_allclose(r.ratio, ratio_expected, rtol=1e-5)
    assert r.passed == (ratio_expected <= 1.0)


def test_joint_shear_check_uses_beam_specific_fy():
    inp = fof.JointShearInputs(
        ductility="intermediate",
        fc=30.0, fy=400.0,
        fy_beam_plus=500.0, fy_beam_minus=420.0,
        b_col=500.0, h_col=500.0, confinement_column_width=500.0,
        h_col_top=3000.0, h_col_bottom=3000.0,
        b_beam_plus=300.0, h_beam_plus=500.0,
        d_beam_plus_top=450.0, d_beam_plus_bot=450.0,
        as_beam_plus_top=1000.0, as_beam_plus_bot=600.0,
        l_beam_plus=5000.0,
        b_beam_minus=300.0, h_beam_minus=500.0,
        d_beam_minus_top=450.0, d_beam_minus_bot=450.0,
        as_beam_minus_top=800.0, as_beam_minus_bot=1200.0,
        l_beam_minus=5000.0,
        transverse_beam_widths_face1=[],
        transverse_beam_widths_face2=[],
        column_continuous_override=True,
        beam_continuous_override=True,
        confined_override=False,
    )

    result = fof.joint_shear_check(inp)

    np.testing.assert_allclose(result.t1, 1000.0 * 500.0 + 1200.0 * 420.0)
    np.testing.assert_allclose(result.t2, 1000.0 * 500.0 + 1200.0 * 420.0)


def test_joint_shear_check_alpha_table_override():
    """User supplies a custom alpha table; result must use the overridden values."""
    inp = fof.JointShearInputs(
        ductility='intermediate',
        fc=30.0, fy=400.0,
        b_col=500, h_col=500, confinement_column_width=500,
        h_col_top=3000, h_col_bottom=3000,
        b_beam_plus=300, h_beam_plus=500,
        d_beam_plus_top=440, d_beam_plus_bot=440,
        as_beam_plus_top=1500, as_beam_plus_bot=800,
        l_beam_plus=5000,
        b_beam_minus=300, h_beam_minus=500,
        d_beam_minus_top=440, d_beam_minus_bot=440,
        as_beam_minus_top=1500, as_beam_minus_bot=800,
        l_beam_minus=5000,
        transverse_beam_widths_face1=[],
        transverse_beam_widths_face2=[],
        column_continuous_override=True,
        beam_continuous_override=True,
        confined_override=False,
    )
    # Default run: α should be 1.2 for (True, True, False)
    r_default = fof.joint_shear_check(inp)
    np.testing.assert_allclose(r_default.alpha, 1.2)

    # Override: change that entry to 0.9
    custom_table = dict(fof.DEFAULT_ALPHA_TABLE)
    custom_table[(True, True, False)] = 0.9
    r_custom = fof.joint_shear_check(inp, alpha_table=custom_table)
    np.testing.assert_allclose(r_custom.alpha, 0.9)

    # V_n must scale directly with alpha
    np.testing.assert_allclose(
        r_custom.v_n / r_default.v_n,
        0.9 / 1.2,
        rtol=1e-5,
    )


def test_joint_shear_check_continuity_auto():
    """
    Verify automatic continuity computation (no overrides).
    Column top height < column depth  →  column not continuous.
    Beam span too short for opposite beam depth  →  beams not continuous.
    """
    inp = fof.JointShearInputs(
        ductility='intermediate',
        fc=25.0, fy=400.0,
        b_col=500, h_col=500, confinement_column_width=500,
        h_col_top=400,   # < h_col=500 → column NOT continuous
        h_col_bottom=3000,
        b_beam_plus=300, h_beam_plus=600,
        d_beam_plus_top=530, d_beam_plus_bot=530,
        as_beam_plus_top=1200, as_beam_plus_bot=600,
        l_beam_plus=550,   # 550 - 250 = 300 < h_beam_minus=600 → NOT continuous
        b_beam_minus=300, h_beam_minus=600,
        d_beam_minus_top=530, d_beam_minus_bot=530,
        as_beam_minus_top=1200, as_beam_minus_bot=600,
        l_beam_minus=550,
        transverse_beam_widths_face1=[],
        transverse_beam_widths_face2=[],
    )
    r = fof.joint_shear_check(inp)

    assert r.column_continuous is False
    assert r.beam_continuous is False
    assert r.confined is False
    # (False, False, False) → α = 0.7
    np.testing.assert_allclose(r.alpha, 0.7)
