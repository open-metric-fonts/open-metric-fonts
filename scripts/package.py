"""Package fonts/ for release: npm packages (web fonts + CSS), zips, checksums.

For every folder fonts/<package>/ this writes

  dist/npm/<package>/          npm package @open-metric-fonts/<package>
      package.json, README.md, LICENSE (OFL), FONTLOG.txt
      files/<face>.woff2       one WOFF2 per style
      files/<face>-<alphabet>.woff2   the same style split by alphabet (latin,
                               latin-ext, greek, cyrillic, ...; Korean in about 130
                               slices, files/<face>-ko-<n>.woff2), with unicode-range
      index.css                @font-face rules for every style in the package
                               (split files: browsers fetch only what a page uses)
      full.css                 the same, one complete file per style
      <family>.css             one family only (e.g. overlook-display.css)
      <family>-<weight>[-italic].css   one style only
  dist/zips/<package>-<version>.zip      ttf/, web/ (the npm files), licenses,
                                         fontconfig/ and libreoffice/ files
  dist/zips/open-metric-fonts-<version>.zip   every package in one zip
  dist/zips/open-metric-fonts-web-<version>.zip   web files of every package in one
                               folder: all.css, full.css, fonts.json (which family is
                               compatible with which font name), <package>/
  dist/SHA256SUMS.txt          checksums of every zip
  dist/SRI.txt                 Subresource Integrity hash of every CSS file
  docs/web.md                  package list with CDN links and SRI hashes
  README.md                    the CDN example between <!-- cdn --> markers

Everything is deterministic (same fonts in -> same bytes out), so the SRI
hashes in docs/web.md match what CI publishes.

Usage: python scripts/package.py <version, e.g. 1.0.0> [--no-docs]
"""
from __future__ import annotations

import base64
import glob
import hashlib
import io
import json
import os
import re
import shutil
import sys
import zipfile
from xml.etree import ElementTree

from fontTools.ttLib import TTFont

def _root():
    """The repository root: the nearest parent folder with fonts/ and the OFL license."""
    d = os.path.dirname(os.path.abspath(__file__))
    while not (os.path.isdir(os.path.join(d, "fonts")) and
               any(os.path.isfile(os.path.join(d, n)) for n in ("LICENSE", "OFL.txt"))):
        parent = os.path.dirname(d)
        if parent == d:
            raise SystemExit("cannot find the repository root (fonts/ and LICENSE)")
        d = parent
    return d


ROOT = _root()
SCOPE = "@open-metric-fonts"
REPO = "https://github.com/open-metric-fonts/open-metric-fonts"
CDN = "https://cdn.jsdelivr.net/npm"
ZIP_DATE = (2026, 1, 1, 0, 0, 0)  # fixed timestamp inside zips, so they are reproducible
STYLE_WORDS = {"Thin", "Hairline", "ExtraLight", "UltraLight", "Light", "SemiLight", "Regular", "Normal",
               "Book", "Roman", "Medium", "SemiBold", "Semibold", "DemiBold", "Demi", "Bold", "ExtraBold",
               "UltraBold", "Heavy", "Black", "ExtraBlack", "Italic", "Oblique"}


# Alphabet subsets (the ranges Google Fonts and Fontsource use). Browsers only
# download the files whose unicode-range a page actually uses.
SUBSETS = [
    ("latin", "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, "
              "U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD"),
    ("latin-ext", "U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, "
                  "U+0329, U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C0, "
                  "U+2113, U+2C60-2C7F, U+A720-A7FF"),
    ("vietnamese", "U+0102-0103, U+0110-0111, U+0128-0129, U+0168-0169, U+01A0-01A1, U+01AF-01B0, "
                   "U+0300-0301, U+0303-0304, U+0308-0309, U+0323, U+0329, U+1EA0-1EF9, U+20AB"),
    ("greek", "U+0370-0377, U+037A-037F, U+0384-038A, U+038C, U+038E-03A1, U+03A3-03FF"),
    ("greek-ext", "U+1F00-1FFF"),
    ("cyrillic", "U+0301, U+0400-045F, U+0490-0491, U+04B0-04B1, U+2116"),
    ("cyrillic-ext", "U+0460-052F, U+1C80-1C8A, U+20B4, U+2DE0-2DFF, U+A640-A69F, U+FE2E-FE2F"),
]


def parse_ranges(text):
    out = set()
    for part in text.split(","):
        a, _, b = part.strip()[2:].partition("-")
        out.update(range(int(a, 16), int(b or a, 16) + 1))
    return out


def format_ranges(cps):
    cps, out, i = sorted(cps), [], 0
    while i < len(cps):
        j = i
        while j + 1 < len(cps) and cps[j + 1] == cps[j] + 1:
            j += 1
        out.append(f"U+{cps[i]:04X}" + (f"-{cps[j]:04X}" if j > i else ""))
        i = j + 1
    return ", ".join(out)


# Fonts with many characters outside the alphabets above (Korean, later Chinese and Japanese)
# are sliced further, so a page downloads only the slices holding its characters. Korean uses
# the Google Fonts slicing strategy (slices/korean.txt), grouped by how often characters are used, about 100
# per slice. Characters in no slice are grouped by code point into slices of LEFTOVER_SLICE.
SLICE_ABOVE = 2000
LEFTOVER_SLICE = 300
SLICES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "slices")


def load_slices(name):
    with open(os.path.join(SLICES_DIR, f"{name}.txt"), encoding="utf-8") as fh:
        return [parse_ranges(l) for l in fh if l.strip() and not l.startswith("#")]


def slice_pieces(cps):
    """Split a large set of code points into [(name, set)]: every code point in exactly one."""
    rest, out = set(cps), []
    if any(0xAC00 <= c <= 0xD7A3 for c in rest):
        for i, sl in enumerate(load_slices("korean")):
            part = rest & sl
            if part:
                out.append((f"ko-{i}", part))
                rest -= part
    left = sorted(rest)
    for i in range(0, len(left), LEFTOVER_SLICE):
        out.append((f"other-{i // LEFTOVER_SLICE}", set(left[i:i + LEFTOVER_SLICE])))
    assert sorted(c for _, p in out for c in p) == sorted(cps)
    return out


def write_face_files(path, out_dir, stem):
    """Full WOFF2 plus one WOFF2 per alphabet subset -> [(subset, file, unicode-range)]."""
    from fontTools import subset
    full = TTFont(path)
    full.flavor = "woff2"
    full.save(os.path.join(out_dir, f"{stem}.woff2"))
    best = TTFont(path)["cmap"].getBestCmap()
    if best is None:
        # A symbol font (Symbol, Wingdings): only a Windows symbol cmap (3, 0), its pictures on
        # U+F020-F0FF, which text also reaches as U+0020-00FF. It is small, so one file with
        # both ranges, not split by alphabet.
        codes = set()
        for t in TTFont(path)["cmap"].tables:
            if t.platformID == 3 and t.platEncID == 0:
                codes |= set(t.cmap)
        codes |= {c - 0xF000 for c in codes if 0xF000 <= c <= 0xF0FF}
        fname = f"{stem}-symbol.woff2"
        shutil.copy(os.path.join(out_dir, f"{stem}.woff2"), os.path.join(out_dir, fname))
        return [("symbol", fname, format_ranges(codes))]
    cmap = set(best)
    covered, out = set(), []
    for name, r in SUBSETS:
        covered |= parse_ranges(r)
    rest = cmap - covered
    pieces = [(name, cmap & parse_ranges(r), r) for name, r in SUBSETS]
    if len(rest) > SLICE_ABOVE:
        pieces += [(name, cps, format_ranges(cps)) for name, cps in slice_pieces(rest)]
    else:
        pieces.append(("other", rest, format_ranges(rest)))
    for name, want, rng in pieces:
        if not want:
            continue
        opts = subset.Options()
        opts.layout_features = ["*"]
        opts.name_IDs = ["*"]
        opts.name_languages = ["*"]
        opts.name_legacy = True
        opts.notdef_outline = True
        opts.glyph_names = False
        opts.legacy_kern = True
        opts.hinting = True
        opts.flavor = "woff2"
        font = TTFont(path)
        sub = subset.Subsetter(opts)
        sub.populate(unicodes=sorted(want))
        sub.subset(font)
        fname = f"{stem}-{name}.woff2"
        subset.save_font(font, os.path.join(out_dir, fname), opts)
        out.append((name, fname, rng))
    return out


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def aliases(pkg_dir):
    """{our family: original family} from the package's fontconfig file."""
    out = {}
    for conf in glob.glob(os.path.join(pkg_dir, "fontconfig", "*.conf")):
        for alias in ElementTree.parse(conf).getroot().iter("alias"):
            target = alias.find("family").text
            ours = alias.find("accept/family").text
            out[ours] = target
    return out


def faces(pkg_dir):
    out = []
    for path in sorted(glob.glob(os.path.join(pkg_dir, "*.ttf"))):
        font = TTFont(path)
        name = font["name"]
        # CSS family: typographic family plus any non-weight words of the
        # typographic style (Display, Condensed, Text, ...); weight and italic
        # become font-weight / font-style.
        words = (name.getDebugName(17) or name.getDebugName(2) or "").split()
        extra = [w for w in words if w not in STYLE_WORDS]
        family = " ".join([name.getDebugName(16) or name.getDebugName(1)] + extra)
        legacy = name.getDebugName(1)
        sub = name.getDebugName(2)
        weight = font["OS/2"].usWeightClass
        italic = bool(font["OS/2"].fsSelection & 1)
        stem = os.path.splitext(os.path.basename(path))[0]
        out.append(dict(path=path, font=font, family=family, legacy=legacy, sub=sub, weight=weight,
                        italic=italic, file=f"{slug(stem)}.woff2", version=name.getDebugName(5)))
    return out


def font_face(family, face, file, unicode_range=None, comment=None):
    return ((f"/* {comment} */\n" if comment else "") + "@font-face {\n"
            f"  font-family: '{family}';\n"
            f"  font-style: {'italic' if face['italic'] else 'normal'};\n"
            f"  font-weight: {face['weight']};\n"
            "  font-display: swap;\n"
            f"  src: url(./files/{file}) format('woff2');\n"
            + (f"  unicode-range: {unicode_range};\n" if unicode_range else "")
            + "}\n")


def target_face_name(target_legacy, face):
    """Full name of the original's matching face, for local()."""
    return target_legacy if face["sub"] == "Regular" else f"{target_legacy} {face['sub']}"


def build_package(pkg, version, out_root):
    pkg_dir = os.path.join(ROOT, "fonts", pkg)
    fs = faces(pkg_dir)
    major, minor, patch = (int(x) for x in version.split("."))
    want = f"Version {major}.{minor}{patch:02d}"   # 1.0.1 -> Version 1.001
    bad = sorted({f["version"] for f in fs if f["version"] != want})
    if bad:
        raise SystemExit(f"{pkg}: fonts say {bad}, release is {version} ({want})")
    # Faces that would clash (same family, weight and style, e.g. Regular and
    # Book both at 400) use their Windows family name instead, which is unique.
    from collections import Counter
    count = Counter((f["family"], f["weight"], f["italic"]) for f in fs)
    for f in fs:
        if count[(f["family"], f["weight"], f["italic"])] > 1:
            f["family"] = f["legacy"]
    seen = {}
    for f in fs:
        key = (f["family"], f["weight"], f["italic"])
        if key in seen:
            raise SystemExit(f"{pkg}: {os.path.basename(seen[key])} and {os.path.basename(f['path'])} "
                             f"would both be CSS {key}")
        seen[key] = f["path"]
    legacy_alias = aliases(pkg_dir)   # legacy family names: "Grandview Display" -> ours
    out = os.path.join(out_root, pkg)
    os.makedirs(os.path.join(out, "files"))
    css = {}
    from concurrent.futures import ProcessPoolExecutor
    stems = [f["file"][:-len(".woff2")] for f in fs]
    with ProcessPoolExecutor() as pool:
        parts = list(pool.map(write_face_files, [f["path"] for f in fs],
                              [os.path.join(out, "files")] * len(fs), stems))
    for f, stem, subsets in zip(fs, stems, parts):
        rules = "".join(font_face(f["family"], f, file, rng, comment=name) for name, file, rng in subsets)
        css.setdefault("index.css", []).append(rules)
        css.setdefault(f"{slug(f['family'])}.css", []).append(rules)
        css.setdefault(f"{slug(f['family'])}-{f['weight']}{'-italic' if f['italic'] else ''}.css", []).append(rules)
        css.setdefault("full.css", []).append(font_face(f["family"], f, f"{stem}.woff2"))
    for name, rules in css.items():
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(rules))
    shutil.copy(os.path.join(pkg_dir, "OFL.txt"), os.path.join(out, "LICENSE"))
    shutil.copy(os.path.join(pkg_dir, "FONTLOG.txt"), os.path.join(out, "FONTLOG.txt"))
    families = sorted({f["family"] for f in fs})
    targets = sorted(set(legacy_alias.values()))
    desc = (f"Open-source (OFL) font{'s' if len(families) > 1 else ''} {', '.join(families)}: "
            f"metric-compatible with {', '.join(targets)}. Same character widths, line breaks and page breaks.")
    meta = {
        "name": f"{SCOPE}/{pkg}",
        "version": version,
        "description": desc[:300],
        "license": "OFL-1.1",
        "main": "index.css",
        "style": "index.css",
        "files": ["files/", "*.css", "LICENSE", "FONTLOG.txt", "README.md"],
        "keywords": ["font", "fonts", "webfont", "woff2", "metric-compatible", "ofl", "open-metric-fonts"]
                    + [slug(t) for t in targets],
        "homepage": f"{REPO}#readme",
        "repository": {"type": "git", "url": f"git+{REPO}.git", "directory": f"fonts/{pkg}"},
        "bugs": f"{REPO}/issues",
        "publishConfig": {"access": "public", "provenance": True},
    }
    with open(os.path.join(out, "package.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(meta, fh, indent=2)
        fh.write("\n")
    sri = {name: sri_hash(os.path.join(out, name)) for name in sorted(css)}
    with open(os.path.join(out, "README.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(package_readme(pkg, version, families, targets, fs, sri))
    mapping = {}
    for f in fs:
        target = legacy_alias.get(f["legacy"])
        if not target:
            raise SystemExit(f"{pkg}: no compatible family recorded for {f['legacy']}")
        # The style slot documents select: Word's bold and italic buttons.
        sel = f["font"]["OS/2"].fsSelection
        slot = " ".join(w for w, on in (("Bold", sel & 0x20), ("Italic", sel & 1)) if on) or "Regular"
        faces_ = mapping.setdefault(target, {"package": pkg, "faces": {}})["faces"]
        if slot in faces_:
            raise SystemExit(f"{pkg}: two faces of {target} are both {slot}")
        faces_[slot] = {
            "family": f["family"], "weight": f["weight"], "style": "italic" if f["italic"] else "normal"}
    # Typographic family names above optical sizes ("Sitka" over Sitka Small ...
    # Banner) have no face of their own; documents that use them get the Text size.
    for target in sorted(set(legacy_alias.values()) - set(mapping)):
        base = mapping.get(f"{target} Text")
        if not base:
            raise SystemExit(f"{pkg}: {target} has no faces and no '{target} Text' to stand for it")
        mapping[target] = json.loads(json.dumps(base))
    for m in mapping.values():
        order = ["Regular", "Bold", "Italic", "Bold Italic"]
        m["faces"] = {k: m["faces"][k] for k in order if k in m["faces"]}
    return dict(pkg=pkg, families=families, targets=targets, styles=len(fs), sri=sri, mapping=mapping)


def sri_hash(path):
    with open(path, "rb") as fh:
        return "sha384-" + base64.b64encode(hashlib.sha384(fh.read()).digest()).decode()


def link_tag(pkg, version, name, sri):
    return (f'<link rel="stylesheet" href="{CDN}/{SCOPE}/{pkg}@{version}/{name}"\n'
            f'      integrity="{sri}" crossorigin="anonymous">')


def package_readme(pkg, version, families, targets, fs, sri):
    first = families[0]
    styles = "\n".join(f"| {f['family']} | {f['weight']} | {'italic' if f['italic'] else 'normal'} | "
                       f"`{slug(f['family'])}-{f['weight']}{'-italic' if f['italic'] else ''}.css` |" for f in fs)
    return f"""# {SCOPE}/{pkg}

{', '.join(families)}: open-source (SIL Open Font License 1.1) fonts that are **metric-compatible** with {', '.join(targets)}. Every character has the original's width and the line spacing is the same, so text breaks into the same lines and pages. The letter shapes are not copies: each font is a modified version of an openly licensed font.

Part of [open-metric-fonts]({REPO}). Desktop fonts (TTF), fontconfig and LibreOffice files are in the [GitHub releases]({REPO}/releases).

## Install

```bash
npm install {SCOPE}/{pkg}
```

```js
import "{SCOPE}/{pkg}";             // every style
import "{SCOPE}/{pkg}/{slug(first)}-400.css";  // or one style
import "{SCOPE}/{pkg}/full.css";             // or one complete file per style
```

```css
body {{ font-family: "{first}", sans-serif; }}
```

Each style is split by alphabet (Latin, Latin Extended, Greek, Cyrillic, Vietnamese, …) with `unicode-range`, so a browser downloads only the parts a page uses. Korean is split further into about 130 small files (the Google Fonts slices), so a page with a few Korean sentences downloads a few hundred KB instead of the whole font. `full.css` uses one complete file per style instead.

## CDN (pinned version, with Subresource Integrity)

```html
{link_tag(pkg, version, "index.css", sri["index.css"])}
```

npm versions cannot be changed once published, and the `integrity` hash makes the browser reject a stylesheet that differs from this release. Every CSS file's hash is listed in [web.md]({REPO}/blob/main/docs/web.md).

## Styles

| Family | Weight | Style | CSS file |
|---|---|---|---|
{styles}

## License

Fonts: SIL Open Font License 1.1 (see `LICENSE`); each font keeps its base font's copyright notice. Font names of the originals are trademarks of their owners and are used only to describe compatibility; this project is not affiliated with or endorsed by them.
"""


def add_tree(zf, src, arc):
    for dirpath, _, files in sorted(os.walk(src)):
        for name in sorted(files):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, src).replace(os.sep, "/")
            info = zipfile.ZipInfo(f"{arc}/{rel}", ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            with open(full, "rb") as fh:
                zf.writestr(info, fh.read())


def make_zip(path, entries):
    with zipfile.ZipFile(path, "w") as zf:
        for src, arc in entries:
            add_tree(zf, src, arc)


def stage_package(pkg, npm_dir, stage_root):
    """Layout inside a zip: <pkg>/ttf, <pkg>/web, licenses, fontconfig, libreoffice."""
    src = os.path.join(ROOT, "fonts", pkg)
    dest = os.path.join(stage_root, pkg)
    os.makedirs(os.path.join(dest, "ttf"))
    for ttf in sorted(glob.glob(os.path.join(src, "*.ttf"))):
        shutil.copy(ttf, os.path.join(dest, "ttf"))
    shutil.copytree(npm_dir, os.path.join(dest, "web"), ignore=shutil.ignore_patterns("package.json"))
    for extra in ("OFL.txt", "FONTLOG.txt"):
        shutil.copy(os.path.join(src, extra), dest)
    for sub in ("fontconfig", "libreoffice"):
        if os.path.isdir(os.path.join(src, sub)):
            shutil.copytree(os.path.join(src, sub), os.path.join(dest, sub))
    return dest


WEB_README = """# Open Metric Fonts {version}: web fonts

Every family in one folder, for serving from your own site (no CDN needed).

- `all.css`: @font-face rules for every family. Each style is split by alphabet with
  `unicode-range`, so browsers download only the files a page uses.
- `full.css`: the same, with one complete file per style.
- `<package>/`: one family's files and CSS, the same as the npm package
  `@open-metric-fonts/<package>` (use `<package>/index.css` to load just that family).
- `fonts.json`: which of our families is compatible with which font name, for apps that
  open documents asking for the original fonts (see below).
- `LICENSE`: SIL Open Font License 1.1. Each family's `FONTLOG.txt` is in its folder.

## fonts.json

```json
{{
  "version": "{version}",
  "fonts": {{
    "Grandview": {{
      "package": "overlook",
      "faces": {{
        "Regular": {{ "family": "Overlook", "weight": 400, "style": "normal" }},
        "Bold":    {{ "family": "Overlook", "weight": 700, "style": "normal" }}
      }}
    }}
  }}
}}
```

Keys of `fonts` are font family names as documents use them (the Windows family name,
e.g. "Grandview Display" or "Bahnschrift SemiBold SemiCondensed"). A family name over
several optical sizes ("Sitka", "Walbaum") gives the Text size. Keys of `faces` are
that family's styles as documents select them (Regular, Bold, Italic, Bold Italic). Each
face gives the CSS `font-family`, `font-weight` and `font-style` to draw it with, from
`all.css`.

Source: {repo}
"""


def write_web_bundle(results, npm_root, version, zip_root):
    """One zip with every package's web files, all.css, full.css and fonts.json."""
    root = f"open-metric-fonts-web-{version}"
    entries = []   # (arcname, bytes)
    all_css, full_css, fonts = [], [], {}
    for r in results:
        pkg_dir = os.path.join(npm_root, r["pkg"])
        for dirpath, _, files in sorted(os.walk(pkg_dir)):
            for name in sorted(files):
                if name in ("package.json", "README.md"):
                    continue
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, pkg_dir).replace(os.sep, "/")
                with open(full, "rb") as fh:
                    entries.append((f"{r['pkg']}/{rel}", fh.read()))
        for name, out in (("index.css", all_css), ("full.css", full_css)):
            with open(os.path.join(pkg_dir, name), encoding="utf-8") as fh:
                css = fh.read().replace("url(./files/", f"url(./{r['pkg']}/files/")
            out.append(f"/* {SCOPE}/{r['pkg']} */\n{css}")
        for target, m in r["mapping"].items():
            if target in fonts:
                raise SystemExit(f"{target} is mapped by both {fonts[target]['package']} and {r['pkg']}")
            fonts[target] = m
    data = {"version": version, "fonts": dict(sorted(fonts.items()))}
    with open(os.path.join(ROOT, "LICENSE" if os.path.isfile(os.path.join(ROOT, "LICENSE")) else "OFL.txt"), "rb") as fh:
        lic = fh.read()
    entries += [
        ("all.css", "\n".join(all_css).encode()),
        ("full.css", "\n".join(full_css).encode()),
        ("fonts.json", (json.dumps(data, indent=2) + "\n").encode()),
        ("LICENSE", lic),
        ("README.md", WEB_README.format(version=version, repo=REPO).encode()),
    ]
    with zipfile.ZipFile(os.path.join(zip_root, f"{root}.zip"), "w") as zf:
        for arc, blob in sorted(entries):
            info = zipfile.ZipInfo(f"{root}/{arc}", ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, blob)
    return len(fonts)


def write_web_doc(results, version):
    rows = []
    for r in results:
        rows.append(f"| {', '.join(r['targets'])} | `{SCOPE}/{r['pkg']}` | {', '.join(r['families'])} | {r['styles']} |")
    sri_rows = []
    for r in results:
        for name, h in r["sri"].items():
            sri_rows.append(f"| `{SCOPE}/{r['pkg']}@{version}/{name}` | `{h}` |")
    doc = f"""# Web fonts and npm packages

Every font folder is published to npm as `{SCOPE}/<name>` (WOFF2 files and CSS), which also makes it available from the jsDelivr and unpkg CDNs. The same files are in each release zip under `web/`, and every family's web files are in one folder in `open-metric-fonts-web-{version}.zip` for self-hosting (with `all.css` and `fonts.json`, below). This page is generated for version {version}.

## Use

```bash
npm install {SCOPE}/overlook
```

```html
<!-- CDN: pinned version + Subresource Integrity (hashes below) -->
{link_tag("overlook", version, "index.css", next(r for r in results if r['pkg'] == 'overlook')['sri']['index.css'])}
```

- `index.css`: every style in the package. `<family>.css`: one family. `<family>-<weight>[-italic].css`: one style.
- Each style is split by alphabet with `unicode-range`, so browsers download only what a page uses (an English page needs only the Latin file; Korean is split into about 130 small files, so a Korean sentence needs a few of them). `full.css` uses one complete file per style instead.

## Self-hosting every family

`open-metric-fonts-web-{version}.zip` on the release page has every family's web files in one folder:

- `all.css` loads every family (split by alphabet, so browsers fetch only what a page uses); `full.css` uses one complete file per style; `<package>/index.css` loads one family.
- `fonts.json` lists, for each font family name a document may ask for, the family, weight and style in `all.css` that matches it, e.g. `"Grandview"` with `"Bold": {{"family": "Overlook", "weight": 700, "style": "normal"}}`. Apps that display documents can use it to draw text in our fonts when the original font is not installed.

Copy the folder to your server and link `all.css`; nothing is loaded from other sites.

## Security

- **Pin a version.** npm versions are immutable, so `@{version}` always serves the same bytes. Avoid unpinned or `@latest` URLs in production.
- **Use the `integrity` attribute.** Browsers refuse a stylesheet whose hash differs. The CSS only references font files of the same pinned version.
- **Self-host if you can.** Download the web zip, check it against `SHA256SUMS.txt` and the build attestation (see the README), and serve it from your own domain.
- npm packages are published from GitHub Actions with npm provenance, which links each package version to the commit and workflow that built it.

## Packages

| Compatible with | Package | Families | Styles |
|---|---|---|---|
{chr(10).join(rows)}

## Subresource Integrity hashes

| File | integrity |
|---|---|
{chr(10).join(sri_rows)}
"""
    with open(os.path.join(ROOT, "docs", "web.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(doc)


def write_readme_cdn(results, version):
    """Real CDN example (with its SRI hash) between the README's cdn markers."""
    path = os.path.join(ROOT, "README.md")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    start, end = "<!-- cdn:start -->", "<!-- cdn:end -->"
    r = next(r for r in results if r["pkg"] == "overlook")
    tag = link_tag("overlook", version, "index.css", r["sri"]["index.css"])
    block = f"{start}\n```html\n{tag}\n```\n{end}"
    text = text[:text.index(start)] + block + text[text.index(end) + len(end):]
    # The download-checking example names the release zip.
    text = re.sub(r"open-metric-fonts-\d+\.\d+\.\d+\.zip", f"open-metric-fonts-{version}.zip", text)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def main(argv):
    args = argv[1:]
    if not args or not re.fullmatch(r"\d+\.\d+\.\d+", args[0]):
        raise SystemExit(__doc__)
    version = args[0]
    dist = os.path.join(ROOT, "dist")
    shutil.rmtree(dist, ignore_errors=True)
    npm_root, zip_root, stage = (os.path.join(dist, d) for d in ("npm", "zips", "stage"))
    os.makedirs(zip_root)
    pkgs = sorted(os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "fonts", "*")) if os.path.isdir(p))
    results = []
    for pkg in pkgs:
        results.append(build_package(pkg, version, npm_root))
        dest = stage_package(pkg, os.path.join(npm_root, pkg), stage)
        make_zip(os.path.join(zip_root, f"{pkg}-{version}.zip"), [(dest, pkg)])
    lic = next(n for n in ("LICENSE", "OFL.txt") if os.path.isfile(os.path.join(ROOT, n)))
    shutil.copy(os.path.join(ROOT, lic), os.path.join(stage, "LICENSE"))
    with open(os.path.join(ROOT, "README.md"), "rb") as fh:
        readme = fh.read()
    with open(os.path.join(stage, "README.md"), "wb") as fh:
        fh.write(readme)
    allzip = os.path.join(zip_root, f"open-metric-fonts-{version}.zip")
    with zipfile.ZipFile(allzip, "w") as zf:
        for name in sorted(os.listdir(stage)):
            full = os.path.join(stage, name)
            if os.path.isdir(full):
                add_tree(zf, full, f"open-metric-fonts-{version}/{name}")
            else:
                info = zipfile.ZipInfo(f"open-metric-fonts-{version}/{name}", ZIP_DATE)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                with open(full, "rb") as fh:
                    zf.writestr(info, fh.read())
    shutil.rmtree(stage)
    mapped = write_web_bundle(results, npm_root, version, zip_root)
    with open(os.path.join(dist, "SHA256SUMS.txt"), "w", encoding="utf-8", newline="\n") as fh:
        for z in sorted(os.listdir(zip_root)):
            with open(os.path.join(zip_root, z), "rb") as zfh:
                fh.write(f"{hashlib.sha256(zfh.read()).hexdigest()}  {z}\n")
    with open(os.path.join(dist, "SRI.txt"), "w", encoding="utf-8", newline="\n") as fh:
        for r in results:
            for name, h in r["sri"].items():
                fh.write(f"{h}  {SCOPE}/{r['pkg']}@{version}/{name}\n")
    if "--no-docs" not in args:
        write_web_doc(results, version)
        write_readme_cdn(results, version)
    total = sum(r["styles"] for r in results)
    print(f"{len(results)} packages, {total} styles, {mapped} compatible family names; "
          "zips, SHA256SUMS.txt and SRI.txt in dist/")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
