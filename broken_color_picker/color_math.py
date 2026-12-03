import math
from typing import NamedTuple, Tuple


RGB = Tuple[float, float, float]
HUE_STEPS = 360
BLEND_STEPS = 32
_EPSILON = 2e-7

# Linear sRGB/Oklab matrices: https://bottosson.github.io/posts/oklab/
_LMS_TO_RGB = (
    (4.0767416621, -3.3077115913, 0.2309699292),
    (-1.2684380046, 2.6097574011, -0.3413193965),
    (-0.0041960863, -0.7034186147, 1.7076147010),
)


class Oklch(NamedTuple):
    lightness: float
    chroma: float
    hue: float


class Swatch(NamedTuple):
    rgb: RGB
    lightness: float
    chroma: float
    limited: bool


class HueColumn(NamedTuple):
    direction: RGB
    top: Swatch
    bottom: Swatch

    def sample(self, blend: float) -> Swatch:
        if blend <= 0 or self.top == self.bottom:
            return self.top
        if blend >= 1:
            return self.bottom
        lightness = self.top.lightness + blend * (self.bottom.lightness - self.top.lightness)
        chroma = self.top.chroma + blend * (self.bottom.chroma - self.top.chroma)
        linear = _linear_rgb(self.direction, lightness, chroma)
        if not _in_gamut(linear):
            # Keep chroma increasing even if the shortcut crosses the gamut edge.
            fitted = _nearest_lightness(self.direction, lightness, chroma)
            if fitted is None:
                return _at_lightness(self.direction, lightness, chroma)
            lightness = fitted
            linear = _linear_rgb(self.direction, lightness, chroma)
        return _make_swatch(linear, lightness, chroma, False)


def _decode(value: float) -> float:
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _encode(value: float) -> float:
    value = min(1.0, max(0.0, value))
    return 12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055


def srgb_to_oklch(rgb: RGB) -> Oklch:
    """Convert encoded sRGB channels in [0, 1] to OKLCH."""
    r, g, b = map(_decode, rgb)
    if r == g == b:
        return Oklch(r ** (1 / 3), 0.0, 0.0)

    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    lightness = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s
    a = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    b = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    chroma = math.hypot(a, b)
    return Oklch(lightness, chroma, math.degrees(math.atan2(b, a)) % 360)


def _channel(coefficients, chroma: float) -> float:
    k0, k1, k2, k3 = coefficients
    return k0 + chroma * (k1 + chroma * (k2 + chroma * k3))


def _turning_points(coefficients):
    _, k1, k2, k3 = coefficients
    a, b = 3 * k3, 2 * k2
    if abs(a) < 1e-14:
        return (-k1 / b,) if abs(b) >= 1e-14 else ()
    discriminant = b * b - 4 * a * k1
    if discriminant <= 0:
        return ()
    q = -0.5 * (b + math.copysign(math.sqrt(discriminant), b))
    return q / a, k1 / q


def _crossing(coefficients, bound, lo, hi):
    increasing = _channel(coefficients, lo) < _channel(coefficients, hi)
    for _ in range(30):
        mid = (lo + hi) / 2
        if (_channel(coefficients, mid) < bound) == increasing:
            lo = mid
        else:
            hi = mid
    return lo, hi


def _gamut_intervals(channels, lower: float, upper: float):
    # A fixed-hue slice can be non-convex near pure blue.
    points = sorted({lower, upper, *(
        point
        for coefficients in channels
        for point in _turning_points(coefficients)
        if lower < point < upper
    )})
    for lower, upper in zip(points, points[1:]):
        lo, hi = lower, upper
        for coefficients in channels:
            start = _channel(coefficients, lo)
            end = _channel(coefficients, hi)
            if max(start, end) < 0 or min(start, end) > 1:
                break
            if not 0 <= start <= 1:
                _, lo = _crossing(coefficients, 0.0 if start < 0 else 1.0, lo, hi)
            if not 0 <= end <= 1:
                hi, _ = _crossing(coefficients, 0.0 if end < 0 else 1.0, lo, hi)
        else:
            yield lo, hi


def _hue_direction(hue: float) -> RGB:
    angle = math.radians(hue)
    a, b = math.cos(angle), math.sin(angle)
    return (0.3963377774 * a + 0.2158037573 * b,
            -0.1055613458 * a - 0.0638541728 * b,
            -0.0894841775 * a - 1.2914855480 * b)


def _linear_rgb(direction: RGB, lightness: float, chroma: float) -> RGB:
    u, v, w = direction
    l, m, s = (lightness + u * chroma) ** 3, (lightness + v * chroma) ** 3, (lightness + w * chroma) ** 3
    return tuple(r * l + g * m + b * s for r, g, b in _LMS_TO_RGB)


def _in_gamut(linear: RGB) -> bool:
    return min(linear) >= -_EPSILON and max(linear) <= 1 + _EPSILON


def _make_swatch(linear: RGB, lightness: float, chroma: float, limited: bool) -> Swatch:
    return Swatch(tuple(map(_encode, linear)), lightness, chroma, limited)


def _at_lightness(direction: RGB, lightness: float, requested: float) -> Swatch:
    if requested == 0:
        neutral = _encode(lightness ** 3)
        return Swatch((neutral, neutral, neutral), lightness, 0.0, False)
    linear = _linear_rgb(direction, lightness, requested)
    if _in_gamut(linear):
        return _make_swatch(linear, lightness, requested, False)

    u, v, w = direction
    channels = tuple(
        (
            lightness ** 3,
            3 * lightness ** 2 * (r * u + g * v + b * w),
            3 * lightness * (r * u ** 2 + g * v ** 2 + b * w ** 2),
            r * u ** 3 + g * v ** 3 + b * w ** 3,
        )
        for r, g, b in _LMS_TO_RGB
    )
    chroma = max((hi for _, hi in _gamut_intervals(channels, 0.0, requested)), default=0.0)
    return _make_swatch(_linear_rgb(direction, lightness, chroma), lightness, chroma, True)


def _nearest_lightness(direction: RGB, reference: float, chroma: float):
    u, v, w = (component * chroma for component in direction)
    channels = tuple(
        (r * u ** 3 + g * v ** 3 + b * w ** 3,
         3 * (r * u ** 2 + g * v ** 2 + b * w ** 2),
         3 * (r * u + g * v + b * w), 1.0)
        for r, g, b in _LMS_TO_RGB
    )
    return min(
        (min(hi, max(lo, reference)) for lo, hi in _gamut_intervals(channels, 0.0, 1.0)),
        key=lambda lightness: abs(lightness - reference),
        default=None,
    )


def _at_chroma(direction: RGB, reference: Oklch, top: Swatch) -> Swatch:
    if not top.limited:
        return top
    lightness = _nearest_lightness(direction, reference.lightness, reference.chroma)
    if lightness is not None:
        linear = _linear_rgb(direction, lightness, reference.chroma)
        return _make_swatch(linear, lightness, reference.chroma, False)

    # Scaling L and C down together scales linear RGB by the cube of that
    # factor, so feasibility anywhere on the slice is monotone in C.
    lo, hi = top.chroma, reference.chroma
    best_lightness = top.lightness
    for _ in range(22):
        mid = (lo + hi) / 2
        lightness = _nearest_lightness(direction, reference.lightness, mid)
        if lightness is None:
            hi = mid
        else:
            lo, best_lightness = mid, lightness
    linear = _linear_rgb(direction, best_lightness, lo)
    return _make_swatch(linear, best_lightness, lo, True)


def swatch_for_hue(reference: Oklch, hue: float) -> Swatch:
    """Change hue, lowering chroma only as needed at the reference lightness."""
    return _at_lightness(_hue_direction(hue), reference.lightness, reference.chroma)


def build_columns(reference: Oklch) -> Tuple[HueColumn, ...]:
    columns = []
    for hue in range(HUE_STEPS):
        direction = _hue_direction(hue)
        top = _at_lightness(direction, reference.lightness, reference.chroma)
        columns.append(HueColumn(direction, top, _at_chroma(direction, reference, top)))
    return (*columns, columns[0])
