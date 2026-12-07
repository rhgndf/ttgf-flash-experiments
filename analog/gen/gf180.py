"""Small layout toolkit for GF180MCU-D on top of klayout.db.

Coordinates are in microns (floats) and are snapped to the 5 nm manufacturing
grid. Everything is drawn as rectangles; that keeps DRC behaviour predictable.
"""
import klayout.db as db

DBU = 0.001
GRID = 0.005

# GDS layer/datatype pairs (from the PDK's layers_def.drc)
L = {
    "COMP": (22, 0),
    "DNWELL": (12, 0),
    "NWELL": (21, 0),
    "LVPWELL": (204, 0),
    "DUALGATE": (55, 0),
    "POLY": (30, 0),
    "NPLUS": (32, 0),
    "PPLUS": (31, 0),
    "SAB": (49, 0),
    "RESISTOR": (62, 0),
    "RES_MK": (110, 5),
    "CONT": (33, 0),
    "M1": (34, 0),
    "V1": (35, 0),
    "M2": (36, 0),
    "V2": (38, 0),
    "M3": (42, 0),
    "V3": (40, 0),
    "M4": (46, 0),
    "M1_LBL": (34, 10),
    "M2_LBL": (36, 10),
    "M3_LBL": (42, 10),
    "M4_LBL": (46, 10),
    "POLY_LBL": (30, 10),
    "COMP_LBL": (22, 10),
    "PR_BNDRY": (0, 0),
    "V5_XTOR": (112, 1),
    "MOS_CAP_MK": (166, 5),
}

# Design rules used by the generators (LV = 3.3 V devices, MV = 6 V devices)
R = dict(
    co=0.22,          # contact size
    co_sp=0.25,       # contact spacing
    co_enc_comp=0.07,
    co_enc_poly=0.07,
    co_gate=0.15,     # contact on COMP to gate poly
    pco_comp=0.17,    # poly contact to COMP
    m1_w=0.23, m1_sp=0.23,
    m1_enc_co=0.06,   # use end-of-line overlap everywhere (safe)
    v1=0.26, v1_sp=0.26,
    m1_enc_v1=0.06,
    m2_w=0.28, m2_sp=0.28,
    m2_enc_v1=0.06,
    v2=0.26, v2_sp=0.26,
    m2_enc_v2=0.06,
    m3_w=0.28, m3_sp=0.28,
    m3_enc_v2=0.06,
    v3=0.26, v3_sp=0.26,
    m3_enc_v3=0.06,
    m4_w=0.28, m4_sp=0.28,
    m4_enc_v3=0.06,
    poly_w=0.18, poly_sp=0.24, poly_endcap=0.22, poly_comp=0.1,
    lgate_lv=0.28, lgate_mv=0.70,
    comp_w_lv=0.22, comp_sp_lv=0.28, comp_w_mv=0.30, comp_sp_mv=0.36,
    nw_enc_pcomp_lv=0.43, nw_enc_pcomp_mv=0.60,
    nw_enc_ncomp_lv=0.12, nw_enc_ncomp_mv=0.16,
    nw_ncomp_lv=0.43, nw_ncomp_mv=0.60,
    nw_pcomp_lv=0.12, nw_pcomp_mv=0.16,
    nw_w=0.86, nw_sp_lv=1.4, nw_sp_mv=1.7,
    imp_enc_comp=0.16, imp_enc_gate=0.23, imp_w=0.4,
    dv_enc_comp=0.24, dv_enc_poly=0.4, dv_comp=0.24,
)


def _fit(a, b, s, sp):
    """(n, start, length) of as many s-wide cuts at spacing sp as fit in a..b,
    centred."""
    n = max(1, int((b - a + sp) // (s + sp)))
    total = n * s + (n - 1) * sp
    return n, (a + b) / 2 - total / 2, total


def col_span(y1, y2):
    """(n, m1_lo, m1_hi) of a contact column placed by Cell.contact_col(y1, y2)."""
    n, y0, total = _fit(y1, y2, R["co"], R["co_sp"])
    return n, y0 - 0.06, y0 + total + 0.06


def snap(v):
    return round(v / GRID) * GRID


def um(v):
    """micron float -> integer DBU on grid"""
    return int(round(snap(v) / DBU))


class Cell:
    """Thin wrapper around a klayout Cell with micron-based drawing helpers."""

    def __init__(self, layout, name):
        self.ly = layout
        self.c = layout.create_cell(name)
        self.name = name

    def li(self, lname):
        ln, dt = L[lname]
        return self.ly.layer(ln, dt)

    def rect(self, lname, x1, y1, x2, y2):
        if x1 > x2:
            x1, x2 = x2, x1
        if y1 > y2:
            y1, y2 = y2, y1
        self.c.shapes(self.li(lname)).insert(db.Box(um(x1), um(y1), um(x2), um(y2)))

    def rect_c(self, lname, cx, cy, w, h):
        self.rect(lname, cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)

    def label(self, lname, text, x, y):
        self.c.shapes(self.li(lname)).insert(db.Text(text, db.Trans(um(x), um(y))))

    def pin(self, metal, text, x1, y1, x2, y2):
        """Drawn metal + label shape (GF180 uses datatype 10 for pin labels)."""
        self.rect(metal, x1, y1, x2, y2)
        self.pin_label(metal, text, (x1, y1, x2, y2))

    def pin_label(self, metal, text, box):
        """Label shape over an existing metal box, text at its centre."""
        x1, y1, x2, y2 = box
        self.rect(metal + "_LBL", x1, y1, x2, y2)
        self.label(metal + "_LBL", text, (x1 + x2) / 2, (y1 + y2) / 2)

    def place(self, other, x=0.0, y=0.0, mirror_x=False, rot=0):
        """Place `other` (Cell) with optional mirror about the x axis."""
        t = db.Trans(rot // 90, mirror_x, um(x), um(y))
        self.c.insert(db.CellInstArray(other.c.cell_index(), t))

    def place_array(self, other, x, y, nx, ny, px, py):
        self.c.insert(
            db.CellInstArray(
                other.c.cell_index(),
                db.Trans(um(x), um(y)),
                db.Vector(um(px), 0),
                db.Vector(0, um(py)),
                nx,
                ny,
            )
        )

    def bbox(self):
        b = self.c.bbox()
        return (b.left * DBU, b.bottom * DBU, b.right * DBU, b.top * DBU)

    # ---- composite primitives -------------------------------------------------
    def contact(self, cx, cy, m1=True, m1_ext=(0.06, 0.06)):
        """Single contact with M1 landing. m1_ext = (x overlap, y overlap)."""
        s = R["co"]
        self.rect_c("CONT", cx, cy, s, s)
        if m1:
            self.rect_c("M1", cx, cy, s + 2 * m1_ext[0], s + 2 * m1_ext[1])

    def via1(self, cx, cy, m1=True, m2=True, horiz_m2=False):
        s = R["v1"]
        self.rect_c("V1", cx, cy, s, s)
        e = R["m1_enc_v1"]
        if m1:
            self.rect_c("M1", cx, cy, s + 2 * e, s + 2 * e)
        if m2:
            self.rect_c("M2", cx, cy, s + 2 * e, s + 2 * e)

    def via2(self, cx, cy, m2=True, m3=True):
        s = R["v2"]
        self.rect_c("V2", cx, cy, s, s)
        e = R["m2_enc_v2"]
        if m2:
            self.rect_c("M2", cx, cy, s + 2 * e, s + 2 * e)
        if m3:
            self.rect_c("M3", cx, cy, s + 2 * e, s + 2 * e)

    def via3(self, cx, cy, m3=True, m4=True):
        s = R["v3"]
        self.rect_c("V3", cx, cy, s, s)
        e = R["m3_enc_v3"]
        if m3:
            self.rect_c("M3", cx, cy, s + 2 * e, s + 2 * e)
        if m4:
            self.rect_c("M4", cx, cy, s + 2 * e, s + 2 * e)

    def contact_row(self, x1, x2, cy, m1=True):
        """As many contacts as fit between x1..x2 (contact edges) at height cy."""
        s, sp = R["co"], R["co_sp"]
        n, x0, total = _fit(x1, x2, s, sp)
        for i in range(n):
            cx = x0 + s / 2 + i * (s + sp)
            self.rect_c("CONT", cx, cy, s, s)
        if m1:
            self.rect("M1", x0 - 0.06, cy - s / 2 - 0.06, x0 + total + 0.06, cy + s / 2 + 0.06)
        return n

    def contact_col(self, cx, y1, y2, m1=True, mw=0.34):
        """Contacts between y1..y2 (contact edges) at x=cx; M1 strip of width mw
        (>= 0.32: 0.05 side overlap needs the 0.06 end-of-line overlap, CO.6b)."""
        s, sp = R["co"], R["co_sp"]
        n, y0, total = _fit(y1, y2, s, sp)
        for i in range(n):
            cy = y0 + s / 2 + i * (s + sp)
            self.rect_c("CONT", cx, cy, s, s)
        if m1:
            self.rect("M1", cx - mw / 2, y0 - 0.06, cx + mw / 2, y0 + total + 0.06)
        return n

    def via_row(self, via, x1, x2, cy, lo=None, hi=None, enc=0.06):
        """Row of vias (V1/V2/V3) between x1..x2 at cy with landing metals."""
        s, sp = R["v1"], R["v1_sp"]            # the same for V2 and V3
        n, x0, total = _fit(x1, x2, s, sp)
        for i in range(n):
            self.rect_c(via, x0 + s / 2 + i * (s + sp), cy, s, s)
        for m in (lo, hi):
            if m:
                self.rect(m, x0 - enc, cy - s / 2 - enc, x0 + total + enc, cy + s / 2 + enc)
        return n

    def via_col(self, via, cx, y1, y2, lo=None, hi=None, enc=0.06):
        """Column of vias between y1..y2 at cx with landing metals."""
        s, sp = R["v1"], R["v1_sp"]
        n, y0, total = _fit(y1, y2, s, sp)
        for i in range(n):
            self.rect_c(via, cx, y0 + s / 2 + i * (s + sp), s, s)
        for m in (lo, hi):
            if m:
                self.rect(m, cx - s / 2 - enc, y0 - enc, cx + s / 2 + enc, y0 + total + enc)
        return n


def new_layout():
    ly = db.Layout()
    ly.dbu = DBU
    return ly


def write(layout, path):
    opt = db.SaveLayoutOptions()
    opt.format = "GDS2"
    layout.write(path, opt)
