"""Direction <-> equirectangular mapping and resampling for cube-face reprojection."""
import math

import numpy as np
from PIL import Image


def _dir_f(lx, ly): return (lx, ly, -0.5)
def _dir_b(lx, ly): return (-lx, ly, 0.5)
def _dir_l(lx, ly): return (-0.5, ly, -lx)
def _dir_r(lx, ly): return (0.5, ly, lx)
def _dir_u(lx, ly): return (lx, 0.5, ly)
def _dir_d(lx, ly): return (lx, -0.5, -ly)

FACE_DIRS = {'f': _dir_f, 'b': _dir_b, 'l': _dir_l,
             'r': _dir_r, 'u': _dir_u, 'd': _dir_d}


def dir_to_uv(v, W, H):
    """Direction (x,y,z) -> float source-pixel coords (u right, v down). North pole = top.

    The vector is normalized first: FACE_DIRS returns points on the face PLANE
    (|v| != 1), so lat must be asin(vy/|v|) to agree with render_face_into."""
    x, y, z = v
    nrm = math.sqrt(x * x + y * y + z * z)
    if nrm == 0.0:
        return (W / 2.0, H / 2.0)
    x, y, z = x / nrm, y / nrm, z / nrm
    lon = math.atan2(x, -z)                      # (-pi, pi]
    lat = math.asin(max(-1.0, min(1.0, y)))      # (-pi/2, pi/2)
    u = W / 2.0 + lon * W / (2.0 * math.pi)
    u -= math.floor(u / W) * W                   # wrap into [0, W)
    vpx = H / 2.0 - lat * H / math.pi
    return u, max(0.0, min(float(H), vpx))


def face_source_window(face, S, W, H):
    """Int bounding box (x0,y0,x1,y1) of source pixels needed to render `face` (+2 px margin).

    COMPUTED, not hardcoded: sample the face direction field on a 33x33 grid and take
    min/max in u (seam-aware via unwrapping around the median) and v. Exact coverage
    facts this produces: each side face spans yaw +-45deg only -> e.g. front = u/W [0.375,
    0.625], v/H [0.25, 0.75]; up/down faces span ALL longitudes (pole wrap) and lat
    [asin(1/sqrt(3)) ~= 35.26deg .. 90deg] -> u-window = full width, v in [0, ~0.304H]
    (u) or [~0.696H, H] (d)."""
    fn = FACE_DIRS[face]
    n = 32
    raw_u, vs = [], []
    for i in range(n + 1):
        for j in range(n + 1):
            lx = -0.5 + (i / n)
            ly = 0.5 - (j / n)                    # row 0 = top -> local y from +0.5 down to -0.5
            u, v = dir_to_uv(fn(lx, ly), W, H)
            raw_u.append(u); vs.append(v)
    # unwrap u around the median so seam-crossing faces (l/b/u/d edges) don't split min/max
    med = sorted(raw_u)[len(raw_u) // 2]
    us_unwrapped = [u + W * round((med - u) / W) for u in raw_u]
    ulo, uhi = min(us_unwrapped), max(us_unwrapped)
    vlo, vhi = min(vs), max(vs)
    margin = 2.0
    # Full-width window when the face's u-band wraps over the seam (u/d span all longitudes;
    # 'b' band straddles u=0 and appears as ulo < 0 after median-unwrapping).
    crosses_seam = (uhi - ulo) > W * 0.75 or ulo < -margin
    if crosses_seam:
        x0, x1 = 0, int(W)
    else:
        x0 = max(0, int(math.floor(ulo - margin)))
        x1 = min(int(W), int(math.ceil(uhi + margin)))
    y0 = max(0, int(math.floor(vlo - margin)))
    y1 = min(int(H), int(math.ceil(vhi + margin)))
    return (x0, y0, x1, y1)


_LINF = {
    # v(lx, ly) = (a_x*lx + b_x,  a_y*ly + b_y,  a_z*lx + b_z*ly + c_z), face plane offset -0.5:
    'f': ((1.0, 0.0), (1.0, 0.0), (0.0, 0.0, -0.5)),
    'b': ((-1.0, 0.0), (1.0, 0.0), (0.0, 0.0, +0.5)),
    'l': ((0.0, -0.5), (1.0, 0.0), (-1.0, 0.0, 0.0)),
    'r': ((0.0, +0.5), (1.0, 0.0), (+1.0, 0.0, 0.0)),
    'u': ((1.0, 0.0), (0.0, +0.5), (0.0, +1.0, 0.0)),
    'd': ((1.0, 0.0), (0.0, -0.5), (0.0, -1.0, 0.0)),
}


def _cubic_w(t):
    """Normalized cardinal cubic B-spline; t is a float or numpy array.

    w(0)=2/3, w(+/-1)=1/6, support |t| < 2, non-negative, C2-continuous,
    partition of unity (sum over integer shifts == 1). Closed form from the
    B-spline/Irwin-Hall identity; verified against fine-grid convolution."""
    if isinstance(t, np.ndarray):
        a = np.abs(t)
        out = np.zeros_like(a)
        m1 = a <= 1.0
        am1 = a[m1]
        out[m1] = 0.5 * am1 ** 3 - am1 ** 2 + 2.0 / 3.0
        m2 = (a > 1.0) & (a < 2.0)
        am2 = a[m2]
        out[m2] = ((2.0 - am2) ** 3) / 6.0
        return out
    t = abs(t)
    if t <= 1.0:
        return 0.5 * t ** 3 - t * t + 2.0 / 3.0
    if t < 2.0:
        return ((2.0 - t) ** 3) / 6.0
    return 0.0


def downsample_ratio_for(face, S, W):
    """Worst-case source px per output px across the face (drives kernel choice).

    Samples the direction field on a 65x65 grid and takes the max over adjacent
    samples of min(|du|, W-|du|) / (S/n) along rows (u) and |dv| / (S/n) along
    columns (v). H is assumed exactly 2:1 (=W/2), which holds for our inputs."""
    H = int(round(W / 2.0))
    n = 64
    g = np.arange(n + 1, dtype=np.float64) / n
    LX, LY = np.meshgrid(-0.5 + g, 0.5 - g)          # rows: ly top->bottom; cols: lx left->right
    a_x, b_x = _LINF[face][0]
    a_y, b_y = _LINF[face][1]
    a_z, b_z, c_z = _LINF[face][2]
    vx = a_x * LX + b_x
    vy = a_y * LY + b_y
    vz = a_z * LX + b_z * LY + c_z
    lon = np.arctan2(vx, -vz)
    lat = np.arcsin(np.clip(vy / np.sqrt(vx * vx + vy * vy + vz * vz), -1.0, 1.0))
    u = (W / 2.0 + lon * W / (2.0 * math.pi)) % W
    vpx = H / 2.0 - lat * H / math.pi
    step_out = S / n                                  # output px between adjacent samples
    du_row = np.minimum(np.abs(np.diff(u, axis=1)), W - np.abs(np.diff(u, axis=1)))
    dv_col = np.abs(np.diff(vpx, axis=0))
    return float(max(du_row.max() / step_out, dv_col.max() / step_out, 1e-9))


def render_face_into(face, S, src_getter, W, H):
    """Render one face of size S into a new RGB PIL image (row 0 = top of face).

    src_getter(box) must return an 'RGB' PIL Image cropped to int box
    (x0,y0,x1,y1 exclusive), or a uint8 numpy array of shape (h, w, 3) covering
    that box, or None if the window is unavailable. The window comes from
    face_source_window, which returns full-width windows for seam-crossing faces;
    this function only reads within [wx0, wx1) x [wy0, wy1).

    Vectorized in row-strips of 256 rows (an XL face is S=16384: a pure-Python
    per-pixel loop would take hours; strips bound the transient float64 working
    arrays to ~STRIP*S*3*8 bytes). Peak memory = one uint8 source window + one
    uint8 output face + strip temporaries (~25% of the XL front-face window at
    STRIP=256), which keeps the whole tiler under the ~2600 MB RSS gate."""
    out_arr = np.zeros((S, S, 3), dtype=np.uint8)
    box_all = face_source_window(face, S, W, H)
    if box_all is None:
        return Image.fromarray(out_arr, 'RGB')
    win = src_getter(box_all)
    if win is None:
        return Image.fromarray(out_arr, 'RGB')
    wx0, wy0, wx1, wy1 = box_all
    if isinstance(win, np.ndarray):
        buf = win if (win.dtype == np.uint8 and win.flags['C_CONTIGUOUS']) \
            else np.ascontiguousarray(win, dtype=np.uint8)   # zero-copy for full-width views
    else:
        buf = np.asarray(win.convert('RGB'), dtype=np.uint8)   # uint8 bytes; numpy promotes on accumulation
    wh, ww, _ = buf.shape

    ratio = downsample_ratio_for(face, S, W)

    def to_window(u_arr, v_arr):
        """Image-space (float or int) lattice coords -> clamped window-local int index arrays."""
        if np.issubdtype(np.asarray(u_arr).dtype, np.integer):                # int fast path: skip rint/astype round-trip
            lu = np.clip(np.asarray(u_arr), 0, W - 1) - wx0
            lv = np.clip(np.asarray(v_arr), 0, H - 1) - wy0
            return np.clip(lu, 0, ww - 1).astype(np.int64), np.clip(lv, 0, wh - 1).astype(np.int64)
        ui = np.clip(np.rint(u_arr).astype(np.int64), 0, W - 1)
        vi = np.clip(np.rint(v_arr).astype(np.int64), 0, H - 1)
        lu = np.clip(ui - wx0, 0, ww - 1)
        lv = np.clip(vi - wy0, 0, wh - 1)
        return lu, lv

    a_x, b_x = _LINF[face][0]
    a_y, b_y = _LINF[face][1]
    a_z, b_z, c_z = _LINF[face][2]
    STRIP = 256
    lx2 = ((np.arange(S, dtype=np.float64)[None, :] + 0.5) / S - 0.5)              # (1, S); row-invariant, hoisted
    for rs in range(0, S, STRIP):
        re_ = min(S, rs + STRIP)
        ridx = np.arange(rs, re_)
        ly2 = (0.5 - (ridx[:, None] + 0.5) / S).astype(np.float64)                 # (stripH, 1); row 0 -> +y top
        lxg, lyg = np.broadcast_arrays(lx2, ly2)                                   # both (stripH, S)
        vx = a_x * lxg + b_x
        vy = a_y * lyg + b_y
        vz = a_z * lxg + b_z * lyg + c_z
        # Vectors are NOT unit length (plane offset -0.5): explicit normalization is
        # REQUIRED so that asin(vy/|v|) matches the scalar dir_to_uv convention.
        lon = np.arctan2(vx, -vz)
        lat = np.arcsin(np.clip(vy / np.sqrt(vx * vx + vy * vy + vz * vz), -1.0, 1.0))
        u = (W / 2.0 + lon * W / (2.0 * math.pi)) % W
        vpx = H / 2.0 - lat * H / math.pi
        if ratio > 4.0:
            lu, lv = to_window(u, vpx)
            out_arr[rs:re_] = buf[lv, lu]                                          # nearest (vectorized gather)
        else:
            # float32 accumulators: weights are non-negative with wsum ~= 1 (partition of
            # unity), so |acc| stays near the 0..255 range; f32 rel error ~6e-8 keeps the
            # rint result correct to <1 LSB. Halves transient bytes vs float64 and lets
            # numpy keep f32*u8 products in f32 (NEP50) with no temp upcast.
            acc = np.zeros((len(ridx), S, 3), dtype=np.float32)
            wsum = np.zeros((len(ridx), S), dtype=np.float32)
            ui0 = np.floor(u).astype(np.int64) - 1
            vi0 = np.floor(vpx).astype(np.int64) - 1
            for di in range(4):
                wx = _cubic_w(((ui0 + di) - u).astype(np.float32))                 # f32 kernel eval (weights <= 2/3)
                for dj in range(4):
                    w = wx * _cubic_w((vi0 + dj - vpx).astype(np.float32))        # f32 separable weights
                    if not np.any(w > 1e-9):
                        continue
                    lu, lv = to_window(np.clip(ui0 + di, 0, W - 1),                # int fast path in to_window
                                       np.clip(vi0 + dj, 0, H - 1))
                    acc += w[..., None] * buf[lv, lu]                             # f32 x u8 -> f32 (NEP50)
                    wsum += w
            vals = np.rint(acc / np.maximum(wsum, 1e-9)[..., None])
            out_arr[rs:re_] = np.clip(vals, 0, 255).astype(np.uint8)
    return Image.fromarray(out_arr, 'RGB')
