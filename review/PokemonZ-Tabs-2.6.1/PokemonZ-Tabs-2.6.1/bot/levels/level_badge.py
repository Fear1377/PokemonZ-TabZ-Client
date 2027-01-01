"""Read the native-size level badge in a saved 960x608 Pokemon Z viewport."""
import argparse
from functools import lru_cache
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageDraw, ImageFont


LEVEL_BADGE = (599, 578, 647, 602)
PP_BADGE = (644, 510, 658, 524)
OCR_BADGE = (598, 576, 649, 604)
WORK = Path(__file__).resolve().parents[1]

# Exact eight-pixel numeral shapes read in this session's two instrument orbs.
# The same digit has the same raster in both the blue PP and yellow MP orbs.
ORB_GLYPHS = {
    "011110;010010;010010;100001;100001;010010;010010;001100": 0,
    "01100;10100;00100;00100;00100;00100;00100;11111": 1,
    "1111;1001;0001;0001;0010;0100;1000;1111": 2,
    "11110;10010;00010;01100;00010;00001;10010;11110": 3,
    "01110;10010;10000;11110;10010;10001;10010;01110": 6,
}

# The live Wine UI uses binary text. These exact 7x18 bitmaps were independently
# inspected in saved game frames; OCR commonly confuses this particular 8 for 'g'.
OBSERVED_BADGES = {
    "8003a00088843a1201848060c12f3138": 5,
    "8003a00088845a1219848460c09f3138": 6,
    "8007e00028840a1204848120c04f3110": 7,
    "8003a00128842a120e848460c11f3138": 8,
    "8003a000a88446120b848360c02f3138": 9,
}


# Five-column digit cells of the same badge font, after "Lv.". 0, 1 and 5-9 were observed live.
# 2, 3 and 4 come from the font itself: nearest shape, checked against the last known level.
FONT_DIGITS = {2: ".###./#...#/....#/...#./..#../.#.../#####", 3: ".###./#...#/....#/..##./....#/#...#/.###.",
               4: "...#./..##./.#.#./#..#./#####/...#./...#."}
KNOWN_LEVEL = WORK / "level-run/level-known.txt"


def badge_digits(binary):
    """Level from the thresholded badge, digit by digit, so levels never seen before still read."""
    if binary is None or binary.shape[0] != 7 or binary.shape[1] not in (17, 18, 22, 23):
        return None
    def text(cell): return "/".join("".join("#" if x else "." for x in r) for r in cell)
    known = {".###./.#.#./#...#/#...#/#...#/.#.#./.###.": 0}   # Lv.10
    for bits, value in OBSERVED_BADGES.items():
        known[text(np.unpackbits(np.frombuffer(bytes.fromhex(bits), np.uint8))[:126].reshape(7, 18)[:, 13:18])] = value
    padded = np.pad(binary, ((0, 0), (0, 2)))
    options = [(0, "")]
    for start in (13, 18)[:1 if binary.shape[1] < 20 else 2]:
        cell = padded[:, start:start + 5]; shape = text(cell)
        if shape in known: found = [(0, known[shape])]
        elif cell[-1].sum() >= 3 and cell[2:6].sum() == 4 and (cell[2:6].sum(0) == 4).any(): found = [(0, 1)]
        else: found = [(d, v) for v, ref in FONT_DIGITS.items() if (d := sum(a != b for a, b in zip(shape, ref))) <= 13]
        options = [(d + e, number + str(v)) for d, number in options for e, v in found]
    options = sorted((d, int(number)) for d, number in options if number and int(number))
    if not options: return None
    if options[0][0]:
        try: last = int(KNOWN_LEVEL.read_text())
        except (OSError, ValueError): last = None
        if last: options = [q for q in options if last <= q[1] <= last + 2]
        if not options or (len(options) > 1 and options[1][0] - options[0][0] < 2): return None
    return options[0][1]


def _orb_number(frame, rect):
    if frame.size != (960, 608):
        return None
    dark = np.asarray(frame.crop(rect).convert("RGB")).max(2) < 90
    columns = np.flatnonzero(dark.any(axis=0))
    if len(columns) == 0:
        return None
    digit = dark[:,columns[0]:columns[-1] + 1]
    key = ";".join("".join("1" if bit else "0" for bit in row) for row in digit)
    return ORB_GLYPHS.get(key)


def mp_value(frame):
    if "mp" in frame.info.get("hud", {}): return frame.info["hud"]["mp"]
    return _orb_number(frame, (619,550,630,558))


@lru_cache(maxsize=1)
def pp_examples():
    examples = []
    for value, path in ((6, WORK / "silent-play/target-immediate-before.png"),
                        (3, WORK / "silent-play/effect-first.png"),
                        (6, WORK / "level-run/town-baseline.png")):
        if path.exists():
            with Image.open(path) as reference:
                examples.append((value, np.asarray(reference.crop(PP_BADGE).convert("RGB"), dtype=int)))
    return examples


def pp_value(frame):
    if "pp" in frame.info.get("hud", {}): return frame.info["hud"]["pp"]
    if frame.size != (960, 608):
        return None
    value = _orb_number(frame, (646,513,656,521))
    if value is not None:
        return value
    actual = np.asarray(frame.crop(PP_BADGE).convert("RGB"), dtype=int)
    score, best = min(((np.mean(abs(actual - target)), value) for value, target in pp_examples()),
                      default=(float("inf"),None))
    # Raw guest captures are lossless. Other PP values must not inherit a nearby match.
    return best if score <= 0.5 else None


def portrait_progress(frame):
    """Percentage of lit pixels around the portrait, excluding the segment dividers."""
    if frame.size != (960, 608):
        return None
    a = np.asarray(frame.convert("RGB"), dtype=int)
    lines = np.concatenate((a[461,366:595], a[593,366:595], a[465:590,368], a[465:590,592]))
    green = (lines[:,1] - lines[:,0] > 15) & (lines[:,1] - lines[:,2] > 25)
    empty = np.all(lines == [74,66,63], axis=1)
    bar_length = np.count_nonzero(green | empty)
    return round(100 * np.count_nonzero(green) / bar_length, 1) if bar_length >= 600 else None


@lru_cache(maxsize=128)
def native_level(rgb_patch):
    """Use the actual tracker OCR once per distinct ambiguous badge."""
    width = OCR_BADGE[2] - OCR_BADGE[0]
    height = OCR_BADGE[3] - OCR_BADGE[1]
    exe = WORK / "tracker-pub/PokemonZTracker.exe"
    if not exe.exists():
        return None, None
    with TemporaryDirectory() as folder:
        image = Path(folder) / "badge.png"
        Image.frombytes("RGB", (width, height), rgb_patch).save(image)
        result = subprocess.run([str(exe), "--log", f"0,0,{width},{height}", str(image)],
                                capture_output=True, text=True, timeout=12,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        return None, None
    lines = json.loads(result.stdout).get("logLines") or []
    text = " ".join(lines).strip()
    match = re.fullmatch(r"Lv[.\s]*([1-9][0-9]?)", text, re.IGNORECASE)
    return (int(match.group(1)) if match else None), text


def ink_bounds(alpha):
    ys, xs = np.where(alpha > 0.17)
    if not len(xs):
        return None
    return alpha[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


@lru_cache(maxsize=1)
def label_templates():
    fonts = [(name, size) for name, size in
             [("DejaVuSans.ttf", 9), ("calibri.ttf", 11), ("l_10646.ttf", 10)]
             if (Path("C:/Windows/Fonts") / name).exists()]
    if not fonts:
        raise RuntimeError("No calibrated Windows fonts available.")
    templates = []
    for name, size in fonts:
        font = ImageFont.truetype(str(Path("C:/Windows/Fonts") / name), size)
        for level in range(1, 101):
            canvas = Image.new("L", (72, 22))
            ImageDraw.Draw(canvas).text((6, 1), f"Lv.{level}", fill=255, font=font)
            templates.append((level, ink_bounds(np.asarray(canvas) / 255.0)))
    return templates


def read(frame):
    if frame.info.get("hud", {}).get("level"): return {"level": frame.info["hud"]["level"], "method": "game label"}
    if frame.size != (960, 608):
        raise ValueError("Expected the 960x608 game viewport.")
    crop = frame.crop(LEVEL_BADGE)
    pixels = np.asarray(crop.convert("L"))
    binary = ink_bounds((pixels[3:17,7:41] > 235).astype("uint8"))
    if binary is not None and binary.shape == (7,18):
        confirmed = OBSERVED_BADGES.get(np.packbits(binary).tobytes().hex())
        if confirmed is not None:
            return {"level": confirmed, "method": "exact live-game glyph"}
    number = badge_digits(binary)
    if number is not None:
        return {"level": number, "method": "badge digits"}
    # The badge changes its background shade halfway down. Estimate each line
    # from the interior edge, outside the badge's short centered text.
    background = np.median(pixels[:, 6:9], axis=1)[:, None]
    alpha = np.clip((pixels.astype(float) - background) / np.maximum(1, 255 - background), 0, 1)
    # Isolate the level text. Exclude the surrounding bezel and ornaments.
    label = ink_bounds(alpha[3:17, 7:41])
    if label is None or not (6 <= label.shape[0] <= 8 and 14 <= label.shape[1] <= 30):
        return {"level": None, "reason": "No native-size level label in the calibrated badge."}
    scores = {}
    for value, template in label_templates():
        hdiff = abs(template.shape[0] - label.shape[0])
        wdiff = abs(template.shape[1] - label.shape[1])
        if hdiff > 1 or wdiff > 3:
            continue
        resized = Image.fromarray(np.uint8(template * 255)).resize(
            (label.shape[1], label.shape[0]), Image.Resampling.BILINEAR)
        loss = float(np.mean((np.asarray(resized) / 255.0 - label)**2)) + 0.009 * wdiff + 0.007 * hdiff
        scores[value] = min(scores.get(value, float("inf")), loss)
    ranked = sorted(scores, key=scores.get)
    if len(ranked) < 2:
        return {"level": None, "reason": "No matching level template."}
    first, second = ranked[:2]
    margin = scores[second] - scores[first]
    level = first if scores[first] <= 0.055 and margin >= 0.006 else None
    # One Wine guest renders unantialiased bitmap glyphs. The native OCR reads
    # that style; the prior guest's antialiased 5 could instead be read as S.
    method = "matched glyphs" if level is not None else "unresolved"
    native_text = None
    if level is None or len(np.unique(pixels[4:15])) <= 6:
        raw, native_text = native_level(frame.crop(OCR_BADGE).convert("RGB").tobytes())
        if raw is not None:
            level, method = raw, "Windows OCR"
    return {"level": level, "method": method, "nativeText": native_text,
            "bestCandidate": first, "nextCandidate": second,
            "error": round(scores[first], 4), "margin": round(margin, 4)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frame", type=Path)
    parser.add_argument("--badge", type=Path, help="Save a nearest-neighbour enlargement for visual confirmation.")
    args = parser.parse_args()
    with Image.open(args.frame) as frame:
        reading = read(frame)
        reading["knownPP"] = pp_value(frame)
        reading["knownMP"] = mp_value(frame)
        reading["portraitProgressPercent"] = portrait_progress(frame)
        if args.badge and frame.size == (960, 608):
            frame.crop(LEVEL_BADGE).resize((384, 192), Image.Resampling.NEAREST).save(args.badge)
        print(json.dumps(reading))
