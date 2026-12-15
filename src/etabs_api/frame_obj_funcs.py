from typing import Union, Optional
from dataclasses import dataclass, field
import math


# ---------------------------------------------------------------------------
# ACI 318-19 Table 18.8.4.3 — alpha coefficients for joint shear strength
#
# Key: (column_continuous: bool, beam_continuous: bool, confined: bool)
# Value: alpha coefficient
#
# This dict can be serialised to JSON and reloaded by a GUI so the user can
# edit the values once and persist them (e.g. json.dump / json.load).
# ---------------------------------------------------------------------------
DEFAULT_ALPHA_TABLE: dict = {
    (True,  True,  True ): 1.7,   # Continuous col + Continuous beams + Confined
    (True,  True,  False): 1.2,   # Continuous col + Continuous beams + Not confined
    (False, True,  True ): 1.2,   # Other col      + Continuous beams + Confined
    (False, True,  False): 1.0,   # Other col      + Continuous beams + Not confined
    (True,  False, True ): 0.7,   # Continuous col + Other beams      + Confined
    (True,  False, False): 0.7,   # Continuous col + Other beams      + Not confined
    (False, False, True ): 0.7,   # Other col      + Other beams      + Confined
    (False, False, False): 0.7,   # Other col      + Other beams      + Not confined
}

# Strength-reduction factor φ per ACI 318-19 Section 21.2.4.3
PHI_JOINT_SHEAR: dict = {
    "intermediate": 0.75,
    "high": 0.85,   # Special Moment Frame
}


# ---------------------------------------------------------------------------
# Input / Output dataclasses
# ---------------------------------------------------------------------------

@dataclass
class JointShearInputs:
    """
    All inputs required for a single-direction joint shear check
    (ACI 318-19 Chapter 18 / ACI 352R).

    Units
    -----
    Lengths / dimensions : mm
    Areas               : mm²
    Stresses (fc, fy)   : MPa  (= N/mm²)
    """
    # --- Frame type --------------------------------------------------------
    ductility: str = "intermediate"
    """'intermediate' → IMF (φ=0.75, Mn);  'high' → SMF (φ=0.85, Mpr×1.25)"""

    # --- Materials ---------------------------------------------------------
    fc: float = 25.0    # MPa – concrete compressive strength
    fy: float = 400.0   # MPa – longitudinal rebar yield strength
    fy_beam_plus: Optional[float] = None
    fy_beam_minus: Optional[float] = None
    lambda_: float = 1.0  # 1.0 for normal-weight concrete

    # --- Column cross-section (in the loading direction) -------------------
    b_col: float = 500.0   # mm – column width  (perpendicular to loading)
    h_col: float = 500.0   # mm – column depth  (in loading direction) = joint depth h
    confinement_column_width: float = 500.0
    """mm – column dimension *along the loading direction* (= h_col).  The
    transverse beams brace the faces normal to the perpendicular axis, whose
    width is this dimension, so confinement compares their widths with
    0.75 × this value (ACI 318-19 §18.8.4.1 / 352R)."""

    # --- Column clear heights ----------------------------------------------
    # Lengths of the columns meeting the joint, as used for continuity and for
    # V_col = (Mn1 + Mn2) / (h_col_top + h_col_bottom).  Mohaseb2000 divides by
    # the full (node-to-node) column length; h_col_top is 0 at a roof joint.
    h_col_top: float = 3000.0    # mm – length of the column above the joint (0 if none)
    h_col_bottom: float = 3000.0  # mm – length of the column below the joint
    column_above_exists: bool = True
    """False at a roof/top joint, where no column continues above the joint."""
    v_col_moment_mode: str = "sum"
    """Numerator of V_col: ``"sum"`` (Mohaseb2000: Mn1 + Mn2 — the project's
    reference for verification) or ``"max"`` (only the governing loading
    direction, which gives a larger V_u)."""

    # --- Beam in + direction (right / above) --------------------------------
    b_beam_plus: float = 300.0   # mm
    h_beam_plus: float = 500.0   # mm – total depth
    d_beam_plus_top: float = 440.0  # mm – effective depth for top steel
    d_beam_plus_bot: float = 440.0  # mm – effective depth for bottom steel
    as_beam_plus_top: float = 1500.0  # mm²
    as_beam_plus_bot: float = 800.0   # mm²
    l_beam_plus: float = 5000.0   # mm – beam clear span (for continuity check)

    # --- Beam in − direction (left / below) ---------------------------------
    b_beam_minus: float = 300.0
    h_beam_minus: float = 500.0
    d_beam_minus_top: float = 440.0
    d_beam_minus_bot: float = 440.0
    as_beam_minus_top: float = 1500.0
    as_beam_minus_bot: float = 800.0
    l_beam_minus: float = 5000.0  # mm – beam clear span (for continuity check)

    # --- Transverse beams for confinement check ----------------------------
    # Provide the widths of beams framing into the joint in the direction
    # *perpendicular* to the one being investigated.
    # ACI 318-19 §18.8.4.1: joint is confined if transverse beams on all four
    # faces each have width ≥ 3/4 × column width in that direction.
    # Supply [] if there are no transverse beams on that face.
    transverse_beam_widths_face1: list = field(default_factory=list)  # e.g. [300.0]
    transverse_beam_widths_face2: list = field(default_factory=list)  # opposite face

    # --- Override flags (None → computed automatically) --------------------
    column_continuous_override: Optional[bool] = None
    beam_continuous_override: Optional[bool] = None
    confined_override: Optional[bool] = None

    # --- User-editable alpha table (None → use DEFAULT_ALPHA_TABLE) --------
    alpha_table: Optional[dict] = None


@dataclass
class JointShearResult:
    """
    Full output of joint_shear_check().   All forces in N, moments in N·mm,
    areas in mm², stresses in MPa.  Helper properties return kN / kN·m.
    """
    # --- Geometry ----------------------------------------------------------
    b_e: float = 0.0     # mm – effective joint width
    a_j: float = 0.0     # mm² – effective joint area

    # --- Status flags ------------------------------------------------------
    column_above_exists: bool = True
    column_continuous: bool = False
    beam_continuous: bool = False
    confined: bool = False
    alpha: float = 0.0
    phi: float = 0.75
    ductility: str = "intermediate"

    # --- Beam moments ------------------------------------------------------
    mn_plus_top: float = 0.0   # N·mm
    mn_plus_bot: float = 0.0
    mn_minus_top: float = 0.0
    mn_minus_bot: float = 0.0

    # --- Shear forces (N) --------------------------------------------------
    t1: float = 0.0       # N – tension couple 1
    t2: float = 0.0       # N – tension couple 2
    v_col: float = 0.0    # N – column shear
    v_u: float = 0.0      # N – design joint shear
    v_n: float = 0.0      # N – nominal joint shear capacity
    phi_v_n: float = 0.0  # N – design joint shear capacity

    # --- Result ------------------------------------------------------------
    ratio: float = 0.0
    passed: bool = False

    # --- kN convenience properties -----------------------------------------
    @property
    def t1_kn(self): return self.t1 / 1000
    @property
    def t2_kn(self): return self.t2 / 1000
    @property
    def v_col_kn(self): return self.v_col / 1000
    @property
    def v_u_kn(self): return self.v_u / 1000
    @property
    def v_n_kn(self): return self.v_n / 1000
    @property
    def phi_v_n_kn(self): return self.phi_v_n / 1000

    def summary(self) -> str:
        lines = [
            "=" * 62,
            "  ACI 318-19 §18.8  —  Joint Shear Check Summary",
            "=" * 62,
            f"  Ductility level           : {self.ductility.capitalize()}",
            f"  Column above joint        : {self.column_above_exists}",
            f"  Column continuous         : {self.column_continuous}",
            f"  Beam continuous           : {self.beam_continuous}",
            f"  Confined                  : {self.confined}",
            "-" * 62,
            f"  Effective width  b_e      : {self.b_e:.1f} mm",
            f"  Effective area   A_j      : {self.a_j:.0f} mm²",
            f"  Alpha  (Table 18.8.4.3)  : {self.alpha}",
            f"  φ                         : {self.phi}",
            "-" * 62,
            f"  Mn+ top   (beam +, top)  : {self.mn_plus_top/1e6:.2f} kN·m",
            f"  Mn+ bot   (beam +, bot)  : {self.mn_plus_bot/1e6:.2f} kN·m",
            f"  Mn- top   (beam -, top)  : {self.mn_minus_top/1e6:.2f} kN·m",
            f"  Mn- bot   (beam -, bot)  : {self.mn_minus_bot/1e6:.2f} kN·m",
            "-" * 62,
            f"  T1   (tension couple 1)  : {self.t1_kn:.2f} kN",
            f"  T2   (tension couple 2)  : {self.t2_kn:.2f} kN",
            f"  V_col (column shear)     : {self.v_col_kn:.2f} kN",
            f"  V_u   (joint shear)      : {self.v_u_kn:.2f} kN",
            "-" * 62,
            f"  V_n   (nominal capacity) : {self.v_n_kn:.2f} kN",
            f"  φV_n  (design capacity)  : {self.phi_v_n_kn:.2f} kN",
            f"  Ratio = V_u / φV_n       : {self.ratio:.3f}",
            f"  Status                   : {'✓ PASSED' if self.passed else '✗ FAILED'}",
            "=" * 62,
        ]
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Helper: confinement check
# ---------------------------------------------------------------------------

def get_joint_confinement(
    transverse_beam_widths_face1: list,
    transverse_beam_widths_face2: list,
    column_width: float,
    confinement_ratio: float = 0.75,
) -> bool:
    """
    Return True if the joint is "confined" in the perpendicular direction.

    ACI 318-19 §18.8.4.1: a joint face is considered braced if at least one
    transverse beam with width ≥ ``confinement_ratio`` × ``column_width``
    frames into that face.  Both opposite faces must be braced for confinement.

    Parameters
    ----------
    transverse_beam_widths_face1 : list of float
        Widths (mm) of transverse beams on face 1 (one side).
    transverse_beam_widths_face2 : list of float
        Widths (mm) of transverse beams on face 2 (opposite side).
    column_width : float
        Column dimension (mm) along the loading direction.  A transverse beam
        (perpendicular to the loading direction) braces a face of the column
        whose width is this dimension.
    confinement_ratio : float
        Minimum required beam-width / column-width ratio (default 0.75).
    """
    min_width = confinement_ratio * column_width

    def _face_ok(widths):
        return bool(widths) and any(w >= min_width for w in widths)

    return _face_ok(transverse_beam_widths_face1) and _face_ok(transverse_beam_widths_face2)


# ---------------------------------------------------------------------------
# Main orchestrator
# ---------------------------------------------------------------------------

def joint_shear_check(
    inp: JointShearInputs,
    alpha_table: Optional[dict] = None,
) -> JointShearResult:
    """
    Perform a complete ACI 318-19 §18.8 joint shear check.

    Parameters
    ----------
    inp : JointShearInputs
        All geometric, material, and reinforcement data.
    alpha_table : dict, optional
        Override the alpha-coefficient lookup table. Keys must be tuples
        ``(column_continuous: bool, beam_continuous: bool, confined: bool)``.
        If *None*, falls back to ``inp.alpha_table``, then ``DEFAULT_ALPHA_TABLE``.

    Returns
    -------
    JointShearResult
        Complete set of intermediate and final values.
    """
    res = JointShearResult()
    res.ductility = inp.ductility.lower()

    # ------------------------------------------------------------------ φ
    res.phi = PHI_JOINT_SHEAR.get(res.ductility, 0.75)

    # ------------------------------------------------------------------ alpha table
    table = alpha_table or inp.alpha_table or DEFAULT_ALPHA_TABLE

    # ------------------------------------------------------------------ Step 1: A_j
    # Effective beam width = average of the two beam widths (ACI 352R)
    b_beam_avg = (inp.b_beam_plus + inp.b_beam_minus) / 2.0

    # Distance from beam face to column edge (each side):
    #   x = (b_col − b_beam) / 2   (assuming beam is centred on column)
    x_plus  = (inp.b_col - inp.b_beam_plus)  / 2.0
    x_minus = (inp.b_col - inp.b_beam_minus) / 2.0
    x_avg   = (x_plus + x_minus) / 2.0

    h = inp.h_col  # joint depth = column depth in loading direction

    b_e_candidates = [
        b_beam_avg + h,           # ACI 318-19 §18.8.4.4 (a)
        b_beam_avg + 2 * x_avg,  # ACI 318-19 §18.8.4.4 (b)
        inp.b_col,                # ACI 318-19 §18.8.4.4 (c)
    ]
    res.b_e = min(b_e_candidates)
    res.a_j = res.b_e * h

    # ------------------------------------------------------------------ Step 2: continuity & confinement
    res.column_above_exists = inp.column_above_exists

    # Column continuity (axis being investigated):
    #   a column must continue through the joint, i.e. exist above AND below,
    #   with the column above's clear height ≥ column depth in that direction.
    #   At a roof joint there is no column above → not continuous (ACI 318-19
    #   Table 18.8.4.3 "other" case), but the joint is still checked.
    if inp.column_continuous_override is not None:
        res.column_continuous = inp.column_continuous_override
    else:
        res.column_continuous = bool(inp.column_above_exists) and (
            inp.h_col_top >= inp.h_col
        )

    # Beam continuity:
    #   each beam's clear span beyond the joint face > depth of the opposite beam
    if inp.beam_continuous_override is not None:
        res.beam_continuous = inp.beam_continuous_override
    else:
        plus_ok  = (inp.l_beam_plus  - inp.h_col / 2) > inp.h_beam_minus
        minus_ok = (inp.l_beam_minus - inp.h_col / 2) > inp.h_beam_plus
        res.beam_continuous = plus_ok and minus_ok

    # Confinement:
    if inp.confined_override is not None:
        res.confined = inp.confined_override
    else:
        res.confined = get_joint_confinement(
            transverse_beam_widths_face1=inp.transverse_beam_widths_face1,
            transverse_beam_widths_face2=inp.transverse_beam_widths_face2,
            column_width=inp.confinement_column_width,
        )

    # ------------------------------------------------------------------ Step 3: V_n
    key = (res.column_continuous, res.beam_continuous, res.confined)
    res.alpha = table[key]

    res.v_n = res.alpha * inp.lambda_ * math.sqrt(inp.fc) * res.a_j  # N
    res.phi_v_n = res.phi * res.v_n

    # ------------------------------------------------------------------ Step 4: V_u
    # Beam moments (Mn for IMF, Mpr for SMF)
    fy_beam_plus = inp.fy if inp.fy_beam_plus is None else inp.fy_beam_plus
    fy_beam_minus = inp.fy if inp.fy_beam_minus is None else inp.fy_beam_minus
    res.mn_plus_top  = get_beam_section_mpr(
        as_=inp.as_beam_plus_top,  d=inp.d_beam_plus_top,
        fy=fy_beam_plus, fc=inp.fc, width=inp.b_beam_plus, ductility=inp.ductility)
    res.mn_plus_bot  = get_beam_section_mpr(
        as_=inp.as_beam_plus_bot,  d=inp.d_beam_plus_bot,
        fy=fy_beam_plus, fc=inp.fc, width=inp.b_beam_plus, ductility=inp.ductility)
    res.mn_minus_top = get_beam_section_mpr(
        as_=inp.as_beam_minus_top, d=inp.d_beam_minus_top,
        fy=fy_beam_minus, fc=inp.fc, width=inp.b_beam_minus, ductility=inp.ductility)
    res.mn_minus_bot = get_beam_section_mpr(
        as_=inp.as_beam_minus_bot, d=inp.d_beam_minus_bot,
        fy=fy_beam_minus, fc=inp.fc, width=inp.b_beam_minus, ductility=inp.ductility)

    # Tension forces T1, T2 (N)
    # get_joint_shear_vu_due_to_beams_mn_or_mpr already applies φ=1.25 for high ductility
    res.t1 = get_joint_shear_vu_due_to_beams_mn_or_mpr(
        axis_plus_as_top=inp.as_beam_plus_top,
        axis_plus_as_bot=inp.as_beam_plus_bot,
        axis_minus_as_top=inp.as_beam_minus_top,
        axis_minus_as_bot=inp.as_beam_minus_bot,
        ductility=inp.ductility,
        axis_plus_fy=fy_beam_plus,
        axis_minus_fy=fy_beam_minus,
    )
    # T2 is the reverse loading direction (swap plus/minus)
    res.t2 = get_joint_shear_vu_due_to_beams_mn_or_mpr(
        axis_plus_as_top=inp.as_beam_minus_top,
        axis_plus_as_bot=inp.as_beam_minus_bot,
        axis_minus_as_top=inp.as_beam_plus_top,
        axis_minus_as_bot=inp.as_beam_plus_bot,
        ductility=inp.ductility,
        axis_plus_fy=fy_beam_minus,
        axis_minus_fy=fy_beam_plus,
    )

    # Column shear V_col (N)  —  V_col = (Mn1 + Mn2) / L,  L = L1 + L2
    res.v_col = get_vu_column_due_to_beams_mn_or_mpr(
        axis_plus_mn_top=res.mn_plus_top,
        axis_plus_mn_bot=res.mn_plus_bot,
        axis_minus_mn_top=res.mn_minus_top,
        axis_minus_mn_bot=res.mn_minus_bot,
        h_column_bot=inp.h_col_bottom,
        h_column_top=inp.h_col_top,
        moment_mode=inp.v_col_moment_mode,
    )

    # Design joint shear
    res.v_u = max(res.t1, res.t2) - res.v_col

    # ------------------------------------------------------------------ Step 5: Ratio
    res.ratio = res.v_u / res.phi_v_n
    res.passed = res.ratio <= 1.0

    return res


def get_beam_continuity(
                        beams_in_axis_plus_dimensions: list,
                        beams_in_axis_minus_dimensions: list,
                        bot_column_dimension: list,
                        axis: int=2, # local axis 2 or 3
):
    '''
    return continuity of beams in axis-2
    '''
    if min(len(beams_in_axis_minus_dimensions), len(beams_in_axis_plus_dimensions)) == 0:
        axis_continuity = False
    else:
        max_lenght_axis_minus = max([i[2] for i in beams_in_axis_minus_dimensions])
        max_height_axis_minus = max([i[1] for i in beams_in_axis_minus_dimensions])
        max_lenght_axis_plus = max([i[2] for i in beams_in_axis_plus_dimensions])
        max_height_axis_plus = max([i[1] for i in beams_in_axis_plus_dimensions])
        if max_lenght_axis_minus - (bot_column_dimension[axis - 2] / 2) > max_height_axis_plus:
            axis_minus_continuity = True
        else:
            axis_minus_continuity = False
        if max_lenght_axis_plus - (bot_column_dimension[axis - 2] / 2) > max_height_axis_minus:
            axis_plus_continuity = True
        else:
            axis_plus_continuity = False
        axis_continuity = axis_minus_continuity and axis_plus_continuity
    return axis_continuity

def get_column_continuity(
        bot_column_dimension: list,
        top_column_dimension: list,
) -> list:
    '''
    return continuity of column in axis-2 and axis-3
    '''
    top_column_height = top_column_dimension[2]
    return [top_column_height >= bot_column_dimension[i] for i in (0, 1)]

def get_joint_shear_vu_due_to_beams_mn_or_mpr(
    axis_plus_as_top: float,
    axis_plus_as_bot: float,
    axis_minus_as_top: float,
    axis_minus_as_bot: float,
    ductility: str='Intermediate',
    fy: float=400,
    axis_plus_fy: Optional[float]=None,
    axis_minus_fy: Optional[float]=None,
):
    phi = 1.0
    if ductility.lower() == "high":
        phi = 1.25
    axis_plus_fy = fy if axis_plus_fy is None else axis_plus_fy
    axis_minus_fy = fy if axis_minus_fy is None else axis_minus_fy
    force1 = axis_plus_as_top * axis_plus_fy + axis_minus_as_bot * axis_minus_fy
    force2 = axis_plus_as_bot * axis_plus_fy + axis_minus_as_top * axis_minus_fy
    vu1 = max(force1, force2) * phi
    return vu1

def get_beam_section_mn(
        as_: float,
        d: float,
        fy: float,
        fc: float,
        width: float,
        ):
    rho = as_ / (width * d)
    mn = as_ * fy * d * (1 - .59 * rho * fy / fc)
    return mn

def get_beam_section_mpr(
        as_: float,
        d: float,
        fy: float,
        fc: float,
        width: float,
        ductility: str='Intermediate',
        ):
    phi = 1.0
    if ductility.lower() == "high":
        phi = 1.25
    rho = as_ / (width * d)
    mpr = as_ * phi * fy * d * (1 - .59 * rho * phi * fy / fc)
    return mpr

def get_vu_column_due_to_beams_mn_or_mpr(
        axis_plus_mn_top: float,
        axis_plus_mn_bot: float,
        axis_minus_mn_top: float,
        axis_minus_mn_bot: float,
        h_column_bot: float,
        h_column_top: float,
        moment_mode: str='sum',
    ):
    '''
    Column shear from the beam moments framing into the joint.

        V_col = (Mn1 + Mn2) / (L1 + L2)

    where Mn1 = Mn_plus_top + Mn_minus_bot and Mn2 = Mn_plus_bot +
    Mn_minus_top, and L1/L2 are the lengths of the columns above/below the
    joint (Mohaseb2000 "مجموع طول ستون در طبقه بالا و پایینی", ACI 352R
    Fig. 15).  There is no factor of two: with L1 = L2 = L the expression
    reduces to (Mn1 + Mn2)/(2L), not (Mn1 + Mn2)/L — and at a roof joint
    (L1 = 0) it degenerates to the moment divided by the single column below.

    moment_mode="max" takes only the governing direction; "sum" (the
    reference software's behaviour) adds both and is therefore less
    conservative for V_u.
    '''
    mn1 = axis_plus_mn_top + axis_minus_mn_bot
    mn2 = axis_plus_mn_bot + axis_minus_mn_top
    total_height = h_column_bot + h_column_top
    if total_height <= 0:
        return 0.0
    if moment_mode == "max":
        numerator = max(mn1, mn2)
    elif moment_mode == "sum":
        numerator = mn1 + mn2
    else:
        raise ValueError(f"moment_mode must be 'sum' or 'max', got {moment_mode!r}")
    return numerator / total_height

def get_max_allowed_rebar_distance_due_to_crack_control(
        transver_rebar_size: int,
        fy: float=420,
        cover: float=40,
):
    fys = fy * 2 / 3
    cc = cover + transver_rebar_size
    ratio = 280 / fys
    allow_dist_1 = 380 * ratio - 2.5 * cc
    allow_dist_2 = 300 * ratio
    allow_dist = min(allow_dist_1, allow_dist_2)
    return allow_dist

def get_rebar_distance_in_section_width(
        section_width: float,
        rebar_size: int,
        number_of_rebars: int,
        transver_rebar_size: int,
        cover: float=40,
        net: bool=False,
):
    '''
    net: net distance or center to center
    '''
    cc = cover + transver_rebar_size
    n = 1
    if net:
        n = number_of_rebars
    distributed_length = section_width - (2 * cc + n * rebar_size)
    dist = distributed_length / (number_of_rebars - 1)
    return dist

def check_max_allowed_rebar_distance_due_to_crack_control(
        beam_width: float,
        rebar_size: int,
        number_of_rebars: int,
        transver_rebar_size: int,
        fy: float=420,
        cover: float=40,
):
    dist = get_rebar_distance_in_section_width(
        section_width=beam_width,
        rebar_size=rebar_size,
        number_of_rebars=number_of_rebars,
        transver_rebar_size=transver_rebar_size,
        cover=cover,
        net=False,
        )
    allow_dist = get_max_allowed_rebar_distance_due_to_crack_control(
        transver_rebar_size=transver_rebar_size,
        fy=fy,
        cover=cover,
    )
    result = dist <= allow_dist
    return result, dist, allow_dist

def control_mn_end_in_beam(
        as_top: float,
        as_bot: float,
        section_width: float,
        d_top: float,
        d_bot: Union[float, None]=None,
        fy: float=400,
        fc: float=30,
        ductility: str="Intermediate",
):
    if ductility.lower() == "high":
        factor = 1 / 2
    elif ductility.lower() == 'intermediate':
        factor = 1 / 3
    if d_bot is None:
        d_bot = d_top
    mn_top = get_beam_section_mn(as_=as_top, d=d_top, fy=fy, fc=fc, width=section_width)
    mn_bot = get_beam_section_mn(as_=as_bot, d=d_bot, fy=fy, fc=fc, width=section_width)
    ret = mn_bot >= factor * mn_top
    return ret, mn_top, mn_bot

def get_b_joint_shear_of_column(
    column_len_in_direction_of_investigate: float,
    column_len_perpendicular_of_investigate:float,
    beams_width: list,
    beams_c: list,
):
    b = sum(beams_width) / len(beams_width)
    c = sum(beams_c) / len(beams_c)
    b_joint_shear = min(column_len_in_direction_of_investigate, 2 * c) + b
    b_joint_shear = min(column_len_perpendicular_of_investigate, b_joint_shear)
    return b_joint_shear

    
    
    



