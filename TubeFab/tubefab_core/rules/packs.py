"""Rule packs: the numeric requirements of each rulebook, with references.

Only numbers and section references are stored - no rulebook text.  Every
pack names its edition and source document; `confidence` says how the values
were obtained:

  "rulebook"  read from the official document named in `source`
  "partial"   official document only partly available; values that could not
              be read are left out (the report says so) - verify before use

Sizes are (OD, wall) in the pack's `units` ("in" or "mm").  Weights in lb.
FIA-style packs list the imperial equivalents the rulebooks print beside the
metric sizes (45 x 2.5 = 1.75 x 0.095 in, 50 x 2.0 = 2.0 x 0.083 in,
38 x 2.5 = 1.5 x 0.095 in, 40 x 2.0 = 1.6 x 0.083 in).
A size passes when the tube's nominal OD and wall are both >= one of the
listed alternatives.

Rule types used by the engine (see engine.py for exactly what each measures):
  hoop_vertical, hoop_planar, front_leg_rearward, uprights_vertical,
  backstay_from_vertical, backstay_included, backstay_below_top,
  backstay_from_bend, backstay_top_third, diagonal_fia, diagonal_corner,
  diagonal_span, door_bars, door_height, door_verticals, junction_ends,
  windscreen_pillar, feet, helmet_clearance, helmet_below_top, helmet_line,
  hoop_behind_helmet, harness_height, harness_angle, leg_spacing,
  cage_extent, straight_members, bend_limits, single_piece
"""

FIA_URL = "https://www.fia.com/sites/default/files/253_2020_chap_8_wmsc_2020.10.09.pdf"
FIA283_URL = "https://www.fia.com/sites/default/files/283_2020_chap_8_wmsc_2020.10.09.pdf"
FD_PRO_URL = ("https://www.formulad.com/storage/rulebooks/February2026/"
              "2026%20Formula%20Drift%20PRO%20Technical%20Regulations%20V1.1.pdf")
FD_PS_URL = ("https://www.formulad.com/storage/rulebooks/February2026/"
             "2026%20Formula%20Drift%20PROSPEC%20Technical%20Regulations%20V1.1.pdf")
SCCA_TT_URL = "https://www.scca.com/wp-content/uploads/2026/06/TT-Rules_v102726.pdf"
NASA_URL = "https://nasa-assets.s3.amazonaws.com/document/document/282/2024.0.pdf"
AORC_URL = "https://unlimitedoffroadracing.com/rulebook/cartruck-technical-regulations/"
NHRA_URL = "https://www.nhraracer.com/Files/Tech/2026_NHRA_Rulebook.pdf"
MA_URL = ("https://motorsport.org.au/wpblob0fe832abcb/wp-content/uploads/2024/01/"
          "12.13-2026-Schedule-J-Safety-Cage-Structures-V1.pdf")
MSUK_URL = "https://ebooks.motorsportuk.org/motorsport-uk-ncr-2026-11/0952123001742394230/p249"
ARA_URL = "https://americanrallyassociation.org/_files/ugd/f40cbe_74c8792cbde34a05afed7554053f5828.pdf"
FROG_URL = "https://sites.google.com/site/lefrogracing/tech/rollcage"

IN = 25.4

# material classes (see engine.material_class)
MILD_SEAMLESS, MILD_DOM, MILD_ERW = "mild_seamless", "mild_dom", "mild_erw"
ALLOY_4130, ALLOY_T45, DOCOL = "alloy_4130", "alloy_t45", "docol_r8"


def size(cls, alts, lo=None, hi=None, mat="any", ref="", equiv=None):
    """equiv: printed imperial equivalents that also pass (not repeated in the report)."""
    return {"cls": cls, "alts": alts, "lo": lo, "hi": hi, "mat": mat, "ref": ref, "equiv": equiv or []}


def chk(id_, text, ref, applies=None):
    return {"id": id_, "text": text, "ref": ref, "applies": applies or {}}


# ---------------------------------------------------------------------------
# FIA Appendix J Article 253-8 (2020 edition, the build standard the 2026
# Article 253 refers non-homologated cages to)
# ---------------------------------------------------------------------------

_FIA_GEOM = [
    {"type": "hoop_vertical", "role": "main_hoop", "max_deg": 10.0, "ref": "253-8.2.3"},
    {"type": "front_leg_rearward", "roles": ["front_hoop", "lateral_hoop", "lateral_half"],
     "max_deg": 10.0, "ref": "253-8.2.4 / 8.2.5"},
    {"type": "backstay_from_vertical", "min_deg": 30.0, "ref": "253-8.3.1"},
    {"type": "backstay_from_bend", "max_mm": None, "ref": "253-8.3.1",
     "note": "attach near the roof line and the upper outer bends of the main rollbar"},
    {"type": "diagonal_fia", "upper_mm": 100.0, "lower_mm": 100.0, "ref": "253-8.3.2.1.1"},
    {"type": "door_height", "mode": "attach_max_half", "ref": "253-8.3.2.1.2"},
    {"type": "junction_ends", "roles": ["roof_bar"], "max_mm": 100.0, "ref": "253-8.3.2.1.4"},
    {"type": "windscreen_pillar", "max_bend_deg": 20.0, "upper_mm": 100.0, "lower_mm": 100.0,
     "ref": "253-8.3.2.1.5"},
    {"type": "feet", "min": 6, "ref": "253-8.3.2.6"},
    {"type": "single_piece", "roles": ["main_hoop", "front_hoop", "lateral_hoop"],
     "ref": "253-8.2.3 / 8.3.2.4"},
]

_FIA_REQUIRED = [
    {"id": "basic", "title": "Basic structure (Dwg 253-1, 253-2 or 253-3)", "ref": "253-8.3.1",
     "options": [{"main_hoop": 1, "front_hoop": 1, "longitudinal": 2, "backstay": 2},
                 {"lateral_hoop": 2, "rear_transverse": 1, "backstay": 2},
                 {"main_hoop": 1, "lateral_half": 2, "dash_bar": 1, "backstay": 2},
                 {"main_hoop": 1, "halo": 1, "a_pillar": 2, "backstay": 2}]},
    {"id": "diag", "title": "Main rollbar diagonal (Dwg 253-4 to 253-7)", "ref": "253-8.3.2.1.1",
     "options": [{"main_diagonal": 1}]},
    {"id": "bs_diag", "title": "Backstay diagonal (Dwg 253-20)", "ref": "253-8.3.2.1.1",
     "options": [{"backstay_diagonal": 1}], "from_year": 2020},
    {"id": "doors", "title": "Doorbars both sides (Dwg 253-9 to 253-11)", "ref": "253-8.3.2.1.2",
     "options": [{"door_bar": 2}], "per_side": 1},
    {"id": "roof", "title": "Roof reinforcement (Dwg 253-12 to 253-14)", "ref": "253-8.3.2.1.4",
     "options": [{"roof_bar": 1}], "from_year": 2005},
]

_FIA_PLATES = {"ref": "253-8.3.2.6", "min_thickness_mm": 3.0, "min_area_cm2": 120.0, "min_bolts": 3,
               "min_bolt_mm": 8.0, "min_grade": "8.8", "bolt_angle_deg": 60.0,
               "backstay": {"min_bolts": 2, "min_area_cm2": 60.0}}

_FIA_GUSSETS = {"ref": "253-8.2.14 / 8.3.2.1.6", "min_t_mm": 1.0, "leg_min_d": 2.0, "leg_max_d": 4.0,
                "max_r_d": 1.5, "min_per_junction": 2, "from_year": 2007}

_FIA_CHECKS = [
    chk("weld", "Welds run the full perimeter of each tube, full penetration (gas-shielded arc preferred)",
        "253-8.3.4"),
    chk("pad", "Padding to FIA 8857-2001 Type A where the helmet can contact (Dwg 253-68)", "253-8.4"),
    chk("dismount", "No dismountable joints at the upper joints of main, front or lateral rollbars; "
        "dismountable joints grade 8.8 bolts, in line with the tube axis", "253-8.3.2.4"),
    chk("wpillar_a", "Windscreen pillar reinforcement fitted each side if dimension A > 200 mm "
        "(Dwg 253-15)", "253-8.3.2.1.5"),
    chk("aperture", "Rally: door aperture side projection A >= 300 mm, B <= 250 mm, C <= 300 mm, "
        "E < 0.5 H", "253-8.3.2.1.2 (side projection)"),
    chk("chrome", "No chrome plating on the safety cage", "253-8 (2026 general rules)"),
    chk("fluids", "No fluid or electrical lines carried inside cage tubes", "253-8 (2026 general rules)"),
]

FIA_253 = {
    "id": "fia-253-8-2020", "body": "FIA", "short": "FIA 253-8",
    "title": "Appendix J Art. 253-8 safety cages (Groups N, A, RGT)",
    "edition": "2020 (WMSC 09.10.2020); 2026 Art. 253 refers to it", "source": FIA_URL,
    "confidence": "rulebook", "scope": "cage", "units": "mm",
    "note": "Homologation-year gates used here - backstay diagonal from 2020, roof reinforcement "
            "from 2005, two gussets per listed junction from 2007 - should be confirmed against "
            "253-8.3.2.1 for your car's homologation date.",
    "weight_basis": "not weight based",
    "materials": {"allowed": [MILD_SEAMLESS], "homologated_extra": [ALLOY_4130, ALLOY_T45],
                  "ref": "253-8.3.3", "spec": "cold drawn seamless unalloyed carbon steel, "
                  "Rm >= 350 N/mm2, C <= 0.3 %, Mn <= 1.7 %, other <= 0.6 %",
                  "fail_note": "DOM is welded-and-drawn, not seamless. ARA, SCCA and NASA accept DOM - "
                  "pick that pack if you are building to it."},
    "member_class": {"main_hoop": "primary", "lateral_hoop": "primary"},
    "primary_with_lateral": ["rear_transverse"],
    "sizes": [size("primary", [(45, 2.5), (50, 2.0)], equiv=[(44.45, 2.413), (50.8, 2.108)], ref="253-8.3.3"),
              size("secondary", [(38, 2.5), (40, 2.0)], equiv=[(38.1, 2.413), (40.64, 2.108)], ref="253-8.3.3")],
    "bend": {"min_clr_d": 3.0, "ovality": 0.9, "cold": True, "ref": "253-8.3.3"},
    "required": _FIA_REQUIRED, "geometry": _FIA_GEOM, "plates": _FIA_PLATES,
    "gussets": _FIA_GUSSETS, "checklist": _FIA_CHECKS,
    "bonus": ["backstay_diagonal", "roof_bar", "windscreen_pillar", "dash_bar"],
}

# ---------------------------------------------------------------------------
# FIA Article 283-8 (cross-country), 2020 chapter 8
# ---------------------------------------------------------------------------

FIA_283 = dict(FIA_253)
FIA_283.update({
    "id": "fia-283-8-2020", "short": "FIA 283-8",
    "title": "Appendix J Art. 283-8 safety cages (cross-country vehicles)",
    "edition": "2020 (WMSC 09.10.2020)", "source": FIA283_URL,
    "note": "Groups T1, T3 and T4: Articles 285-2, 286-4 and 286A-4 take precedence for dimensions.",
    "geometry": _FIA_GEOM + [
        {"type": "door_angle", "max_deg": 15.0, "ref": "283-8.3.2.1.2"},
        {"type": "straight_members", "roles": ["dash_bar"], "ref": "283-8.3.2.1.3"},
        {"type": "helmet_clearance", "min_mm": 80.0, "forward_only": True, "ref": "283-8.3.2.5"},
        {"type": "cage_extent", "front_mm": 200.0, "rear_mm": 0.0, "ref": "283-8.3.2.5"},
    ],
    "required": _FIA_REQUIRED[:3] + [
        {"id": "doors", "title": "Doorbars, at least one longitudinal member per side",
         "ref": "283-8.3.2.1.2", "options": [{"door_bar": 2}], "per_side": 1},
        {"id": "dash", "title": "Transverse member (Dwg 253-29)", "ref": "283-8.3.2.1.3",
         "options": [{"dash_bar": 1}]},
        {"id": "roof", "title": "Roof reinforcement", "ref": "283-8.3.2.1.4", "options": [{"roof_bar": 1}]},
        {"id": "wpil", "title": "Windscreen pillar reinforcement, one per side (Dwg 253-15)",
         "ref": "283-8.3.2.1.5", "options": [{"windscreen_pillar": 2}]},
    ],
    "gussets": dict(_FIA_GUSSETS, ref="283-8.2.14 / 8.3.2.1.6", from_year=None),
    "checklist": _FIA_CHECKS[:4] + [
        chk("dash_top", "Transverse member lower edge no higher than the top of the dashboard",
            "283-8.3.2.1.3"),
        chk("roof_v", "Roof V-tubes: gap between tubes at their junction <= 100 mm", "283-8.3.2.1.4"),
        chk("wp_split", "Windscreen pillar reinforcement split where it crosses the doorbars "
            "(homologated from 01.01.2018)", "283-8.3.2.1.5"),
        chk("roofjoints", "No more than 4 removable connections at roof level", "283-8.3.1"),
        chk("pad", "Padding FIA 8857-2001 Type A on tubes marked in Dwg 253-68 and all roof "
            "reinforcements", "283-8.4"),
        chk("diag400", "Dwg 283-8 diagonal: mountings no more than 400 mm apart", "283-8.3.2.1.1"),
        chk("bush", "Backstay single-bolt mounting: bolt in double shear with welded bush "
            "(Dwg 253-58)", "283-8.3.2.6"),
    ],
})

# ---------------------------------------------------------------------------
# Formula DRIFT 2026 PRO and PROSPEC technical regulations, section 2.2
# ---------------------------------------------------------------------------

_FD_GEOM = [
    {"type": "bend_limits", "limits": [
        {"role": "main_hoop", "max_bends": 4, "total_deg": (180.0, 10.0)},
        {"role": "lateral_hoop", "max_bends": 4, "total_deg": (180.0, 10.0)},
        {"role": "front_hoop", "max_bends": 4, "total_deg": (180.0, 10.0)},
        {"role": "halo", "max_bends": 4, "total_deg": (180.0, 10.0)},
        {"role": "a_pillar", "max_bends": 2}], "ref": "2.2.6 / 2.2.7"},
    {"type": "diagonal_corner", "upper_mm": 6 * IN, "lower_mm": 6 * IN, "side": "driver",
     "ref": "2.2.6"},
    {"type": "straight_members", "roles": ["backstay"], "ref": "2.2.8"},
    {"type": "backstay_below_top", "max_mm": 6 * IN, "ref": "2.2.8"},
    {"type": "backstay_included", "min_deg": 30.0, "ref": "2.2.8"},
    {"type": "door_bars", "driver": 2, "passenger": 2, "ref": "2.2.9"},
    {"type": "door_height", "mode": "upper_min_half", "ref": "2.2.9"},
    {"type": "door_verticals", "min": 2, "ref": "2.2.9"},
    {"type": "harness_height", "max_above_mm": 0.0, "ref": "2.2.6"},
    {"type": "feet", "min": 8, "ref": "2.2.1"},
    {"type": "single_piece", "roles": ["main_hoop", "main_diagonal"], "ref": "2.2.3 / 2.2.6"},
    {"type": "same_od", "roles": ["main_diagonal", "harness_bar"], "as": "main_hoop", "ref": "2.2.6"},
]

FD_PRO = {
    "id": "fd-pro-2026", "body": "Formula DRIFT", "short": "FD PRO 2026",
    "title": "PRO Technical Regulations, 2.2 Roll cage", "edition": "2026 V1.1 (Feb 2026)",
    "source": FD_PRO_URL, "confidence": "rulebook", "scope": "cage", "units": "in",
    "weight_basis": "vehicle with driver (only the 3,500 lb approval limit is weight based)",
    "max_weight_lb": 3500, "max_weight_ref": "2.2.4",
    "materials": {"allowed": [MILD_SEAMLESS, MILD_DOM, ALLOY_4130], "ref": "2.2.4",
                  "spec": "seamless SAE 1020/1025 DOM and/or chromoly; ERW not permitted; "
                  "wall minus tolerance <= 0.010 in"},
    "member_class": {}, "default_class": "all",
    "sizes": [size("all", [(1.5, 0.095)], ref="2.2.4")],
    "bend": {"min_clr_d": 3.0, "ref": "2.2.3"},
    "required": [
        {"id": "main", "title": "Main hoop, full compartment width", "ref": "2.2.6",
         "options": [{"main_hoop": 1}]},
        {"id": "diag", "title": "Diagonal brace in the main hoop", "ref": "2.2.6",
         "options": [{"main_diagonal": 1}]},
        {"id": "horiz", "title": "Horizontal (seat) brace across the main hoop", "ref": "2.2.6",
         "options": [{"harness_bar": 1}]},
        {"id": "front", "title": "Forward structure (side hoops, front hoop or halo with down tubes) "
         "joined across the top of the windshield", "ref": "2.2.7",
         "options": [{"lateral_hoop": 2}, {"front_hoop": 1}, {"halo": 1, "a_pillar": 2},
                     {"lateral_half": 2}]},
        {"id": "rear", "title": "Two rear braces", "ref": "2.2.8", "options": [{"backstay": 2}]},
        {"id": "doors", "title": "Two door bars per front door", "ref": "2.2.9",
         "options": [{"door_bar": 4}], "per_side": 2},
        {"id": "intr", "title": "Anti-intrusion bars: one forward from each front down tube and one "
         "from each base plate to the firewall", "ref": "2.2.10", "options": [{"anti_intrusion": 2}]},
    ],
    "geometry": _FD_GEOM,
    "plates": {"ref": "2.2.5", "min_thickness_mm": 0.08 * IN, "max_area_cm2": 100 * 6.4516,
               "min_side_mm": 2 * IN, "max_side_mm": 12 * IN, "welded_only": True},
    "gussets": {"ref": "2.2.1", "max_t_mm": 0.125 * IN, "recommend": True},
    "checklist": [
        chk("weld", "Welds per AWS D1.1:2002 ch. 10, continuous, craters filled, undercut <= 0.01 in, "
            "no grinding of welds", "2.2.3"),
        chk("pad", "Padding SFI 45.1 or FIA 8857-2001 where the helmet may contact and along the "
            "base of the driver-side A-pillar bar", "2.2.2"),
        chk("bpillar", "Side protection does not pass through the B-pillar", "2.2.9"),
        chk("knee", "Knee bar between the A-pillars (recommended)", "2.2.7"),
        chk("wtop", "Forward hoops joined by a horizontal tube across the top of the windshield, "
            "horizontal tubes above the doors", "2.2.7"),
        chk("strut", "No added bracing between strut tower and firewall", "2.2.1"),
        chk("inspect", "Inspection holes / ports in cage bars when officials request", "1.4"),
        chk("nascar", "NASCAR-style outer door bars (optional): at least 3 vertical sections", "2.2.9"),
        chk("width", "Main hoop spans the full compartment width, as near the roof as possible", "2.2.6"),
        chk("tunnel", "Transmission tunnel / firewall rules (A <= 18 in, B >= 10 in, C/D <= 10 in, "
            "taper <= 36 in, sheet >= 0.036 in steel / 0.050 in aluminium)", "2.1.2"),
    ],
    "bonus": ["roof_bar", "dash_bar", "backstay_diagonal", "windscreen_pillar"],
}

FD_PROSPEC = dict(FD_PRO)
FD_PROSPEC.update({
    "id": "fd-prospec-2026", "short": "FD PROSPEC 2026",
    "title": "PROSPEC Technical Regulations, 2.2 Roll cage", "source": FD_PS_URL,
    "checklist": FD_PRO["checklist"] + [
        chk("nobolt", "Bolt-in roll cages are not allowed", "2.2.1 F"),
        chk("doorgus", "No gussets or attachments from door bars to chassis, unibody or rocker",
            "2.2.1 D"),
        chk("bronze", "Aluminium bronze / silicon bronze welding is permitted", "2.2.3"),
    ],
})

# ---------------------------------------------------------------------------
# SCCA Time Trials 2026 - Safety Level 3 (roll cage) and Level 2 (roll bar)
# ---------------------------------------------------------------------------

_SCCA_TABLE_CAGE = [
    size("required", [(1.00, 0.060)], 0, 1000, ref="IV.3.2.6.B"),
    size("required", [(1.25, 0.090)], 1001, 1500, ref="IV.3.2.6.B"),
    size("required", [(1.375, 0.080)], 1501, 1700, ref="IV.3.2.6.B"),
    size("required", [(1.500, 0.095), (1.625, 0.080)], 1701, 2699, ref="IV.3.2.6.B"),
    size("required", [(1.500, 0.120), (1.750, 0.095), (2.000, 0.080)], 2700, None, ref="IV.3.2.6.B"),
]

SCCA_TT_CAGE = {
    "id": "scca-tt-2026-cage", "body": "SCCA", "short": "SCCA TT cage",
    "title": "Time Trials Safety Level 3 - roll cages (IV.3)",
    "edition": "2026 rule book, updated Aug 7 2026", "source": SCCA_TT_URL,
    "confidence": "rulebook", "scope": "cage", "units": "in",
    "weight_basis": "as raced without driver, fuel and ballast",
    "materials": {"allowed": [MILD_SEAMLESS, MILD_DOM, ALLOY_4130, ALLOY_T45, DOCOL], "no_mix": True,
                  "ref": "IV.3.2.6.A", "spec": "seamless or DOM mild steel (SAE 1020/1025 recommended), "
                  "SAE 4130, T45 or Docol R8; alloy and mild not mixed; no ERW"},
    "member_class": {r: "required" for r in ("main_hoop", "front_hoop", "lateral_hoop", "halo",
                                             "a_pillar", "lateral_half", "backstay", "main_diagonal",
                                             "harness_bar", "longitudinal")},
    "default_class": None,            # optional elements may be any size (IV.3.2.6.D)
    "sizes": _SCCA_TABLE_CAGE, "wall_tol_in": 0.010,
    "bend": {"min_clr_d": 3.0, "ref": "IV.3.2.7.C"},
    "required": [
        {"id": "main", "title": "Main hoop", "ref": "IV.3.2.1", "options": [{"main_hoop": 1}]},
        {"id": "diag", "title": "Main hoop diagonal", "ref": "IV.3.2.2.A",
         "options": [{"main_diagonal": 1}, {"backstay_diagonal": 1}]},
        {"id": "horiz", "title": "Horizontal brace at about shoulder level", "ref": "IV.3.2.2.B",
         "options": [{"harness_bar": 1}]},
        {"id": "rear", "title": "Two rear braces", "ref": "IV.3.2.2.C", "options": [{"backstay": 2}]},
        {"id": "front", "title": "Front hoop (closed cars: high design following the A-pillars, "
         "or side hoops / halo with down tubes)", "ref": "IV.3.2.3.A",
         "options": [{"front_hoop": 1}, {"lateral_hoop": 2}, {"halo": 1, "a_pillar": 2},
                     {"lateral_half": 2}]},
        {"id": "doors", "title": "Side tubes across both door openings (strongly recommended)",
         "ref": "IV.3.2.4.A", "options": [{"door_bar": 2}], "per_side": 1, "severity": "WARN"},
    ],
    "geometry": [
        {"type": "hoop_planar", "role": "main_hoop", "max_mm": 6.0, "ref": "IV.3.2.1"},
        {"type": "single_piece", "roles": ["main_hoop"], "ref": "IV.3.2.1"},
        {"type": "diagonal_span", "width_frac": 0.5, "height_frac": 0.75, "ref": "IV.3.2.2.A"},
        {"type": "backstay_below_top", "max_mm": 6 * IN, "ref": "IV.3.2.2.C"},
        {"type": "backstay_included", "min_deg": 30.0, "ref": "IV.3.2.2.C"},
        {"type": "feet", "min": 6, "ref": "IV.3.2.5.A"},
        {"type": "helmet_below_top", "role": "main_hoop", "min_mm": 2 * IN, "open_only": True,
         "ref": "IV.3.2.1"},
        {"type": "helmet_line", "min_mm": 0.0, "open_only": True, "ref": "IV.3.2.1"},
    ],
    "plates": {"ref": "IV.3.2.5.C", "welded_t_mm": (0.080 * IN, 0.25 * IN),
               "bolted_t_min": "tube_wall", "bolted_backing": True, "max_side_mm": 15 * IN,
               "min_bolt_mm": 5 / 16 * IN, "min_grade": "5"},
    "gussets": {"ref": "IV.3.2.7.E", "recommend": True},
    "checklist": [
        chk("inspect", "Inspection holes 3/16-1/4 in in a non-critical area of the front hoop, rear "
            "hoop and one supplemental brace (or logged non-invasive wall reading)", "IV.3.2.6"),
        chk("pad", "Driver-contact areas padded >= 1 in (SFI 45.1 / FIA 8857-2001 recommended)",
            "IV.3.2.7.A"),
        chk("aero", "No part of the cage creates a vertical aerodynamic force", "IV.3.2.7.B"),
        chk("weld", "Welds full penetration, continuous around the tube, no cold lap, porosity or "
            "cracks", "IV.3.2.7.D"),
        chk("remov", "Removable bracing: telescoping >= 8 in, bottoms by design, >= 2 bolts of "
            ">= 3/8 in per joint", "IV.3.2.7.G"),
        chk("close", "Closed cars: main hoop as close as possible to the roof and B-pillars", "IV.3.2.1"),
        chk("dash", "Dash-level front hoop brace (required: open cars with high front hoop, "
            "tube-frame closed cars)", "IV.3.2.3.B"),
        chk("hpad", "Harness bar no lower than the shoulder belt mount", "IV.3.2.2.B"),
        chk("homol", "Homologated FIA / MSA cage: plate and SCCA Technical Services letter on hand",
            "IV.3.2.8", {"route": "homologated"}),
    ],
    "bonus": ["door_bar", "roof_bar", "dash_bar", "backstay_diagonal", "windscreen_pillar"],
}

SCCA_TT_BAR = {
    "id": "scca-tt-2026-bar", "body": "SCCA", "short": "SCCA TT roll bar",
    "title": "Time Trials Safety Level 2 - roll bars (IV.2.2)",
    "edition": "2026 rule book, updated Aug 7 2026", "source": SCCA_TT_URL,
    "confidence": "rulebook", "scope": "rollbar", "units": "in",
    "weight_basis": "vehicle without driver",
    "materials": {"allowed": [MILD_SEAMLESS, MILD_DOM, ALLOY_4130], "ref": "IV.2.2.1.H",
                  "spec": "seamless or DOM mild steel (SAE 1010/1020/1025) or SAE 4130; existing "
                  "ERW accepted only for cars logbooked before 1/1/16"},
    "member_class": {r: "required" for r in ("main_hoop", "backstay", "main_diagonal")},
    "default_class": None,
    "sizes": [size("required", [(1.25, 0.090)], 0, 1500, ref="IV.2.2.1.G"),
              size("required", [(1.375, 0.080)], 1501, 1700, ref="IV.2.2.1.G"),
              size("required", [(1.500, 0.095), (1.625, 0.080)], 1701, 2699, ref="IV.2.2.1.G"),
              size("required", [(1.500, 0.120), (1.750, 0.095), (2.000, 0.080)], 2700, None,
                   ref="IV.2.2.1.G")],
    "wall_tol_in": 0.010,
    "bend": {"min_clr_d": None, "ref": "IV.2.2.1.A"},
    "required": [
        {"id": "main", "title": "Main hoop, one continuous tube", "ref": "IV.2.2.1.A",
         "options": [{"main_hoop": 1}]},
        {"id": "fa", "title": "Two fore-aft braces", "ref": "IV.2.2.1.J", "options": [{"backstay": 2}]},
        {"id": "diag", "title": "Diagonal lateral brace", "ref": "IV.2.2.1.J",
         "options": [{"main_diagonal": 1}, {"backstay_diagonal": 1}]},
    ],
    "geometry": [
        {"type": "single_piece", "roles": ["main_hoop"], "ref": "IV.2.2.1.A"},
        {"type": "helmet_below_top", "role": "main_hoop", "min_mm": 0.0, "ref": "IV.2.2.1.B"},
        {"type": "leg_spacing", "min_mm": 15 * IN, "ref": "IV.2.2.1.C"},
        {"type": "backstay_top_third", "ref": "IV.2.2.1.J"},
    ],
    "plates": {"ref": "IV.2.2.1.M-O", "welded_t_mm": (0.080 * IN, None), "bolted_t_mm": 0.1875 * IN,
               "min_bolts": 3, "min_bolt_mm": 5 / 16 * IN, "min_grade": "5", "bolted_backing": True},
    "checklist": [
        chk("inspect", "Inspection hole >= 3/16 in, non-critical area, >= 3 in from any weld or bend "
            "(if required)", "IV.2.2.1.D"),
        chk("pad", "Driver-contact areas padded >= 1/2 in non-resilient material", "IV.2.2.1.F"),
        chk("weld", "Full-penetration welds, craters filled, undercut <= 0.01 in", "IV.2.2.1.I"),
        chk("remov", "Telescoping sections >= 8 in, tight, bottoming; >= 2 bolts each", "IV.2.2.1.K"),
        chk("frame", "Attached to the frame wherever possible", "IV.2.2.1.L"),
    ],
    "bonus": ["harness_bar"],
}

# ---------------------------------------------------------------------------
# NASA Club Codes and Regulations 2024.0, 15.6 roll cage
# ---------------------------------------------------------------------------

NASA_CCR = {
    "id": "nasa-ccr-2024", "body": "NASA", "short": "NASA CCR",
    "title": "Club Codes and Regulations 15.6 - roll cage",
    "edition": "CCR 2024.0 (latest edition found)", "source": NASA_URL,
    "confidence": "rulebook", "scope": "cage", "units": "in",
    "weight_basis": "as raced, without fuel and driver",
    "materials": {"allowed": [MILD_SEAMLESS, MILD_DOM, ALLOY_4130, DOCOL], "ref": "15.6.21",
                  "spec": "seamless: alloy 4130, CDS mechanical, DOM or Docol R8; ERW reference only "
                  "for grandfathered cars"},
    "member_class": {}, "default_class": "required",
    "required_roles_only": ["main_hoop", "front_hoop", "lateral_hoop", "halo", "a_pillar", "backstay",
                            "main_diagonal", "door_bar", "harness_bar", "longitudinal", "lateral_half"],
    "sizes": [size("required", [(1.375, 0.095), (1.500, 0.080)], 0, 1500, ref="15.6.21"),
              size("required", [(1.500, 0.095)], 1501, 2500, ref="15.6.21"),
              size("required", [(1.500, 0.120), (1.750, 0.095)], 2501, 3000, ref="15.6.21"),
              size("required", [(1.750, 0.120)], 3001, 4000, ref="15.6.21"),
              size("required", [(2.000, 0.120)], 4001, None, ref="15.6.21")],
    "wall_tol_in": 0.010, "bend_overflow": True, "bend_overflow_ref": "15.6.22",
    "bend": {"min_clr_d": 3.0, "mandrel": True, "ref": "15.6.5"},
    "required": [
        {"id": "main", "title": "Main hoop, one piece, full interior width", "ref": "15.6.6",
         "options": [{"main_hoop": 1}]},
        {"id": "diag", "title": "Diagonal in the main hoop plane", "ref": "15.6.7",
         "options": [{"main_diagonal": 1}]},
        {"id": "front", "title": "Forward hoops, halo or front hoop (options 1-3)",
         "ref": "15.6.8-15.6.10", "options": [{"lateral_hoop": 2}, {"halo": 1, "a_pillar": 2},
                                              {"front_hoop": 1}, {"lateral_half": 2}]},
        {"id": "rear", "title": "Two rear braces", "ref": "15.6.11", "options": [{"backstay": 2}]},
        {"id": "harn", "title": "Horizontal shoulder harness bar", "ref": "15.6.25",
         "options": [{"harness_bar": 1}]},
    ],
    "geometry": [
        {"type": "bend_limits", "limits": [
            {"role": "main_hoop", "max_bends": 4, "total_deg": (180.0, 10.0)},
            {"role": "lateral_hoop", "max_bends": 4}, {"role": "front_hoop", "max_bends": 4},
            {"role": "a_pillar", "max_bends": 2}], "ref": "15.6.6-15.6.10"},
        {"type": "single_piece", "roles": ["main_hoop"], "ref": "15.6.6"},
        {"type": "diagonal_corner", "upper_mm": 12 * IN, "lower_mm": None, "side": "driver",
         "ref": "15.6.7"},
        {"type": "straight_members", "roles": ["backstay"], "ref": "15.6.11"},
        {"type": "backstay_below_top", "max_mm": 6 * IN, "ref": "15.6.11"},
        {"type": "backstay_included", "min_deg": 30.0, "ref": "15.6.11"},
        {"type": "door_bars", "driver": 2, "passenger": 1, "x_counts": 2, "ref": "15.6.13"},
        {"type": "feet", "min": 6, "max": 8, "ref": "15.6.14"},
        {"type": "straight_members", "roles": ["harness_bar"], "ref": "15.6.25", "horizontal": True},
        {"type": "harness_angle", "max_down_deg": 20.0, "ref": "15.5(6)"},
    ],
    "plates": {"ref": "15.6.15 / 15.6.16", "min_area_cm2": 9 * 6.4516, "max_area_cm2": 100 * 6.4516,
               "min_side_mm": 2 * IN, "max_side_mm": 12 * IN, "welded_t_mm": (0.080 * IN, None),
               "bolted_t_mm": 3 / 16 * IN, "min_bolts": 3, "min_bolt_mm": 5 / 16 * IN, "min_grade": "5"},
    "checklist": [
        chk("pad", "High-density padding where head, knees or elbows may contact", "15.6.4"),
        chk("weld", "Welds full penetration, 360 deg around each tube, accessible for inspection",
            "15.6.18 / 15.6.23"),
        chk("inspect", "3/16 in inspection hole in each required bar (non-critical area) if requested",
            "15.6.23"),
        chk("fwall", "Cage does not pass through the firewall; one mounting point per plate", "15.6.14"),
        chk("seatback", "Seat back support plate / brace (FIA 8855-1999 seats > 5 years, 8862-2009 > 10 "
            "years)", "15.6.24"),
        chk("plate2", "Tubes sharing a plate: figure-eight weld and 2 in tube-to-tube weld if no gap",
            "15.6.17"),
        chk("roof", "Only the horizontal sheet metal between the A and B pillar tops pushed in", "15.6.19"),
    ],
    "bonus": ["roof_bar", "dash_bar", "backstay_diagonal", "windscreen_pillar"],
}

# ---------------------------------------------------------------------------
# AORC (Best in the Desert / UNLTD) 2026 Car/Truck technical regs TR34
# ---------------------------------------------------------------------------

_AORC_LADDER = [(1.5, 0.095), (1.5, 0.120), (1.75, 0.095), (1.75, 0.120), (2.0, 0.120)]
_AORC_ROWS = [(0, 2000), (2001, 2500), (2501, 3000), (3001, 4000), (4001, 6000), (6001, None)]
_AORC_SIZES = []
for _i, (_lo, _hi) in enumerate(_AORC_ROWS):
    _p = _AORC_LADDER[min(_i, 4)]
    _s = _AORC_LADDER[max(0, min(_i, 4) - (2 if _i == 5 else 1))]
    _AORC_SIZES.append(size("primary", [_p], _lo, _hi, ref="TR34 table"))
    _AORC_SIZES.append(size("secondary", [_s], _lo, _hi, ref="TR34 Fig. 1/2 (blue tubes)"))

AORC = {
    "id": "aorc-2026", "body": "AORC (BITD / UNLTD)", "short": "AORC 2026",
    "title": "Car/Truck Technical Regulations TR34 - roll cages", "edition": "2026 (page (c) 2026)",
    "source": AORC_URL, "confidence": "rulebook", "scope": "cage", "units": "in",
    "weight_basis": "race-ready with spares, tools and full fuel, without driver and co-driver "
                    "(the page also says 'without fuel' - confirm with AORC)",
    "materials": {"allowed": [MILD_SEAMLESS, MILD_DOM, ALLOY_4130], "ref": "TR34",
                  "spec": "seamless 4130 chromoly or ASTM 1018/1026 CDS/DOM; no aluminium or other "
                  "non-ferrous"},
    "member_class": {r: "primary" for r in ("main_hoop", "front_hoop", "lateral_hoop", "halo",
                                            "longitudinal", "backstay", "main_diagonal", "door_bar",
                                            "a_pillar", "windscreen_pillar", "lateral_half")},
    "default_class": "secondary", "wall_tol_in": 0.010,
    "sizes": _AORC_SIZES,
    "bend": {"min_clr_d": 3.0, "mandrel": True, "ref": "TR34 bends"},
    "required": [
        {"id": "hoops", "title": "Front and rear hoop (top of cage to floor) or two side lateral hoops",
         "ref": "TR34 design", "options": [{"main_hoop": 1, "front_hoop": 1}, {"lateral_hoop": 2},
                                           {"main_hoop": 1, "a_pillar": 2, "halo": 1}]},
        {"id": "top", "title": "Two interconnecting top bars", "ref": "TR34 design",
         "options": [{"longitudinal": 2}, {"lateral_hoop": 2}, {"halo": 1}]},
        {"id": "rear", "title": "Two rear down braces", "ref": "TR34 design", "options": [{"backstay": 2}]},
        {"id": "diag", "title": "One diagonal brace", "ref": "TR34 design",
         "options": [{"main_diagonal": 1}, {"backstay_diagonal": 1}]},
        {"id": "x6000", "title": "Over 6,000 lb: X bracing in the upper/lower B-pillar planes and the "
         "roof plane", "ref": "TR34 >6000 lb", "options": [{"main_diagonal": 2, "roof_bar": 2}],
         "min_weight_lb": 6001},
    ],
    "geometry": [
        {"type": "single_piece", "roles": ["main_hoop", "front_hoop", "lateral_hoop"], "ref": "TR34 design"},
        {"type": "backstay_from_vertical", "min_deg": 30.0, "ref": "TR34 gussets"},
        {"type": "diagonal_from_vertical", "min_deg": 30.0, "ref": "TR34 gussets"},
        {"type": "helmet_clearance", "min_mm": 3 * IN, "ref": "TR34 helmet"},
        {"type": "feet", "min": 4, "ref": "TR34 design"},
    ],
    "plates": {"ref": "TR34 mounting", "bolted_t_mm": 0.187 * IN, "bolted_backing": True,
               "min_bolt_mm": 3 / 8 * IN, "min_grade": "8", "body_mount_bolted": True},
    "gussets": {"ref": "TR34 gussets", "min_t_mm": 0.125 * IN, "min_leg_mm": 3 * IN, "required": True},
    "checklist": [
        chk("weld", "Welds AWS D1.1 ch. 10, full penetration, 360 deg, no undercut; no oxy-acetylene "
            "brazing or welding (magnetic particle / dye penetrant recommended)", "TR34 material"),
        chk("converge", "Centrelines of all required tubes converge at intersections", "TR34 design"),
        chk("sidebar", "No stock steel doors: >= 1 side bar per side, parallel to the ground, cage size; "
            "side opening <= 370 sq in", "TR34 design"),
        chk("pillar", "Hoop ending at an elbow/door bar: lower A/B pillar in cage tube size", "TR34 design"),
        chk("pad", "Padding wherever a helmet may contact", "TR34 helmet"),
        chk("body", "Cab/body-mounted cage bolted through with 3/16 in doublers each side (not welded to "
            "the body)", "TR34 mounting"),
        chk("gus_all", "Gussets at all main intersections incl. diagonal and rear down braces "
            "(0.125 x 3 x 3 in plate, formed tube or tube gusset)", "TR34 gussets"),
    ],
    "bonus": ["door_bar", "roof_bar", "windscreen_pillar", "dash_bar"],
}

# ---------------------------------------------------------------------------
# NHRA 2026 General Regulations 4:10 roll bar / 4:11 roll cage
# ---------------------------------------------------------------------------

_NHRA_CHECK_COMMON = [
    chk("weld", "Chromoly / Docol R8 TIG welded; mild steel MIG or TIG; no slag or porosity; no "
        "grinding of welds", "4:10"),
    chk("pad", "Padding where the helmet may contact (1/4 in compression or SFI 45.1; SFI 45.1 at "
        "9.99 (*6.39) and quicker)", "4:10 / 4:11"),
]

NHRA_BAR = {
    "id": "nhra-2026-rollbar", "body": "NHRA", "short": "NHRA roll bar",
    "title": "General Regulations 4:10 roll bar", "edition": "2026 rulebook (digital release)",
    "source": NHRA_URL, "confidence": "partial", "scope": "rollbar", "units": "in",
    "weight_basis": "tubing by member, not vehicle weight",
    "note": "The e.t. / speed thresholds that make a roll bar mandatory were not in the readable part "
            "of the document - confirm them in GR 4:10.",
    "materials": {"allowed": [MILD_SEAMLESS, MILD_DOM, MILD_ERW, ALLOY_4130, DOCOL], "ref": "4:10"},
    "member_class": {"main_hoop": "main", "backstay": "main", "harness_bar": "codeA",
                     "door_bar": "codeA"},
    "default_class": None,
    "sizes": [size("main", [(1.75, 0.118)], mat="mild", ref="4:10"),
              size("main", [(1.75, 0.083)], mat="alloy", ref="4:10"),
              size("codeA", [(1.25, 0.118)], mat="mild", ref="4:10"),
              size("codeA", [(1.25, 0.065)], mat="alloy", ref="4:10")],
    "required": [
        {"id": "main", "title": "Main roll bar hoop", "ref": "4:10", "options": [{"main_hoop": 1}]},
        {"id": "rear", "title": "Rear braces (same size as the hoop), welded to the hoop", "ref": "4:10",
         "options": [{"backstay": 2}]},
        {"id": "side", "title": "Driver-side sidebar (midway between shoulder and elbow)", "ref": "4:10",
         "options": [{"door_bar": 1}], "per_side_driver": 1},
        {"id": "cross", "title": "Crossbar for seat bracing / shoulder harness", "ref": "4:10",
         "options": [{"harness_bar": 1}]},
    ],
    "geometry": [
        {"type": "hoop_behind_helmet", "max_mm": 6 * IN, "ref": "4:10"},
        {"type": "helmet_below_top", "role": "main_hoop", "min_mm": 3 * IN, "alt_roof_mm": 1 * IN,
         "ref": "4:10"},
        {"type": "backstay_below_top", "max_mm": 5 * IN, "ref": "4:10"},
        {"type": "harness_height", "max_above_mm": 0.0, "max_below_mm": 4 * IN, "ref": "4:10"},
    ],
    "plates": {"ref": "4:10 (unibody, stock floor)", "plate_in": (6, 6, 0.125), "both_sides": True,
               "min_bolts": 4, "min_bolt_mm": 3 / 8 * IN},
    "checklist": _NHRA_CHECK_COMMON + [
        chk("width", "Hoop at least as wide as the driver's shoulders or within 1 in of the door",
            "4:10"),
        chk("frame", "OEM frame: bar welded or bolted to the frame (frame connectors on unibody are not "
            "a frame)", "4:10"),
    ],
    "bonus": [],
}

NHRA_CAGE = {
    "id": "nhra-2026-cage", "body": "NHRA", "short": "NHRA cage (full-bodied)",
    "title": "General Regulations 4:11 roll cage - full-bodied, 8.50 e.t. and slower",
    "edition": "2026 rulebook (digital release)", "source": NHRA_URL, "confidence": "partial",
    "scope": "cage", "units": "in", "weight_basis": "tubing by member code, not vehicle weight",
    "note": "Member-to-code assignment follows the rulebook illustrations, which were not readable "
            "here: main hoop = code A; other members must meet at least code B-3 - verify each code "
            "against the illustration. 8.49 and quicker or over 180 mph: SFI chassis spec applies.",
    "materials": {"allowed": [MILD_SEAMLESS, MILD_DOM, MILD_ERW, ALLOY_4130, DOCOL], "ref": "4:11"},
    "member_class": {"main_hoop": "A", "door_bar": "A", "rocker_bar": "A"},
    "default_class": "B3",
    "sizes": [size("A", [(1.625, 0.118)], mat="mild", ref="4:11"),
              size("A", [(1.625, 0.083)], mat="alloy", ref="4:11"),
              size("B3", [(1.25, 0.118)], mat="mild", ref="4:11"),
              size("B3", [(1.25, 0.049)], mat="alloy", ref="4:11")],
    "required": [
        {"id": "main", "title": "Main hoop", "ref": "4:11", "options": [{"main_hoop": 1}]},
        {"id": "rear", "title": "Rear braces", "ref": "4:11", "options": [{"backstay": 2}]},
    ],
    "geometry": [
        {"type": "backstay_from_vertical", "min_deg": 30.0, "ref": "4:11"},
        {"type": "uprights_vertical", "max_deg": 30.0, "ref": "4:11"},
        {"type": "hoop_behind_helmet", "max_mm": None, "ref": "4:11"},
    ],
    "checklist": _NHRA_CHECK_COMMON + [
        chk("et", "Full-bodied 8.49 and quicker or over 180 mph: SFI chassis spec (25.x) instead", "4:11"),
        chk("notch", "Joints notched with minimum clearance; no crushed tubes or butt welds to plates",
            "4:11"),
        chk("sleeve", "Butt welds reinforced (sleeve and rosette welds)", "4:11"),
        chk("rocker", "Modified floor / rocker within the uprights: rocker bar 1-5/8 x .083 CM / .118 MS "
            "below and outside the driver's legs", "4:11"),
        chk("sidegus", "Side diagonal > 5 in from forward support or main hoop: 1-5/8 x .083 CM / .118 MS "
            "brace/gusset", "4:11"),
        chk("dash", "OEM firewall modified > 1 sq ft: lower windshield/dash bar 1-1/4 x .058 CM / .118 MS",
            "4:11"),
        chk("dbar", "Main hoop not welded to the frame: D-bars 1-1/4 x .058 CM / .118 MS", "4:11"),
        chk("swing", "Swing-out side bars: 1-5/8 x .083 CM / .118 MS, 3/8 in pins in double shear within "
            "8 in of the hoop verticals", "4:11"),
        chk("gus", "Plate gussets 1-3/4 x 1-3/4 x .110 in (may replace <= 25 % of weld); tube gussets "
            "3/4 x .049 CM / .118 MS >= 4 in only in the OEM roof area", "4:11"),
        chk("plating", "No chassis plating (7.49 and quicker built after 1/1/99, all cars after 1/1/03)",
            "4:11"),
        chk("recert", "Chassis recertified every 3 years (unless class says otherwise)", "4:11"),
    ],
    "bonus": [],
}

# ---------------------------------------------------------------------------
# Motorsport Australia Technical Appendix Schedule J (2026)
# ---------------------------------------------------------------------------

MA_J = {
    "id": "ma-schedule-j-2026", "body": "Motorsport Australia", "short": "MA Schedule J",
    "title": "Technical Appendix Schedule J - safety cage structures (Type 3)",
    "edition": "2026, last updated 01/01/2026", "source": MA_URL, "confidence": "rulebook",
    "scope": "cage", "units": "mm", "weight_basis": "vehicle mass (feet plate table J-3 only)",
    "materials": {"allowed": [MILD_SEAMLESS], "verify": [MILD_DOM], "ref": "4.1(d) / 8.4 / 8.5",
                  "spec": "unalloyed carbon steel C <= 0.3 %, Mn <= 1.7 %, other <= 0.6 %, "
                  "Rm >= 350 N/mm2; only listed materials (Art. 8.4 / 8.5) from 1 Jan 2026"},
    "member_class": {"main_hoop": "primary", "lateral_hoop": "primary"},
    "sizes": [size("primary", [(44.45, 2.5), (50, 2.0), (44.45, 2.413), (50.8, 2.108)], ref="8.2 Table J-1"),
              size("secondary", [(38, 2.5), (40, 2.0)], equiv=[(38.1, 2.413), (40.64, 2.108)], ref="8.2 Table J-1")],
    "bend": {"min_clr_d": 3.0, "ovality": 0.9, "cold": True, "ref": "9"},
    "required": [
        {"id": "basic", "title": "Type 3 basic structure", "ref": "12.1",
         "options": [{"main_hoop": 1, "lateral_half": 2, "dash_bar": 1, "backstay": 2},
                     {"main_hoop": 1, "front_hoop": 1, "longitudinal": 2, "backstay": 2},
                     {"lateral_hoop": 2, "rear_transverse": 1, "dash_bar": 1, "backstay": 2},
                     {"main_hoop": 1, "halo": 1, "a_pillar": 2, "backstay": 2}]},
        {"id": "diag", "title": "Continuous main roll bar diagonal (double diagonal J-7 for "
         "multi-occupant)", "ref": "12.3(a)", "options": [{"main_diagonal": 1}], "multi_occupant": 2},
        {"id": "doors", "title": "Door bars each side (off-road, State race and rally and above; "
         "two per side State Rally Championship and above)", "ref": "12.3(b)",
         "options": [{"door_bar": 2}], "per_side": 1},
        {"id": "roof", "title": "Roof reinforcement (off-road, National race, State rally and above)",
         "ref": "12.3(c)", "options": [{"roof_bar": 1}], "severity": "WARN"},
    ],
    "geometry": [
        {"type": "hoop_vertical", "role": "main_hoop", "max_deg": 10.0, "ref": "2.3"},
        {"type": "hoop_planar", "role": "main_hoop", "max_mm": 6.0, "ref": "2.3"},
        {"type": "single_piece", "roles": ["main_hoop"], "ref": "2.3"},
        {"type": "front_leg_rearward", "roles": ["lateral_hoop", "lateral_half", "front_hoop"],
         "max_deg": 10.0, "ref": "2.5 / 12.1(b)"},
        {"type": "backstay_from_vertical", "min_deg": 30.0, "max_deg": 60.0, "ref": "12.1(c)(i)(D)"},
        {"type": "backstay_from_bend", "max_mm": 100.0, "ref": "12.1(c)(i)(D)"},
        {"type": "straight_members", "roles": ["backstay", "main_diagonal"], "ref": "12.1(c) / 12.3(a)(i)"},
        {"type": "diagonal_fia", "upper_mm": 100.0, "lower_mm": 100.0, "ref": "12.3(a)"},
        {"type": "door_height", "mode": "attach_max_half", "ref": "12.3(b)(iv)"},
        {"type": "junction_ends", "roles": ["roof_bar"], "max_mm": 100.0, "ref": "12.3(c)(iii)"},
        {"type": "windscreen_pillar", "max_bend_deg": 20.0, "upper_mm": 100.0, "lower_mm": 100.0,
         "ref": "12.3(d)"},
        {"type": "feet", "min": 6, "ref": "12.1 / 18.1"},
        {"type": "helmet_below_top", "role": "main_hoop", "min_mm": 50.0, "open_only": True,
         "ref": "13.1(b)(i)"},
        {"type": "helmet_line", "min_mm": 50.0, "open_only": True, "ref": "13.1(b)(ii)(C)"},
        {"type": "cage_extent", "front_mm": 0.0, "rear_mm": 0.0, "ref": "17(a)"},
    ],
    "plates": _FIA_PLATES | {"ref": "18.2 / 18.3", "national_table": [
        (700, 65.0, 55.0), (1150, 75.0, 65.0), (None, 100.0, 75.0)], "counterplate_cm2": 45.0},
    "gussets": {"ref": "2.15 / 15(a)", "min_t_mm": 1.0, "leg_min_d": 2.0, "leg_max_d": 4.0,
                "min_per_junction": 2},
    "checklist": [
        chk("weld", "Full perimeter, full penetration welds (gas-shielded arc preferred)", "10"),
        chk("pad", "Helmet-contact padding FIA 8857-2001 Type A (international) / SFI 45.1 (national)",
            "11.1(a)"),
        chk("reg", "Cage registered (log book after 31 Dec 2000) and identification plate fitted",
            "5(b) / 6(e)"),
        chk("dismount", "Dismountable joints (J-47, J-50, J-53, J-56, J-57) not used on cages registered "
            "after 31 Dec 2024; <= 4 roof-level removable connections", "16(d) / 12.1(b)(v)"),
        chk("xgus", "Door bar X-joints and roof X-joints reinforced by two gussets", "12.3(b)(vi) / 12.3(c)(v)"),
        chk("wpa", "Windscreen pillar reinforcement each side if dimension A > 200 mm", "12.3(d)"),
        chk("aperture", "Door side projection (J-59): A >= 300 mm, B <= 250 mm, C <= 300 mm, E <= H/2",
            "17(d)"),
        chk("bush", "Holes through tubes: bush wall >= tube wall, fully welded both exits", "15(c)"),
        chk("arb", "Connections to rear anti-roll bar anchorages <= 30 x 1.5 mm tube", "17(b)"),
    ],
    "bonus": ["roof_bar", "windscreen_pillar", "backstay_diagonal", "door_bar"],
}

# ---------------------------------------------------------------------------
# Motorsport UK NCR 2026, Ch. 7 App. 3 ROPS (partial)
# ---------------------------------------------------------------------------

MSUK = {
    "id": "msuk-ncr-2026", "body": "Motorsport UK", "short": "Motorsport UK ROPS",
    "title": "National Competition Rules Ch. 7 App. 3 - Roll Over Protection Systems",
    "edition": "NCR 2026", "source": MSUK_URL, "confidence": "partial", "scope": "cage", "units": "mm",
    "weight_basis": "not weight based",
    "note": "Only the dimension, material and prohibition clauses were readable. The ASN aligns with "
            "FIA ROPS regulations; geometry here follows FIA 253-8 - confirm against App. 3 and "
            "App. 13 diagrams.",
    "materials": {"allowed": [MILD_SEAMLESS], "ref": "App. 3 Art. 23.4 / 26",
                  "spec": "cold drawn seamless carbon steel 350 N/mm2; aluminium alloy cages prohibited"},
    "member_class": {"main_hoop": "primary", "lateral_hoop": "primary"},
    "sizes": [size("primary", [(45, 2.5), (50, 2.0)], equiv=[(44.45, 2.413), (50.8, 2.108)], ref="App. 3 (min. dimensions)"),
              size("secondary", [(38, 2.5), (40, 2.0)], equiv=[(38.1, 2.413), (40.64, 2.108)], ref="App. 3 (min. dimensions)")],
    "bend": {"min_clr_d": 3.0, "ref": "FIA 253-8.3.3 (aligned)"},
    "required": _FIA_REQUIRED[:2],
    "geometry": _FIA_GEOM[:3] + [{"type": "feet", "min": 6, "ref": "App. 3"}],
    "checklist": [
        chk("heat", "Heat-treated steel welded per the tube maker's instructions", "App. 3 Art. 18.3"),
        chk("reinf", "Bend/junction reinforcing tube ends no more than half-way along the members",
            "App. 3 Art. 14.2"),
        chk("cert", "ROPS certificate copies (drawing, photos, maker declaration) for scrutineers",
            "App. 3 Art. 21"),
    ],
    "bonus": ["roof_bar", "door_bar", "windscreen_pillar"],
}

# ---------------------------------------------------------------------------
# American Rally Association RTR (partial)
# ---------------------------------------------------------------------------

ARA = dict(FIA_253)
ARA.update({
    "id": "ara-rtr", "body": "ARA", "short": "ARA rally",
    "title": "Rally Technical Rules 2.2 - roll cage (FIA 253-8 geometry)",
    "edition": "RTR 2023 through Bulletin 2023-8, padding per Bulletin 2024-8", "source": ARA_URL,
    "confidence": "partial",
    "note": "Main-element and optional sizes and the DOM / Docol R8 allowance are from the Frog Racing "
            "summary of the ARA RTR (" + FROG_URL + "); the RTR itself could not be read here. "
            "Geometry checks use FIA 253-8 (2020).",
    "units": "in",
    "materials": {"allowed": [MILD_SEAMLESS, MILD_DOM, DOCOL], "homologated_extra": [ALLOY_4130, ALLOY_T45],
                  "ref": "RTR 2.2", "spec": "DOM or Docol R8; FIA homologated cages (may be T45)"},
    "member_class": {"main_hoop": "primary", "lateral_hoop": "primary", "front_hoop": "primary",
                     "a_pillar": "primary", "backstay": "primary", "longitudinal": "primary"},
    "sizes": [size("primary", [(1.75, 0.095)], ref="RTR 2.2 (main elements)"),
              size("secondary", [(1.5, 0.095)], ref="RTR 2.2 (optional elements)")],
    "checklist": _FIA_CHECKS[:1] + [
        chk("pad", "Padding FIA 8857-2001 Type A or SFI 45.1", "RTR 2.2.3 (Bulletin 2024-8)"),
        chk("log", "Tube wall checked at logbook issue (ultrasonic or drilled hole)", "RTR 2.2"),
        chk("bolt", "Bolt-in cages: see Bulletin 2024-8 on bolted-together members", "Bulletin 2024-8"),
    ] + _FIA_CHECKS[2:6],
})

PACKS = {p["id"]: p for p in (FIA_253, FIA_283, FD_PRO, FD_PROSPEC, SCCA_TT_CAGE, SCCA_TT_BAR, NASA_CCR,
                              AORC, NHRA_BAR, NHRA_CAGE, MA_J, MSUK, ARA)}

# bodies the Frog Racing assessment tool lists that are not built in, and why
NOT_INCLUDED = {
    "NASA Rally Sport GRR 3.7": "official section not readable here (GRR is based on FIA / MotorSport NZ)",
    "CARS / CRC (Canada)": "rulebook not obtained",
    "FFSA": "rulebook not obtained",
    "OMAE": "rulebook not obtained",
    "SCCA GCR 9.4 (road racing)": "current GCR section not readable here; SCCA TT packs reference it",
}


def get_pack(pid):
    if pid not in PACKS:
        raise KeyError(f"unknown rule pack '{pid}'. Known: {', '.join(PACKS)}")
    return PACKS[pid]


def pack_choices():
    return [(p["id"], f"{p['body']} - {p['short']} ({p['edition']})") for p in PACKS.values()]
