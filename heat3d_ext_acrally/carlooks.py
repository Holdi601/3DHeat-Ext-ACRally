"""
How an AC Rally car looks: its meshes' material slots, the material
instances in them and the textures and colours those instances set.

**Material slots.** A skeletal or static mesh keeps its materials as an
array of `{material (an object reference), slot name, (4 bytes), UV channel
data (initialised, overridden, four densities)}`, 44 bytes each. It is found
by its shape: a count, then that many 44-byte entries whose references all
lead to imported material instances.

**Sections.** A skeletal mesh's finest level splits its triangles into
sections, each `[strip flags u16][material slot u16][first index u32]
[triangle count u32] ...`; the sections tile the index buffer in order, so
they are found as the chain whose first indices add up, each to the last
one's end, from 0 to the whole buffer.

**UVs and normals.** Right after a skeletal mesh's position buffer come
`[strip u16][UV channels][vertices][full-precision UVs][high-precision
tangents]`, the tangent buffer (two packed vectors per vertex: tangent and
normal, 8-bit or 16-bit signed) and the UV buffer (every channel of a vertex
together, float32 or float16), as in a static mesh.

**Material instances.** A `MaterialInstanceConstant`'s parameters are
arrays of `{parameter info {name, association, index}, value, expression
GUID}` written as unversioned property blocks (see GameFiles'
`unversioned.py`): `[00 07]` before each element (or `[80 07][mask]` when
some of its values are zero and left out), `[00 07]` before the parameter
info, the name, a byte, an int32, then the value - a float (scalar), four
floats (vector, linear colour) or an object reference (texture). Each element
is found by its parameter info; what its value is follows from the gap to the
next one. Parameters an instance does not set come from its parent instance.

**Textures.** A `Texture2D`'s cooked mips each name a bulk data entry; a mip
whose bytes are inline in the export has them right after its entry number,
its size after the bytes (GameFiles' reader expects the size first: this one
reads both layouts).
"""

from __future__ import annotations

import io
import struct
from dataclasses import dataclass, field

import numpy as np

#: Bytes per entry of a mesh's material array.
SLOT_SIZE = 44
#: The UV channel the car paint's livery map is drawn with (channel 0 holds the panels' details and decals).
LIVERY_UV = 2


# ------------------------------------------------------------------ material slots


def material_slots(package, data: bytes) -> list[str | None]:
    """A mesh export's material slots, in order, as `/Game/...` package names (None where a slot is empty)."""
    best: list[str | None] = []
    imports = len(package.imports)
    for at in range(0, min(len(data), 1 << 18) - 4 - SLOT_SIZE):
        (n,) = struct.unpack_from("<i", data, at)
        if not 1 <= n <= 256 or at + 4 + n * SLOT_SIZE > len(data):
            continue
        refs = struct.unpack_from("<i", data, at + 4)[0]
        if not -imports <= refs < 0:
            continue
        out: list[str | None] = []
        for k in range(n):
            (ref,) = struct.unpack_from("<i", data, at + 4 + k * SLOT_SIZE)
            if ref == 0:
                out.append(None)
                continue
            if not -imports <= ref < 0:
                break
            kind, value = package.reference(ref)
            if kind != "import" or not value[0]:
                break
            out.append(value[0])
        else:
            if any(out) and len(out) > len(best):
                best = out
                break
    return best or _property_slots(package, data)


def _is_material(package, ref: int) -> str | None:
    if not -len(package.imports) <= ref < 0:
        return None
    kind, value = package.reference(ref)
    if kind != "import" or not value[0]:
        return None
    tail = value[0].rsplit("/", 1)[-1]
    return value[0] if tail.startswith(("MI_", "M_", "MM_", "MIC_")) else None


def _property_slots(package, data: bytes) -> list[str | None]:
    """
    A static mesh's `StaticMaterials`: an unversioned array near the export's start whose elements begin
    `[00 0b]` (or `[80 0b][mask]`) and then the material's reference.
    """
    out: list[str | None] = []
    for at in range(3, min(len(data), 4096) - 4):
        if data[at - 2 : at] == b"\x00\x0b" or (data[at - 3] == 0x80 and data[at - 2] == 0x0B):
            (ref,) = struct.unpack_from("<i", data, at)
            found = _is_material(package, ref)
            if found:
                out.append(found)
    return out


# ------------------------------------------------------------------ skeletal sections


@dataclass
class Section:
    slot: int
    first_face: int
    faces: int


def skeletal_sections(data: bytes, faces: int, before: int, slots: int) -> list[Section]:
    """The sections of a skeletal mesh's level whose index buffer (of `faces` triangles) starts at `before`."""
    total = 3 * faces
    lo = max(4, before - (1 << 22))
    found: dict[int, list[tuple[int, int, int, int]]] = {}  # end -> [(offset, slot, base, count)]
    for align in range(4):
        start = lo + align
        n = (before - start) // 4
        if n < 3:
            continue
        a = np.frombuffer(data, "<u4", count=n, offset=start).astype(np.int64)
        base, count = a[:-1], a[1:]
        ok = (count > 0) & (base % 3 == 0) & (base + 3 * count <= total)
        for i in np.flatnonzero(ok):
            q = start + 4 * int(i)
            slot = struct.unpack_from("<H", data, q - 2)[0]
            if slot < max(1, slots):
                end = int(base[i] + 3 * count[i])
                found.setdefault(end, []).append((q, slot, int(base[i]), int(count[i])))
    marker = None
    chain: list[tuple[int, int, int, int]] = []
    end, limit = total, before
    while end > 0:
        cands = [c for c in found.get(end, []) if c[0] < limit and (marker is None or data[c[0] - 4] == marker)]
        if not cands:
            return []
        best = max(cands)
        if marker is None:
            marker = data[best[0] - 4]
        chain.append(best)
        end, limit = best[2], best[0]
    return [Section(s, b // 3, c) for _, s, b, c in reversed(chain)]


# ------------------------------------------------------------------ skeletal UVs / normals


@dataclass
class Attributes:
    uvs: np.ndarray | None  # (n, 2) float32, first channel
    normals: np.ndarray | None  # (n, 3) float32, the mesh's space
    livery: np.ndarray | None = None  # (n, 2) float32, the livery's channel (`LIVERY_UV`), where there is one


def skeletal_attributes(data: bytes, position_end: int, vertices: int) -> Attributes:
    """The UVs and normals that follow a skeletal mesh's position buffer (see the module notes)."""
    try:
        at = position_end + 2
        channels, n, full, high = struct.unpack_from("<IIII", data, at)
        if n != vertices or not 1 <= channels <= 8:
            return Attributes(None, None)
        at += 16
        t_size, t_count = struct.unpack_from("<ii", data, at)
        at += 8
        tangents = data[at : at + t_size * t_count]
        at += t_size * t_count
        u_size, u_count = struct.unpack_from("<ii", data, at)
        at += 8
        uv = livery = None
        width = 8 if full else 4
        if u_size == width and u_count == vertices * channels and at + u_size * u_count <= len(data):
            table = np.frombuffer(data, "<f4" if full else "<f2", count=u_count * 2, offset=at).reshape(vertices, channels, 2)
            uv = table[:, 0, :].astype(np.float32)
            if channels > LIVERY_UV:
                livery = table[:, LIVERY_UV, :].astype(np.float32)
        normals = None
        if t_count == vertices and t_size in (8, 16):
            kind, scale = ("<i2", 32767.0) if t_size == 16 else ("i1", 127.0)
            packed = np.frombuffer(tangents, kind).reshape(vertices, 2, 4).astype(np.float32) / scale
            normals = packed[:, 1, :3]
            length = np.linalg.norm(normals, axis=1, keepdims=True)
            normals = np.where(length > 1e-6, normals / np.maximum(length, 1e-6), 0.0).astype(np.float32)
        return Attributes(uv, normals, livery)
    except (struct.error, ValueError):
        return Attributes(None, None)


# ------------------------------------------------------------------ material instances


@dataclass
class MaterialParams:
    path: str
    parent: str | None = None
    textures: dict[str, str] = field(default_factory=dict)  # parameter -> texture package
    scalars: dict[str, float] = field(default_factory=dict)
    vectors: dict[str, tuple[float, float, float, float]] = field(default_factory=dict)
    switches: dict[str, bool] = field(default_factory=dict)  # static switches the instance sets

    def merged(self, parent: "MaterialParams | None") -> "MaterialParams":
        if parent is None:
            return self
        return MaterialParams(
            self.path, parent.parent if parent.parent else self.parent,
            {**parent.textures, **self.textures}, {**parent.scalars, **self.scalars}, {**parent.vectors, **self.vectors},
            {**parent.switches, **self.switches},
        )


_HEAD = b"\x00\x07"


def _elements(data: bytes, names: list[str]) -> list[tuple[int, int, int, int]]:
    """
    Every parameter element: (outer start, name index, value start, zero mask); a static switch's value
    (a bool, written before its parameter info) as a mask of -1 (false) or -2 (true).
    """
    out = []
    for index, name in enumerate(names):
        if name.startswith("/"):
            continue
        pat = _HEAD + struct.pack("<II", index, 0)
        at = data.find(pat)
        while at >= 0:
            q = at + 2 + 8
            if at >= 3 and q + 5 <= len(data) and data[q] <= 2:
                if data[at - 3] == 0x00 and data[at - 2] == 0x09:
                    out.append((at - 3, index, q + 5, -2 if data[at - 1] else -1))
                elif data[at - 3] == 0x80 and data[at - 2] == 0x09:
                    out.append((at - 3, index, q + 5, -1 if data[at - 1] & 1 else -2))
                elif data[at - 2 : at] == _HEAD:
                    out.append((at - 2, index, q + 5, 0))
                elif data[at - 3] == 0x80 and data[at - 2] == 0x07:
                    out.append((at - 3, index, q + 5, data[at - 1]))
            at = data.find(pat, at + 1)
    out.sort()
    return out


def material_params(package) -> MaterialParams | None:
    """A material instance package's own parameters (not its parent's)."""
    export = next((e for e in package.exports if package.class_name(e).endswith("MaterialInstanceConstant")), None)
    if export is None:
        return None
    data = package.export_data(export)
    out = MaterialParams(package.path)
    elems = _elements(data, package.names)
    last_size: int | None = None
    for k, (start, index, value, mask) in enumerate(elems):
        name = package.names[index]
        if mask < 0:
            out.switches[name] = mask == -2
            last_size = None
            continue
        guid = 0 if mask & 4 else 16
        if mask & 2:  # the value is zero and not written
            out.scalars.setdefault(name, 0.0)
            last_size = None
            continue
        nxt = elems[k + 1][0] if k + 1 < len(elems) else None
        gap = nxt - value - guid if nxt is not None else None
        # Within an array the next element starts right after this one; the last one of an array
        # is followed by the next array's count (4 bytes) or by something else altogether.
        size = gap if gap in (4, 16) else (gap - 4 if gap is not None and gap - 4 in (4, 16) else None)
        if size is None:
            size = last_size
        (ref,) = struct.unpack_from("<i", data, value)
        if size in (None, 4) and ref < 0:
            kind, target = package.reference(ref)
            if kind == "import" and target[0]:
                out.textures[name] = target[0]
                last_size = 4
                continue
        if size is None:
            low = name.lower()
            size = 16 if any(w in low for w in ("color", "colour", "tint")) or low.endswith("albedo") else 4
        if size == 16:
            out.vectors[name] = tuple(float(v) for v in struct.unpack_from("<4f", data, value))  # type: ignore[assignment]
        elif size == 4:
            (f,) = struct.unpack_from("<f", data, value)
            if np.isfinite(f):
                out.scalars[name] = float(f)
        last_size = size if gap in (4, 16) else None
    # The parent: the imported material that no parameter names.
    used = set(out.textures.values())
    for p in package.imported_packages:
        tail = p.rsplit("/", 1)[-1]
        if p not in used and (tail.startswith("M_") or tail.startswith("MI_") or tail.startswith("MM_")):
            out.parent = p
            break
    return out


class Looks:
    """Material instances and textures by package name, each read once."""

    def __init__(self, packages) -> None:
        self.packages = packages
        self._params: dict[str, MaterialParams | None] = {}
        self._pixels: dict[tuple[str, int], np.ndarray | None] = {}
        self.failed: dict[str, str] = {}

    def params(self, name: str, depth: int = 0) -> MaterialParams | None:
        if name in self._params:
            return self._params[name]
        path = self.packages.file_of(name)
        package = self.packages.open(path) if path else None
        own = material_params(package) if package is not None else None
        if own is not None and own.parent and depth < 6:
            parent = self.params(own.parent, depth + 1) if own.parent.rsplit("/", 1)[-1].startswith("MI") else None
            own = own.merged(parent)
        self._params[name] = own
        return own

    def forget(self) -> None:
        """Drop the decoded pixels (after each car; its images are written by then)."""
        self._pixels.clear()

    def pixels(self, name: str, largest: int) -> np.ndarray | None:
        key = (name, largest)
        if key not in self._pixels:
            try:
                self._pixels[key] = read_texture(self.packages, self.packages.file_of(name) or "", largest=largest)
            except Exception as exc:  # noqa: BLE001 - any failure: the material keeps its colour
                self.failed[name] = str(exc)[:120]
                self._pixels[key] = None
        return self._pixels[key]


# ------------------------------------------------------------------ textures


#: DXGI format and bytes per block (negative: per pixel) of the pixel formats read.
FORMATS = {
    "PF_DXT1": (71, 8), "PF_DXT3": (74, 16), "PF_DXT5": (77, 16), "PF_BC4": (80, 8), "PF_BC5": (83, 16),
    "PF_BC7": (98, 16), "PF_B8G8R8A8": (87, -4), "PF_R8G8B8A8": (28, -4), "PF_G8": (61, -1),
}


def _mips(data: bytes, names: list[str], entries: list[tuple[int, int, int]]):
    for name in names:
        if name not in FORMATS:
            continue
        tag = struct.pack("<i", len(name) + 1) + name.encode("ascii") + b"\0"
        at = data.find(tag)
        while at >= 12:
            width, height = struct.unpack_from("<ii", data, at - 12)
            if 0 < width <= 16384 and 0 < height <= 16384:
                cursor = at + len(tag) + 4
                (count,) = struct.unpack_from("<i", data, cursor)
                cursor += 4
                if 0 < count <= 16:
                    mips = []
                    try:
                        for _ in range(count):
                            (index,) = struct.unpack_from("<i", data, cursor)
                            cursor += 4
                            if 0 <= index < len(entries):
                                offset, length, flags = entries[index]
                                if flags & 0x40 and offset == cursor:
                                    cursor += length  # the bytes inline, then the size
                            w, h, _d = struct.unpack_from("<iii", data, cursor)
                            cursor += 12
                            mips.append((index, w, h))
                    except struct.error:
                        mips = []
                    if mips and all(0 < w <= 16384 and 0 < h <= 16384 for _, w, h in mips):
                        return name, mips
            at = data.find(tag, at + 1)
    return None


def resize_bands(im, size: tuple[int, int], resample):
    """An image resized channel by channel. Pillow weights an RGBA image's colour by its alpha when it resizes,
    so where alpha is 0 the colour came out black: wrong where alpha is data (masks, gloss, layer weights)."""
    from PIL import Image

    if im.mode != "RGBA":
        return im.resize(size, resample)
    return Image.merge("RGBA", [band.resize(size, resample) for band in im.split()])


def read_texture(packages, path: str, *, largest: int = 1024) -> np.ndarray:
    """A `Texture2D` as (h, w, 4) uint8 from its largest level no wider than `largest` (or its smallest), resized to fit."""
    from heat3d_gamefiles.unrealtexture import TextureError, _dds, bulk_map
    from PIL import Image

    package = packages.open(path) if path else None
    if package is None:
        raise TextureError(f"{path}: not found")
    export = next((e for e in package.exports if package.class_name(e).endswith(".Texture2D")), None)
    if export is None:
        raise TextureError(f"{path}: not a 2D texture")
    data = package.export_data(export)
    entries = bulk_map(package)
    found = _mips(data, package.names, entries)
    if found is None:
        raise TextureError(f"{path}: no cooked pixels in a known format")
    name, mips = found
    usable = [m for m in mips if 0 <= m[0] < len(entries)]
    if not usable:
        raise TextureError(f"{path}: no mip with a bulk entry")
    chosen = next((m for m in usable if max(m[1], m[2]) <= largest), usable[-1])
    index, width, height = chosen
    offset, length, flags = entries[index]
    if flags & 0x40:
        payload = data[offset : offset + length]
    else:
        bulk = packages.store.bulk(path)
        if bulk is None:
            raise TextureError(f"{path}: its bulk data is not in any container")
        payload = bulk[offset : offset + length]
    dxgi, per = FORMATS[name]
    if per < 0:
        mode = {-4: "RGBA", -1: "L"}[per]
        image = Image.frombytes(mode, (width, height), payload[: width * height * -per])
        if name == "PF_B8G8R8A8":
            b, g, r, a = image.split()
            image = Image.merge("RGBA", (r, g, b, a))
    else:
        blocks = -(-width // 4) * -(-height // 4) * per
        if len(payload) < blocks:
            raise TextureError(f"{path}: level {width}x{height} is cut short")
        with Image.open(io.BytesIO(_dds(width, height, dxgi, payload[:blocks]))) as im:
            image = im.convert("RGBA")
            if name == "PF_BC5":
                # Two channels (normal x, y): Pillow gives R, G and B = 0.
                image = image.convert("RGBA")
    image = image.convert("RGBA")
    if max(image.size) > largest:
        scale = largest / max(image.size)
        image = resize_bands(image, (max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.LANCZOS)
    return np.asarray(image, dtype=np.uint8).copy()


# ------------------------------------------------------------------ a car's images


#: The longest side of each kind of image, and a car's whole image budget (bytes).
BASE_SIZE = {"paint": 1024, "decal": 1024, "trim": 512, "other": 512}
SMALL = 256
DETAIL = 512
BUDGET = 4_000_000
JPEG_QUALITY = 85


def to_srgb(linear) -> np.ndarray:
    c = np.clip(np.asarray(linear, dtype=np.float64), 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def _usable(path: str | None) -> bool:
    return bool(path) and not path.rsplit("/", 1)[-1].lower().startswith(("defaulttexture", "t_default"))


def _first(values: dict, *keys):
    for k in keys:
        if k in values:
            return values[k]
    return None


def _tiled(p: MaterialParams) -> bool:
    """Whether the instance's own textures repeat across the part (a detail pattern, not a painted map)."""
    return any(p.scalars.get(k, 1.0) > 1.5 for k in ("Tiling U", "Tiling V", "Tiling", "UVTiling"))


def _fit(image: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    from PIL import Image

    if image.shape[1] == size[0] and image.shape[0] == size[1]:
        return image
    return np.asarray(resize_bands(Image.fromarray(np.ascontiguousarray(image)), size, Image.BILINEAR))


def encode(image: np.ndarray, *, alpha: bool, quality: int = JPEG_QUALITY) -> tuple[bytes, str]:
    from PIL import Image

    out = io.BytesIO()
    if alpha:
        Image.fromarray(np.ascontiguousarray(image), "RGBA").save(out, format="PNG", optimize=True)
        return out.getvalue(), "image/png"
    Image.fromarray(np.ascontiguousarray(image[:, :, :3]), "RGB").save(out, format="JPEG", quality=quality)
    return out.getvalue(), "image/jpeg"


@dataclass
class Look:
    """What one material is drawn with: images (RGBA uint8) or None, and constants."""

    base: np.ndarray | None = None
    alpha: bool = False  # the base image's alpha cuts the surface out
    normal: np.ndarray | None = None
    mr: np.ndarray | None = None
    colour: tuple[float, float, float] | None = None  # sRGB 0-1
    roughness: float | None = None
    metallic: float | None = None
    uv_set: int = 0  # 1: the base image is in the livery's UVs (`LIVERY_UV`), and the material has no other maps


def look_of(looks: Looks, params: MaterialParams, master: str, kind: str, base_size: int, detail_size: int) -> Look:
    """
    A material's look from its instance's parameters, by its master material's family:

    - car paint: the base coat's colour under the car's livery map (its alpha: where the livery covers the
      coat), in the livery's UVs (`uv_set` 1); on a wheel, the part's own albedo over the coat where its
      coat mask says so (in the first UVs; wheels carry no livery);
    - decals and details: their albedo map, cut out where their opacity channel (R of the
      opacity-roughness-metallic map) is low; a painted decal (its albedo is the livery) is the livery
      over the base coat in the livery's UVs, uncut - it lies on paint that shows the same;
    - lamps: their albedo map; tyres: their colour and normal map;
    - everything else (metal, plastic, rubber, leather, fabric, grilles, radiators, glass): its colour and
      constants - their maps are small patterns repeated across the part, not painted onto it.
    """
    m = master.lower()
    t, v, s = params.textures, params.vectors, params.scalars
    out = Look()
    constant = _first(v, "VehicleBaseCoat_AlbedoColor", "AlbedoColor", "Color", "TransmissionColor")
    if "carpaint" in m:
        # The base coat is drawn where the instance switches it on; a part that leaves it off (painted
        # plastic, say) shows its own body colour under the livery.
        coat_on = params.switches.get("VehicleBaseCoat_Enable")
        if coat_on is None:
            coat_on = "VehicleBaseCoat_AlbedoColor" in v and "VehicleBody_Albedo" not in v
        if not coat_on:
            body = v.get("VehicleBody_Albedo")
            if body is None and "VehicleBody_Albedo" in s:
                body = (s["VehicleBody_Albedo"],) * 3
            constant = body if body is not None else constant
    rgb_const = to_srgb(constant[:3]) if constant is not None else None
    if "glass" in m:
        tint = v.get("TransmissionColor") or v.get("AlbedoColor")
        out.colour = tuple(float(c) for c in to_srgb(np.asarray(tint[:3]) * 0.2)) if tint is not None else None
        out.roughness = 0.05
        out.metallic = 0.0
        return out
    out.roughness = _first(s, "Roughness", "VehicleBaseCoat_Roughness", "Base Roughness", "DecalsRoughness")
    out.metallic = _first(s, "Metallic", "VehicleBaseCoat_Metallic", "DecalsMetallic")
    if rgb_const is not None:
        out.colour = tuple(float(c) for c in rgb_const)

    def tex(key: str, size: int) -> np.ndarray | None:
        return looks.pixels(t[key], size) if _usable(t.get(key)) else None

    def over_coat(albedo: np.ndarray | None, livery: np.ndarray | None, mask: np.ndarray | None) -> np.ndarray | None:
        shapes = [a.shape[:2] for a in (albedo, livery, mask) if a is not None]
        if not shapes:
            return None
        h, w = max(shapes)
        coat = rgb_const if rgb_const is not None else np.array([0.8, 0.8, 0.8])
        rgb = np.broadcast_to(coat * 255.0, (h, w, 3)).astype(np.float32)
        if albedo is not None:
            a = _fit(albedo, (w, h))[:, :, :3].astype(np.float32)
            k = _fit(mask, (w, h))[:, :, :1].astype(np.float32) / 255.0 if mask is not None else 1.0
            rgb = a * (1.0 - k) + rgb * k
        if livery is not None:
            liv = _fit(livery, (w, h)).astype(np.float32)
            k = liv[:, :, 3:4] / 255.0
            rgb = rgb * (1.0 - k) + liv[:, :, :3] * k
        img = np.empty((h, w, 4), np.uint8)
        img[:, :, :3] = np.clip(np.round(rgb), 0, 255)
        img[:, :, 3] = 255
        return img

    orm_key = "OpacityRoughnessMetallicTexture" if "OpacityRoughnessMetallicTexture" in t else "ORMTexture"
    if "carpaint" in m:
        wheel = s.get("IsWheel", 0.0) > 0 or _usable(t.get("VehicleCoat_MaskTexture"))
        if wheel:
            albedo = tex("VehicleBody_AlbedoTexture", base_size)
            mask = tex("VehicleCoat_MaskTexture", base_size) if albedo is not None else None
            out.base = over_coat(albedo, None, mask)
        elif params.switches.get("VehicleLivery_Enable", True):
            out.base = over_coat(None, tex("VehicleLivery_AlbedoMask", base_size), None)
            if out.base is not None:
                out.uv_set = 1
        if wheel and _usable(t.get("VehicleBody_NMRTexture")):
            out.normal = tex("VehicleBody_NMRTexture", detail_size)
    elif "cardecals" in m or "cardetails" in m:
        albedo = tex("AlbedoTexture", base_size)
        painted = params.switches.get("AlbedoAsLiveryTexture")
        if painted is None:
            painted = "VehicleBaseCoat_AlbedoColor" in v and "livery" in (t.get("AlbedoTexture") or "").lower()
        if albedo is not None and painted:
            out.base = over_coat(None, albedo, None)
            out.uv_set = 1
        elif albedo is not None:
            orm = tex(orm_key, base_size)
            if orm is not None:
                h, w = albedo.shape[:2]
                cut = _fit(orm, (w, h))[:, :, 0]
                if (cut < 128).mean() > 0.001:
                    albedo = albedo.copy()
                    albedo[:, :, 3] = cut
                    out.alpha = True
            out.base = albedo
        if out.uv_set == 0:
            out.normal = tex("NormalAOTexture", detail_size)
            out.mr = tex(orm_key, detail_size)
    elif "lightbulb" in m:
        out.base = tex("AlbedoTexture", base_size)
        out.normal = tex("NormalTexture", detail_size)
        out.mr = tex("ORMTexture", detail_size)
    elif "tire" in m or "tyre" in m:
        if not _tiled(params):
            out.normal = tex("NormalTexture", detail_size)
    elif "metal" in m and rgb_const is not None and _usable(t.get("AlbedoTexture")):
        # A metal's albedo map is a repeated scratch pattern: its average tints the colour.
        pattern = tex("AlbedoTexture", 64)
        if pattern is not None:
            out.colour = tuple(float(c) for c in np.clip(rgb_const * pattern[:, :, :3].reshape(-1, 3).mean(axis=0) / 255.0 * 1.6, 0, 1))
    if out.base is not None:
        img = out.base
        solid = img[:, :, 3] >= 128
        rgb = img[:, :, :3][solid] if solid.any() else img[:, :, :3].reshape(-1, 3)
        out.colour = tuple(float(c) for c in rgb.reshape(-1, 3).mean(axis=0) / 255.0)
    if out.normal is not None:
        out.normal = normal_map(out.normal)
    if out.mr is not None:
        mr = out.mr.copy()
        mr[:, :, 0] = 255
        mr[:, :, 3] = 255
        out.mr = mr
        out.roughness, out.metallic = 1.0, 1.0
    return out


def normal_map(image: np.ndarray) -> np.ndarray:
    """An Unreal (DirectX-style, green down) normal map as glTF wants it: green up, blue rebuilt from red and green."""
    xy = image[:, :, :2].astype(np.float32) / 127.5 - 1.0
    x, y = xy[:, :, 0], -xy[:, :, 1]
    z = np.sqrt(np.clip(1.0 - x * x - y * y, 0.0, 1.0))
    out = np.empty(image.shape[:2] + (4,), np.uint8)
    for k, c in enumerate((x, y, z)):
        out[:, :, k] = np.clip(np.round((c + 1.0) * 127.5), 0, 255)
    out[:, :, 3] = 255
    return out


@dataclass
class Dressing:
    """A car's images (encoded) and per material what it adds to the material's entry."""

    images: list[tuple[bytes, str, int, int]] = field(default_factory=list)
    fields: list[dict] = field(default_factory=list)
    colours: list[tuple[float, float, float] | None] = field(default_factory=list)

    @property
    def bytes(self) -> int:
        return sum(len(b) for b, *_ in self.images)


def dress(materials: list[dict], looks: Looks, *, budget: int = BUDGET) -> Dressing:
    """
    Each material's images within the car's budget: base colour up to 1024 pixels (paint, decals), 512
    (details), 256 (lamps, tyres, rims, glass, the cockpit); normal and roughness/metal maps up to 512.
    Over budget, the maps shrink step by step: normal/roughness maps first, then details, then paint.
    """
    for step in range(6):
        out = Dressing()
        by_hash: dict[tuple, int] = {}

        def add(image: np.ndarray, alpha: bool, quality: int = JPEG_QUALITY) -> int:
            import hashlib

            key = (image.shape, alpha, quality, hashlib.sha1(np.ascontiguousarray(image).tobytes()).hexdigest())
            if key not in by_hash:
                raw, mime = encode(image, alpha=alpha, quality=quality)
                out.images.append((raw, mime, int(image.shape[1]), int(image.shape[0])))
                by_hash[key] = len(out.images) - 1
            return by_hash[key]

        for m in materials:
            mi, master, kind = m.get("_mi"), m.get("_master") or "", m["kind"]
            params = looks.params(mi) if mi else None
            if params is None:
                out.fields.append({})
                out.colours.append(None)
                continue
            big = BASE_SIZE.get(kind, SMALL) if kind in ("paint", "decal", "trim", "other") else SMALL
            big = max(SMALL, big >> max(0, step - 2 if kind in ("paint", "decal") else step - 1))
            detail = DETAIL if kind in ("paint", "decal", "trim", "other") else SMALL
            detail = max(128, detail >> step)
            look = look_of(looks, params, master, kind, big, detail)
            f: dict = {}
            if look.base is not None:
                f["texture"] = add(look.base, look.alpha)
                if look.alpha:
                    f["alphaMode"] = "MASK"
                    f["alphaCutoff"] = 0.5
            if step < 5 and kind != "interior":
                if look.normal is not None:
                    f["normalTexture"] = add(look.normal, False, 90)
                if look.mr is not None:
                    f["mrTexture"] = add(look.mr, False, 90)
            if look.uv_set:
                f["uvSet"] = look.uv_set
            if look.roughness is not None:
                f["roughness"] = round(float(min(1.0, max(0.03, look.roughness))), 3)
            if look.metallic is not None:
                f["metallic"] = round(float(min(1.0, max(0.0, look.metallic))), 3)
            if "mrTexture" not in f and look.mr is not None:
                f.pop("roughness", None)
                f.pop("metallic", None)
            out.fields.append(f)
            out.colours.append(look.colour)
        if out.bytes <= budget:
            return out
    return out
