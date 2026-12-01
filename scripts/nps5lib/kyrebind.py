#!/usr/bin/env python3
"""kyrebind: converts the pipelines of a KYPLST1 list recorded by ANOTHER Kyty build or on ANOTHER kind of device into the records
this build makes for the same draws, so the list replay builds the pipelines the game then asks for.

Why (2026-12-01, work/research/kyty-replay-rebind-2026-12-01.md): a list pipeline is the stage permutations, each with the
recorder's descriptor-bindings hash, then the Vulkan state words and the layout signature. Kyty's replay takes a module only when
identity AND bindings hash match, and the run-time key is a hash of state words + signature. A list from upstream Kyty differs in both:
  bindings   another binding layout for the same shader (other binding numbers, constant buffers as uniform buffers), so the module
             is "not published" (5,833 of 5,922 upstream ASTRO pipelines on our build);
  state      recorded on a non-Apple device: depth clamp/clip, the colour-write-enable struct and dynamic state, depth-bounds
             dynamic states. A pipeline built from those words has a key no Apple run asks for.
The conversion needs no guess: the bindings come from the SPIR-V OUR build stored in its program cache for exactly that permutation
(a prepare of the list's shader rows writes it), and the Apple form of the state words is what shaders.cpp does on macOS.
Acceptance (`compare`): a converted record must equal, word for word and bindings hash for bindings hash, the record our own harvest
holds for the same stages and draw state.

Commands (python3 -I scripts/nps5lib/kyrebind.py ...):
    table PROGRAMS.bin OUT.tsv            the bindings of every permutation in a program cache (keys and binding numbers, no code).
                                          Bindings follow the build, its codegen words AND the host device (uniform-buffer
                                          bindings need a device feature KosmicKrisp does not have): the table names the cache's
                                          codegen fingerprint and holds for that one only.
    rebind LIST TABLE.tsv OUT [--device apple|keep] [--max-push N] [--codegen FINGERPRINT]
                                          OUT = LIST with every pipeline converted; pipelines with a stage the table does not
                                          hold are dropped and counted. Writes OUT.rebind.txt (inputs, counts). --codegen names
                                          the codegen fingerprint of the rig the list is for: a table of another one is refused
                                          (its bindings are another build's / words' / device's). Required with the ship switch.
                                          --device apple also puts the shader rows' device fields in this device's form (mesh key
                                          layout + subgroup/split/passes, compute LDS placement) and drops graphics permutations
                                          that no pipeline uses and the table cannot build (they only fail the prepare gate).
    inputs PROGRAMS.bin OUT.tsv           the stage inputs of every PIXEL program in a program cache (keys and input slots, no code):
                                          what `link` needs from OUR build's translation of each pixel permutation.
    link LIST INPUTS.tsv OUT [--ps-per-vertex unpack|off|raw]
                                          OUT = LIST with the vertex permutation of every VS+PS pipeline re-keyed with the PS
                                          parameter alias block its pixel program gives (ShaderLinkVertexPixelParameters): the
                                          static key our run builds for that draw. Upstream rows lack the block. Run before
                                          `rebind` (rebind takes such a vertex key's bindings from its twin without the block).
                                          --ps-per-vertex = the profile's KYTY_PS_PER_VERTEX (ASTRO: unpack). Writes OUT.link.txt.
    carry OLD MAP.tsv DONOR[,DONOR..] OUT our list of an OLDER game version -> OUT with every row on the new version's code: MAP =
                                          old code hash -> new code hash (from the static matcher, tools-host/shadermig/shfp.py);
                                          the code fields of a row (offset, size, hashes, user-data count) come from any DONOR
                                          row of the new code (lists of the new version), the static key and input info stay.
                                          Pipelines with a stage without partner are dropped. Then `link` and `rebind`.
    compare CONVERTED REFERENCE           how many REFERENCE records (real run-time records) CONVERTED reproduces exactly
Off by default: nothing calls this; a converted list is a local file. Writing under games/ (also through a symlink) needs
NPS5_LIST_REBIND_SHIP=1 and --codegen equal to the table's fingerprint (lists derived from other people's recordings are shipped only
by a USER decision, and only for the rig the table was made on).
Exit: 0 ok, 1 nothing converted / nothing reproduced, 2 usage or unreadable input."""
import collections, hashlib, os, struct, subprocess, sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kyplst as K  # noqa: E402

FormatError = K.FormatError
SEC_SHADERS, SEC_PERMS, SEC_PIPES = 3, 4, 5
BINDLESS_MARK = 0xb1d1e55              # layout signature tail of a pipeline with the bindless table as set 1 (pipeline/shaders.cpp)
SNAP_MAGIC, SNAP_MAGIC_TESS = 0x324e5350, 0x334e5350
# dynamic states only a non-Apple device has (shaders.cpp): VK_DYNAMIC_STATE_COLOR_WRITE_ENABLE_EXT,
# VK_DYNAMIC_STATE_DEPTH_BOUNDS_TEST_ENABLE, VK_DYNAMIC_STATE_DEPTH_BOUNDS
NON_APPLE_DYNAMIC = (1000381000, 1000267009, 5)
MAX_PUSH_DESCRIPTORS = 32              # KosmicKrisp maxPushDescriptors; the loader sets the signature's word again on the device
KPRC = 0x4352504b


# ---- list sections ----------------------------------------------------------------------------------------------------------
class _R:
    def __init__(self, b):
        self.b, self.p = b, 0

    def get(self, f):
        try:
            v = struct.unpack_from("<" + f, self.b, self.p)
        except struct.error as e:
            raise FormatError("list section: %s" % e)
        self.p += struct.calcsize("<" + f)
        return v[0] if len(v) == 1 else v

    def arr(self, f):
        n = self.get("I")
        if n * struct.calcsize("<" + f) > len(self.b) - self.p:
            raise FormatError("list section: count beyond the section")
        v = struct.unpack_from("<%d%s" % (n, f), self.b, self.p)
        self.p += n * struct.calcsize("<" + f)
        return tuple(v)

    def by(self):
        n = self.get("I")
        if n > len(self.b) - self.p:
            raise FormatError("list section: size beyond the section")
        v = bytes(self.b[self.p:self.p + n])
        self.p += n
        return v


def decode_shaders(raw):
    """-> [identity inputs (stage, hash, user_data_count, code_size, wave, user_data_base, plain, static_state)] and each one's kind."""
    r, out = _R(raw), []
    for _ in range(r.get("I")):
        _file, _off, code_size = r.get("IQI")
        r.get("QQQQIQQQ")
        stage, kind, h, udc, wave, udb, plain = r.get("IBQIIIB")
        static = r.arr("I")
        r.by()
        out.append(((stage, h, udc, code_size, wave, udb, plain, static), kind))
    if r.p != len(raw):
        raise FormatError("shaders section: trailing bytes")
    return out


def decode_perms(raw):
    r = _R(raw)
    out = [(r.get("I"), r.get("I"), r.by()) for _ in range(r.get("I"))]
    if r.p != len(raw):
        raise FormatError("permutations section: trailing bytes")
    return out


def decode_pipes(raw):
    """-> [dict(key, levels, stages [(perm, plain, bindings)], snapshot_words, words)]"""
    r, out = _R(raw), []
    for _ in range(r.get("I")):
        key = r.get("Q")
        levels = r.arr("H")
        stages = [tuple(r.get("IBQ")) for _ in range(r.get("I"))]
        sw = r.get("I")
        words = r.arr("I")
        if sw >= len(words) or words[sw] != len(words) - sw - 1:
            raise FormatError("pipeline %016x: the words are not snapshot + layout signature" % key)
        out.append(dict(key=key, levels=levels, stages=stages, snapshot_words=sw, words=words))
    if r.p != len(raw):
        raise FormatError("pipelines section: trailing bytes")
    return out


def encode_pipes(pipes):
    out = [struct.pack("<I", len(pipes))]
    for p in pipes:
        out.append(struct.pack("<QI%dH" % len(p["levels"]), p["key"], len(p["levels"]), *p["levels"]))
        out.append(struct.pack("<I", len(p["stages"])) + b"".join(struct.pack("<IBQ", *s) for s in p["stages"]))
        out.append(struct.pack("<II%dI" % len(p["words"]), p["snapshot_words"], len(p["words"]), *p["words"]))
    return b"".join(out)


def read_list(path):
    with open(path, "rb") as f:
        version, secs = K.read_sections(f.read())
    by = {s["id"]: s for s in secs}
    for sid in (SEC_SHADERS, SEC_PERMS, SEC_PIPES):
        if sid not in by:
            raise FormatError("%s: no section %d" % (path, sid))
    return version, secs, decode_shaders(by[SEC_SHADERS]["raw"]), decode_perms(by[SEC_PERMS]["raw"]), decode_pipes(by[SEC_PIPES]["raw"])


def perm_key(shaders, perms, index):
    """What names a permutation in any list and in a program cache: the source's identity inputs, the push-data cursor and the
    encoded specialization (the inputs of Kyty's PermutationIdentity)."""
    if index >= len(perms) or perms[index][0] >= len(shaders):
        raise FormatError("permutation %d out of range" % index)
    shader, cursor, spec = perms[index]
    return shaders[shader][0] + (cursor, spec)


# ---- snapshot words (GraphicsPipelineSnapshot::Serialize, pipelineSnapshot.cpp) -----------------------------------------------
def snapshot_fields(w):
    """Word positions of the device-dependent fields; FormatError for words that are not a snapshot."""
    p = [0]

    def u(n=1):
        p[0] += n
        if p[0] > len(w):
            raise FormatError("snapshot ends early")
        return w[p[0] - 1]

    def count(limit):
        n = u()
        if n > limit:
            raise FormatError("snapshot count %d over %d" % (n, limit))
        return n

    magic = u()
    if magic not in (SNAP_MAGIC, SNAP_MAGIC_TESS):
        raise FormatError("not a snapshot (magic %08x)" % magic)
    u(4)                                                   # mesh, view mask, depth format, stencil format
    n = count(8)
    if n:
        u(n)                                               # colour formats
    at = dict(stages=[])
    for _ in range(count(5)):
        at["stages"].append(p[0])                          # the stage's VkShaderStageFlags word
        u(3)                                               # flags, module hash
        n = count(256)
        if n:
            u((n + 3) // 4)                                # entry point name
        u()                                                # required subgroup size
    if magic == SNAP_MAGIC_TESS:
        u()
    n = count(64)
    if n:
        u(3 * n)                                           # vertex bindings
    n = count(64)
    if n:
        u(4 * n)                                           # vertex attributes
    u(6)                                                   # topology, restart, viewports, scissors, clip control, -1..1
    at["depth_clamp"] = p[0]
    u(12)                                                  # clamp, discard, polygon, cull, front, bias enable + 3, line width,
                                                           # has provoking vertex, its mode
    at["has_depth_clip"] = p[0]
    u(2)
    u(6)                                                   # multisample
    u(5)                                                   # has depth-stencil, flags, test, write, compare
    at["depth_bounds_test"] = p[0]
    u(2 + 14 + 2)                                          # bounds test, stencil test, front, back, min, max
    u(7)                                                   # blend flags, logic op enable, logic op, constants
    n = count(8)
    if n:
        u(8 * n)
    at["has_color_write"] = p[0]
    u()
    n = count(8)
    if n:
        u(n)
    at["dynamic_count"] = p[0]
    n = count(64)
    if n:
        u(n)
    at["tail"] = p[0]
    return at


def apple_form(snapshot):
    """The snapshot words an Apple device (KosmicKrisp, MoltenVK) makes for the same draw state (pipeline/shaders.cpp under
    __APPLE__, and the device without VK_EXT_color_write_enable): no depth clamp, no depth-clip struct, no depth-bounds test, no
    colour-write struct, and without the three dynamic states only other devices have. A record already in that form is unchanged."""
    w = list(snapshot)
    at = snapshot_fields(w)
    w[at["depth_clamp"]] = 0
    w[at["has_depth_clip"]] = 0
    w[at["has_depth_clip"] + 1] = 0
    w[at["depth_bounds_test"]] = 0
    d = at["dynamic_count"]
    dynamic = [s for s in w[d + 1:d + 1 + w[d]] if s not in NON_APPLE_DYNAMIC]
    return tuple(w[:at["has_color_write"]] + [0, 0, len(dynamic)] + dynamic + w[at["tail"]:])


# ---- bindings of a module ---------------------------------------------------------------------------------------------------
def spirv_bindings(words):
    """-> ([(binding, VkDescriptorType, count)] of set 0 in declaration order (= CompiledShaderInfo::bindings order: the SPIR-V
    emitter declares one variable per descriptor, spirvEmitterModule.cpp), uses set 1 (the bindless table))."""
    if len(words) < 5 or words[0] != 0x07230203:
        raise FormatError("not SPIR-V")
    binding, dset, bufblock = {}, {}, set()
    ptr, arr, const, sampler, image, sampled, out, seen = {}, {}, {}, set(), {}, set(), [], set()
    bindless = False
    i = 5
    while i < len(words):
        op, wc = words[i] & 0xffff, words[i] >> 16
        if wc == 0 or i + wc > len(words):
            raise FormatError("damaged SPIR-V")
        a = words[i + 1:i + wc]
        try:
            if op == 71 and len(a) >= 3:                   # OpDecorate
                if a[1] == 33:
                    binding[a[0]] = a[2]
                elif a[1] == 34:
                    dset[a[0]] = a[2]
            elif op == 71 and len(a) == 2 and a[1] == 3:   # BufferBlock
                bufblock.add(a[0])
            elif op == 32:                                 # OpTypePointer
                ptr[a[0]] = (a[1], a[2])
            elif op == 28:                                 # OpTypeArray
                arr[a[0]] = (a[1], a[2])
            elif op == 29:                                 # OpTypeRuntimeArray
                arr[a[0]] = (a[1], None)
            elif op == 43:                                 # OpConstant
                const[a[1]] = a[2]
            elif op == 26:
                sampler.add(a[0])
            elif op == 25:                                 # OpTypeImage: dim, sampled
                image[a[0]] = (a[2], a[6])
            elif op == 27:
                sampled.add(a[0])
            elif op == 59 and a[1] in binding:             # OpVariable
                if dset.get(a[1], 0) != 0:
                    bindless = True
                elif binding[a[1]] not in seen:            # typed views of one binding are declared once per view
                    storage, t = ptr[a[0]]
                    n = 1
                    if t in arr:
                        t, length = arr[t]
                        n = const[length] if length is not None else 0
                    if t in sampler:
                        vk = 0
                    elif t in sampled:
                        vk = 1
                    elif t in image:
                        dim, smp = image[t]
                        vk = (5 if smp == 2 else 4) if dim == 5 else (3 if smp == 2 else 2)
                    elif storage == 12 or t in bufblock:
                        vk = 7
                    elif storage == 2:
                        vk = 6
                    else:
                        raise FormatError("binding %d: a type this tool does not know" % binding[a[1]])
                    seen.add(binding[a[1]])
                    out.append((binding[a[1]], vk, n))
        except (KeyError, IndexError):
            raise FormatError("SPIR-V: a binding's type is not declared before it")
        i += wc
    return out, bindless


def bindings_hash(entries):
    """ShaderModuleRegistry's bindings hash (pipelineCache.cpp IdentifyModules): XXH3-64 of (binding, type, count) per descriptor
    in program order, low bit set."""
    return K.xxh3_64(struct.pack("<%dI" % (3 * len(entries)), *[w for e in entries for w in e])) | 1


def _source_key(key):
    """A program cache source key (programDiskCache.cpp BuildSourceKey) -> identity inputs, or None."""
    for variant in (False, True):
        try:
            p = 4
            stage, h, udc, code_size, ns = struct.unpack_from("<IQIII", key, p)
            p += 24
            static = struct.unpack_from("<%dI" % ns, key, p)
            p += 4 * ns
            wave, udb, plain = struct.unpack_from("<IIB", key, p)
            p += 9 + (8 if variant else 0)
            nc = struct.unpack_from("<I", key, p)[0]
            p += 4
            if nc != code_size:
                continue
            p += 4 * nc
            if p != len(key):
                nb = struct.unpack_from("<I", key, p)[0]
                p += 4 + 4 * nb
            if p == len(key):
                return (stage, h, udc, code_size, wave, udb, plain, tuple(static))
        except struct.error:
            pass
    return None


def _program_cache_walk(data, body_fn):
    """A program cache image (KYPROGC1) -> ([(permutation key, body_fn(info bytes, SPIR-V words))], stats). body_fn may raise
    FormatError or struct.error (counted unreadable)."""
    if len(data) < 32 or data[:8] != b"KYPROGC1":
        raise FormatError("not a Kyty program cache")
    name_size = struct.unpack_from("<Q", data, 16)[0]
    if name_size > len(data) - 32:
        raise FormatError("program cache header beyond the file")
    off = 16 + 8 + name_size + 8
    sources, perms, st = {}, [], dict(sources=0, permutations=0, unreadable=0, conflicting=0)
    # the code generation that wrote the cache (build + codegen words + host device facts): the table holds for that one only
    st["fingerprint"] = "".join(chr(c) if 32 < c < 127 else "_" for c in data[24:24 + name_size])
    while off + 24 <= len(data):
        magic, kind, size = struct.unpack_from("<IIQ", data, off)
        if magic != KPRC or size > len(data) - off - 24:
            break
        p = data[off + 24:off + 24 + size]
        off += 24 + size
        try:
            if kind in (1, 4):
                key = _source_key(p[20:20 + struct.unpack_from("<I", p, 16)[0]])
                if key is None:
                    st["unreadable"] += 1
                else:
                    sources[p[:16]] = key
                continue
            cursor, sl = struct.unpack_from("<II", p, 16)
            spec, body = bytes(p[24:24 + sl]), p[24 + sl:]
            if kind == 3:
                body = K._unzstd(body[4:])
            info_size = struct.unpack_from("<I", body, 0)[0]
            nw = struct.unpack_from("<I", body, 4 + info_size)[0]
            perms.append((p[:16], cursor, spec, body_fn(bytes(body[4:4 + info_size]), struct.unpack_from("<%dI" % nw, body, 8 + info_size))))
        except (struct.error, FormatError):
            st["unreadable"] += 1
    out = []
    for digest, cursor, spec, row in perms:
        if digest not in sources:
            st["unreadable"] += 1
            continue
        out.append((sources[digest] + (cursor, spec), row))
    st["sources"] = len(sources)
    return out, st


def program_cache_table(data):
    """A program cache image (KYPROGC1) -> ({permutation key: (entries, bindless)}, stats)."""
    rows, st = _program_cache_walk(data, lambda _info, words: spirv_bindings(words))
    table = {}
    for key, row in rows:
        if key in table and table[key] != (tuple(row[0]), row[1]):
            st["conflicting"] += 1
            continue
        table[key] = (tuple(row[0]), row[1])
    st["permutations"] = len(table)
    return table, st


def write_table(table, path, fingerprint=""):
    with open(path + ".tmp", "w") as f:
        f.write("#codegen %s\n" % fingerprint)
        f.write("#stage\thash\tuser_data_count\tcode_size\twave\tuser_data_base\tplain\tstatic_state\tcursor\tspecialization\tbindings\tbindless\n")
        for key in sorted(table):
            stage, h, udc, cs, wave, udb, plain, static, cursor, spec = key
            entries, bindless = table[key]
            f.write("\t".join([str(stage), "%016x" % h, str(udc), str(cs), str(wave), str(udb), str(plain), ",".join("%x" % w for w in static),
                               str(cursor), spec.hex(), ",".join("%d:%d:%d" % e for e in entries), "1" if bindless else "0"]) + "\n")
    os.replace(path + ".tmp", path)


def table_fingerprint(path):
    with open(path) as f:
        first = f.readline()
    return first[9:].strip() if first.startswith("#codegen ") else ""


def read_table(path):
    table = {}
    with open(path) as f:
        for n, line in enumerate(f, 1):
            if line.startswith("#") or not line.strip():
                continue
            c = line.rstrip("\n").split("\t")
            try:
                if len(c) != 12:
                    raise ValueError("12 columns expected")
                key = (int(c[0]), int(c[1], 16), int(c[2]), int(c[3]), int(c[4]), int(c[5]), int(c[6]),
                       tuple(int(w, 16) for w in c[7].split(",") if w), int(c[8]), bytes.fromhex(c[9]))
                entries = tuple(tuple(int(v) for v in e.split(":")) for e in c[10].split(",") if e)
                if any(len(e) != 3 for e in entries):
                    raise ValueError("binding:type:count expected")
            except ValueError as e:
                raise FormatError("%s line %d: %s" % (path, n, e))
            table[key] = (entries, c[11] == "1")
    return table


# ---- vertex/pixel link: the PS parameter alias block of a vertex static key -------------------------------------------------
# Our build's vertex static key carries the aliases of the pixel program the draw binds (shaderStaticKey.cpp: tag 0x7A11A5, mask,
# one source word per aliased destination; ShaderLinkVertexPixelParameters in shaderPixelParameter.cpp). Upstream Kyty has no such
# block, so an upstream vertex row of a pipeline whose pixel program relocates parameters is another identity than the one our run
# asks for. `link` recomputes the block per VS+PS pipeline from the pixel row and OUR compiled pixel program (its stage inputs, read
# from a program cache), exactly as the draw does, and points the pipeline at a vertex row with that key.
ALIAS_TAG = 0x7A11A5
STAGE_VERTEX, STAGE_PIXEL = 1, 2                           # ShaderType of a list's shader row (shader.h)
INPUT_PARAMETER, INPUT_FIELD = 20, 24                      # IR::StageInputKind::Parameter / ::ParameterField (ShaderIR.h)
# Stored input info layouts of the pinned Kyty (offsetof probe against shader.h at 0d3a62120; the sizes are checked per row):
PIX_INFO_SIZE, PIX_INPUT_NUM, PIX_CUSTOM_MASK, PIX_PARAMETER_MODE = 232, 128, 140, 211
VTX_INFO_SIZE, VTX_LOGICAL_STAGE, VTX_LDS, VTX_UCP = 10216, 10000, 10028, 10036
PS_FLAT_SHADE, PS_OFFSET_MASK, PARAMETER_MODE_RECTANGLE = 0x400, 0x1f, 2
PS_PER_VERTEX_MODES = ("unpack", "off", "raw")             # KYTY_PS_PER_VERTEX=unpack | 0 | native per-vertex (gs / host)


def decode_shader_rows(raw):
    """The shaders section with every row's bytes kept -> [dict(head, stage, static, info)]; head = the row bytes before the
    static key (file, offset, hashes, stage .. plain), info = the stored input info. encode_shader_rows inverts it."""
    r, out = _R(raw), []
    for _ in range(r.get("I")):
        start = r.p
        r.get("IQI")
        r.get("QQQQIQQQ")
        stage = r.get("IBQIIIB")[0]
        head = bytes(raw[start:r.p])
        static = r.arr("I")
        info = r.by()
        out.append(dict(head=head, stage=stage, static=static, info=info))
    if r.p != len(raw):
        raise FormatError("shaders section: trailing bytes")
    return out


def encode_shader_rows(rows):
    return struct.pack("<I", len(rows)) + b"".join(
        r["head"] + struct.pack("<I%dI" % len(r["static"]), len(r["static"]), *r["static"]) + struct.pack("<I", len(r["info"])) + r["info"]
        for r in rows)


def compiled_inputs(info):
    """IR::EncodeCompiledShaderInfo bytes (ProgramCodec.cpp) -> (stage, [(kind, location, component_count)]). Walks the
    resource vectors before ShaderInfo::inputs with their codecs; FormatError when the bytes do not read as one."""
    r = _R(info)
    stage = r.get("I")
    r.get("QIIIII")
    r.get("B")

    def vec(fn):
        n = r.get("I")
        if n > len(info):
            raise FormatError("compiled info: count beyond the bytes")
        return [fn() for _ in range(n)]

    def words():
        r.arr("I")

    vec(lambda: (r.get("7I"), r.get("5B"), r.get("3I"), words()))                                 # buffers
    vec(lambda: (r.get("9I"), r.get("7B"), r.get("3I"), r.get("3B"), r.get("2I"), words()))       # images
    vec(lambda: (r.get("3I"), r.get("5B"), r.get("I")))                                           # samplers
    vec(lambda: r.get("3I"))                                                                      # sampled pairs
    vec(lambda: r.get("2I"))                                                                      # address bases
    inputs = vec(lambda: (r.get("3I"), r.by(), r.get("B")))
    out = []
    for (kind, location, count), _name, per_vertex in inputs:
        if kind > 64 or per_vertex > 1:
            raise FormatError("compiled info: not a stage input (kind %d)" % kind)
        out.append((kind, location, count))
    return stage, out


def program_cache_pixel_inputs(data):
    """A program cache image -> ({pixel permutation key: ((kind, location, count), ...)}, stats). Keys and input slots only."""
    rows, st = _program_cache_walk(data, lambda info, _words: compiled_inputs(info))
    out = {}
    for key, (stage, inputs) in rows:
        if key[0] != STAGE_PIXEL:
            continue
        if key in out and out[key] != tuple(inputs):
            st["conflicting"] += 1
            continue
        out[key] = tuple(inputs)
    st["permutations"] = len(out)
    return out, st


def _key_columns(key):
    stage, h, udc, cs, wave, udb, plain, static, cursor, spec = key
    return [str(stage), "%016x" % h, str(udc), str(cs), str(wave), str(udb), str(plain), ",".join("%x" % w for w in static),
            str(cursor), spec.hex()]


def _parse_key(c):
    return (int(c[0]), int(c[1], 16), int(c[2]), int(c[3]), int(c[4]), int(c[5]), int(c[6]),
            tuple(int(w, 16) for w in c[7].split(",") if w), int(c[8]), bytes.fromhex(c[9]))


def write_inputs(inputs, path, fingerprint=""):
    with open(path + ".tmp", "w") as f:
        f.write("#codegen %s\n" % fingerprint)
        f.write("#stage\thash\tuser_data_count\tcode_size\twave\tuser_data_base\tplain\tstatic_state\tcursor\tspecialization\tinputs(kind:location:count)\n")
        for key in sorted(inputs):
            f.write("\t".join(_key_columns(key) + [",".join("%d:%d:%d" % i for i in inputs[key])]) + "\n")
    os.replace(path + ".tmp", path)


def read_inputs(path):
    out = {}
    with open(path) as f:
        for n, line in enumerate(f, 1):
            if line.startswith("#") or not line.strip():
                continue
            c = line.rstrip("\n").split("\t")
            try:
                if len(c) != 11:
                    raise ValueError("11 columns expected")
                ins = tuple(tuple(int(v) for v in e.split(":")) for e in c[10].split(",") if e)
                if any(len(i) != 3 for i in ins):
                    raise ValueError("kind:location:count expected")
                out[_parse_key(c)] = ins
            except ValueError as e:
                raise FormatError("%s line %d: %s" % (path, n, e))
    return out


def _pixel_fields(info):
    if len(info) != PIX_INFO_SIZE:
        raise FormatError("pixel input info of %d bytes (this Kyty stores %d)" % (len(info), PIX_INFO_SIZE))
    interp = struct.unpack_from("<32I", info, 0)
    return interp, struct.unpack_from("<I", info, PIX_INPUT_NUM)[0], struct.unpack_from("<I", info, PIX_CUSTOM_MASK)[0], info[PIX_PARAMETER_MODE]


def link_aliases(pixel_info, inputs, mode="unpack"):
    """ShaderLinkVertexPixelParameters(vertex, pixel) for a stored pixel input info and OUR pixel program's stage inputs ->
    {destination location: source word} (empty: no aliases). mode = the profile's KYTY_PS_PER_VERTEX (PS_PER_VERTEX_MODES)."""
    interp, input_num, custom, parameter_mode = _pixel_fields(pixel_info)

    def mapped(i):
        return interp[i] & PS_OFFSET_MASK if i < input_num else i

    def flat(i):
        return i < input_num and (interp[i] & PS_FLAT_SHADE) != 0 and not (i < 32 and custom & (1 << i))

    active = [loc for kind, loc, _n in inputs if kind == INPUT_PARAMETER]
    fields = {loc & 31: n for kind, loc, n in inputs if kind == INPUT_FIELD}
    raw_vertex = mode == "raw" and parameter_mode != PARAMETER_MODE_RECTANGLE   # ShaderPixelRawVertexInputs (gs geometry aside)

    def location(inp):                                     # ShaderPixelParameterLocation
        if raw_vertex:
            return mapped(inp)
        used = [False] * 32
        for a in active:
            used[mapped(a) & 31] = True
        group = {}
        for a in active:
            m = mapped(a)
            g = m * 2 + flat(a)
            if g not in group:
                loc = m
                if (g ^ 1) in group:
                    loc = 0
                    while loc < 32 and used[loc]:
                        loc += 1
                    if loc >= 32:
                        raise FormatError("no free location for a relocated parameter")
                group[g] = loc
                used[loc] = True
            if a == inp:
                return group[g]
        return mapped(inp)

    flat_l = smooth_l = 0
    for a in active:
        bit = 1 << (mapped(a) & 31)
        if flat(a):
            flat_l |= bit
        else:
            smooth_l |= bit
    aliases = {}
    if flat_l & smooth_l:
        for a in active:
            src, dst = mapped(a), location(a)
            if dst != src:
                aliases[dst] = src
    for loc in sorted(fields):                             # KYTY_PS_PER_VERTEX=unpack field slots
        packed = fields[loc]
        aliases[loc] = (packed & ~31 & 0xffffffff) | (mapped(packed & 31) & 31)
    return aliases


def vertex_alias_at(vertex_info):
    """Where BuildStageStaticKey puts the alias block in this vertex row's static key (shaderVertexAliases.h)."""
    if len(vertex_info) != VTX_INFO_SIZE:
        raise FormatError("vertex input info of %d bytes (this Kyty stores %d)" % (len(vertex_info), VTX_INFO_SIZE))
    lds, ucp = struct.unpack_from("<I", vertex_info, VTX_LDS)[0], struct.unpack_from("<I", vertex_info, VTX_UCP)[0]
    return 8 + (lds != 0) + (ucp != 0)


def with_aliases(static, at, aliases):
    """The static key with its alias block (if any) replaced by ALIASES' block (none when empty)."""
    s = list(static)
    if at < len(s) and s[at] == ALIAS_TAG:
        if at + 2 > len(s):
            raise FormatError("malformed alias block")
        n = bin(s[at + 1]).count("1")
        if at + 2 + n > len(s):
            raise FormatError("malformed alias block")
        del s[at:at + 2 + n]
    if aliases:
        mask = 0
        for d in aliases:
            mask |= 1 << d
        s[at:at] = [ALIAS_TAG, mask] + [aliases[d] for d in sorted(aliases)]
    return tuple(s)


def strip_aliases(static):
    """The static key without an alias block (a vertex key's block starts at word 8, 9 or 10) -> (key, had_block)."""
    for at in (8, 9, 10):
        if at + 1 < len(static) and static[at] == ALIAS_TAG:
            n = bin(static[at + 1]).count("1")
            if at + 2 + n <= len(static):
                return tuple(static[:at]) + tuple(static[at + 2 + n:]), True
    return tuple(static), False


def link_list(rows, perms, pipes, inputs, mode="unpack"):
    """Per VS+PS pipeline: the vertex permutation re-keyed with the alias block of its pixel program. Rows and permutations are
    appended (never removed: another pipeline may use the old one). -> (rows, perms, pipes, stats)."""
    st = dict(pipelines=len(pipes), vs_ps=0, rectangle=0, other_stages=0, no_pixel_program=0, bad=0, unchanged=0, unchanged_with_aliases=0, linked=0, merged=0, out=0)
    rows, perms = list(rows), list(perms)
    row_index = {(r["head"], r["static"], r["info"]): i for i, r in enumerate(rows)}
    perm_index = {(s, c, sp): i for i, (s, c, sp) in enumerate(perms)}

    def pkey(perm):
        """perm_key of a permutation (identity inputs, cursor, specialization) from the kept row bytes."""
        s, cursor, spec = perms[perm]
        head = rows[s]["head"]
        h, udc, wave, udb, plain = struct.unpack_from("<QIIIB", head, len(head) - 21)
        return (rows[s]["stage"], h, udc, struct.unpack_from("<I", head, 12)[0], wave, udb, plain, tuple(rows[s]["static"]), cursor, spec)

    out, index = [], {}
    for pipe in pipes:
        new = pipe
        stage_rows = [rows[perms[p][0]] if p < len(perms) and perms[p][0] < len(rows) else None for p, _pl, _b in pipe["stages"]]
        kinds = [r["stage"] if r else None for r in stage_rows]
        if kinds != [STAGE_VERTEX, STAGE_PIXEL]:
            st["other_stages"] += 1
        else:
            st["vs_ps"] += 1
            vrow, prow = stage_rows
            try:
                if struct.unpack_from("<I", vrow["info"], VTX_LOGICAL_STAGE)[0] != STAGE_VERTEX:
                    raise LookupError("other")
                if _pixel_fields(prow["info"])[3] == PARAMETER_MODE_RECTANGLE:
                    raise LookupError("rectangle")         # a rectangle list's vertex stage is not linked: no aliases
                ins = inputs.get(pkey(pipe["stages"][1][0]))
                if ins is None:
                    raise LookupError("no_pixel_program")
                static = with_aliases(vrow["static"], vertex_alias_at(vrow["info"]), link_aliases(prow["info"], ins, mode))
            except LookupError as e:
                st["other_stages" if str(e.args[0]) == "other" else str(e.args[0])] += 1
                static = None
            except (FormatError, struct.error):
                st["bad"] += 1
                static = None
            if static is not None and static == tuple(vrow["static"]):
                st["unchanged"] += 1
                st["unchanged_with_aliases"] += strip_aliases(static)[1]
            elif static is not None:
                st["linked"] += 1
                vperm = pipe["stages"][0][0]
                rk = (vrow["head"], static, vrow["info"])
                if rk not in row_index:
                    row_index[rk] = len(rows)
                    rows.append(dict(vrow, static=static))
                pk = (row_index[rk], perms[vperm][1], perms[vperm][2])
                if pk not in perm_index:
                    perm_index[pk] = len(perms)
                    perms.append(pk)
                new = dict(pipe, stages=[(perm_index[pk],) + tuple(pipe["stages"][0][1:])] + list(pipe["stages"][1:]))
        ident = (tuple((p, pl) for p, pl, _b in new["stages"]), tuple(b for _p, _pl, b in new["stages"]), tuple(new["words"]))
        if ident in index:
            st["merged"] += 1
            first = out[index[ident]]
            first["levels"] = tuple(sorted(set(first["levels"]) | set(new["levels"])))
            continue
        index[ident] = len(out)
        out.append(dict(new))
    st["out"] = len(out)
    return rows, perms, out, st


def link_file(list_path, inputs_path, out_path, mode="unpack"):
    with open(list_path, "rb") as f:
        version, secs = K.read_sections(f.read())
    by = {s["id"]: s for s in secs}
    for sid in (SEC_SHADERS, SEC_PERMS, SEC_PIPES):
        if sid not in by:
            raise FormatError("%s: no section %d" % (list_path, sid))
    rows, perms, pipes, st = link_list(decode_shader_rows(by[SEC_SHADERS]["raw"]), decode_perms(by[SEC_PERMS]["raw"]),
                                       decode_pipes(by[SEC_PIPES]["raw"]), read_inputs(inputs_path), mode)
    by[SEC_SHADERS]["raw"] = encode_shader_rows(rows)
    by[SEC_PERMS]["raw"] = struct.pack("<I", len(perms)) + b"".join(struct.pack("<III", s, c, len(sp)) + sp for s, c, sp in perms)
    by[SEC_PIPES]["raw"] = encode_pipes(pipes)
    data = K.write_sections(version, secs, changed={SEC_SHADERS, SEC_PERMS, SEC_PIPES})
    K.read_sections(data)
    with open(out_path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(out_path + ".tmp", out_path)
    with open(out_path + ".link.txt", "w") as f:
        f.write("kyrebind link: vertex rows re-keyed with their pixel program's alias block, LOCAL USE\n")
        f.write("source %s sha256 %s\ninputs %s sha256 %s\ncodegen %s\nps_per_vertex %s\n" % (
            os.path.basename(list_path), _sha(list_path), os.path.basename(inputs_path), _sha(inputs_path),
            table_fingerprint(inputs_path) or "unknown", mode))
        f.write("".join("%s %d\n" % kv for kv in sorted(st.items())))
    return st


# ---- carry: our list of an older game version -> rows of the new version (shadermig 9.2, static row builder) --------------
# A recompiled shader keeps its permutation inputs: on the 01.007 -> 01.019 ASTRO pairs that both lists hold (594 vertex and 661
# pixel stage rows), the static key differs only by the PS alias block (which `link` recomputes) for every vertex row and for 648
# of 661 pixel rows; what changes is the code: its offset, size and hashes, and in 3 rows the user-data count. Those are fields
# of the code, the same in every row of that code, so a row of the NEW code from any list of the new version (our harvest, a
# retargeted list) gives them. The input info is not part of a permutation's identity (only its static key is), so the old
# row's info is kept.
_HEAD = "<IQIQQQQIQQQIBQIIIB"                              # file, offset, code size, 4 hashes, .., stage, kind, hash, udc, wave, udb, plain


def row_hash(row):
    return struct.unpack_from(_HEAD, row["head"])[13]


def read_hash_map(path):
    """old code hash -> new code hash (hex columns; '#' comments; an optional third column, the match class, is ignored)."""
    out = {}
    with open(path) as f:
        for n, line in enumerate(f, 1):
            if line.startswith("#") or not line.strip():
                continue
            c = line.split()
            try:
                out[int(c[0], 16)] = int(c[1], 16)
            except (ValueError, IndexError):
                raise FormatError("%s line %d: old_hash new_hash expected" % (path, n))
    return out


def donor_heads(donor_rows):
    """code hash -> the row head most rows of that code carry (and how many distinct heads there were)."""
    seen = collections.defaultdict(collections.Counter)
    for row in donor_rows:
        seen[row_hash(row)][row["head"]] += 1
    return {h: (c.most_common(1)[0][0], len(c)) for h, c in seen.items()}


def carry_list(rows, perms, pipes, hash_map, heads):
    """Old rows -> rows of the new version's code; pipelines whose every stage carries are kept (state words, levels and
    bindings hashes as recorded: `link` and `rebind` follow). -> (rows, perms, pipes, stats)."""
    st = dict(rows=len(rows), rows_same_code=0, rows_new_code=0, rows_no_partner=0, rows_head_ambiguous=0,
              pipelines=len(pipes), kept=0, dropped=0)
    new_rows, ok = [], []
    for row in rows:
        h = row_hash(row)
        target = h if h in heads else hash_map.get(h)
        if target is None or target not in heads:
            st["rows_no_partner"] += 1
            new_rows.append(row)
            ok.append(False)
            continue
        head, n = heads[target]
        if struct.unpack_from(_HEAD, head)[11] != row["stage"]:
            st["rows_no_partner"] += 1
            new_rows.append(row)
            ok.append(False)
            continue
        st["rows_same_code" if target == h else "rows_new_code"] += 1
        st["rows_head_ambiguous"] += n > 1
        new_rows.append(dict(row, head=head))
        ok.append(True)
    out = []
    for pipe in pipes:
        if all(p < len(perms) and perms[p][0] < len(ok) and ok[perms[p][0]] for p, _pl, _b in pipe["stages"]):
            out.append(pipe)
        else:
            st["dropped"] += 1
    used_perms = sorted({p for pipe in out for p, _pl, _b in pipe["stages"]})
    used_rows = sorted({perms[p][0] for p in used_perms})
    row_at = {r: i for i, r in enumerate(used_rows)}
    perm_at = {p: i for i, p in enumerate(used_perms)}
    st["kept"] = len(out)
    return ([new_rows[r] for r in used_rows], [(row_at[perms[p][0]],) + tuple(perms[p][1:]) for p in used_perms],
            [dict(p, stages=[(perm_at[s[0]],) + tuple(s[1:]) for s in p["stages"]]) for p in out], st)


def carry_file(old_path, map_path, donor_paths, out_path):
    with open(old_path, "rb") as f:
        version, secs = K.read_sections(f.read())
    by = {s["id"]: s for s in secs}
    for sid in (SEC_SHADERS, SEC_PERMS, SEC_PIPES):
        if sid not in by:
            raise FormatError("%s: no section %d" % (old_path, sid))
    donor_rows, donor_header = [], None
    for path in donor_paths:
        with open(path, "rb") as f:
            _v, dsecs = K.read_sections(f.read())
        dby = {s["id"]: s for s in dsecs}
        if SEC_SHADERS not in dby:
            raise FormatError("%s: no shaders section" % path)
        donor_rows += decode_shader_rows(dby[SEC_SHADERS]["raw"])
        if donor_header is None and 1 in dby:
            donor_header = dby[1]["raw"]                   # title, version: the new game's
    rows, perms, pipes, st = carry_list(decode_shader_rows(by[SEC_SHADERS]["raw"]), decode_perms(by[SEC_PERMS]["raw"]),
                                        decode_pipes(by[SEC_PIPES]["raw"]), read_hash_map(map_path), donor_heads(donor_rows))
    changed = {SEC_SHADERS, SEC_PERMS, SEC_PIPES}
    if donor_header is not None and 1 in by:
        by[1]["raw"] = donor_header
        changed.add(1)
    by[SEC_SHADERS]["raw"] = encode_shader_rows(rows)
    by[SEC_PERMS]["raw"] = struct.pack("<I", len(perms)) + b"".join(struct.pack("<III", s, c, len(sp)) + sp for s, c, sp in perms)
    by[SEC_PIPES]["raw"] = encode_pipes(pipes)
    data = K.write_sections(version, secs, changed=changed)
    K.read_sections(data)
    with open(out_path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(out_path + ".tmp", out_path)
    with open(out_path + ".carry.txt", "w") as f:
        f.write("kyrebind carry: rows of the old version re-pointed at the new version's code\n")
        f.write("source %s sha256 %s\nmap %s sha256 %s\n" % (os.path.basename(old_path), _sha(old_path), os.path.basename(map_path), _sha(map_path)))
        f.write("".join("donor %s sha256 %s\n" % (os.path.basename(p), _sha(p)) for p in donor_paths))
        f.write("".join("%s %d\n" % kv for kv in sorted(st.items())))
    return st


# ---- device rows: shader-row fields our build derives from the host device ------------------------------------------------
# A list of another build or device carries, in its SHADER rows, fields the replay re-derives on this device. Two of them decide
# whether our run ever asks for the permutation (box 3, 2026-12-01, rebind3):
#  mesh     upstream rows use the static-key layout before `passes` and the tessellation word (24 words where ours has 26), and the
#           recorder's host subgroup size and split-groups flag. The replay rebuilds the key from the input info with this device's
#           values (ShaderPrecompile source load, pipelineCache.cpp), so the module is fine, but the ROW's key is not the module's:
#           `table` lookups miss and every upstream mesh pipeline was dropped (199 of 199; booster_construction then compiled
#           4 mesh+pixel pipelines live that upstream holds). Upgrade: subgroup and split = this device's, + passes, + tess 0.
#  compute  LDS above the device's shared-memory limit (ASTRO: 48 KiB, KosmicKrisp 32 KiB) lives in a device buffer (PlanComputeLds:
#           lds_storage + key bit 31). The replay takes lds_storage from the stored input info as it is, so an upstream row with it
#           off compiles a 48 KiB threadgroup and KosmicKrisp refuses the pipeline (the prepare gate's 2 failed compute prewarms).
APPLE_MESH_SUBGROUP, APPLE_MESH_SPLIT, APPLE_MESH_MAX_INVOCATIONS = 32, 1, 1024   # M5/M4 KosmicKrisp (program cache, 9 of 9 rows)
APPLE_MAX_SHARED_BYTES = 32768                             # maxComputeSharedMemorySize, KosmicKrisp
STAGE_MESH, STAGE_COMPUTE = 5, 4
COMPUTE_LDS_STORAGE = {96: 60}                             # offsetof(ShaderComputeInputInfo, lds_storage) by stored info size
_STATIC_TAGS = (0x1d500000, 0x55c90000, 0x1b5e0000, 0x7e7e0000)
MESH_OLD_WORDS, MESH_NEW_WORDS = 14, 16                    # words after threads_num[0]: old layout, ours (+ passes, + tess)


def mesh_block_at(static):
    """Index of threads_num[0] in a vertex/mesh static key (BuildStageStaticKey), or None when the key does not read as one."""
    w = list(static)
    i = 8
    while i < len(w):
        if w[i] == 0x7A11A5:
            if i + 1 >= len(w):
                return None
            i += 2 + bin(w[i + 1]).count("1")
        elif (w[i] & 0xffff0000) in _STATIC_TAGS:
            i += 1
        else:
            break
    if i >= len(w) or w[i] not in (0, 1):
        return None
    if w[i] == 1:                                          # clip space scale/offset/half extent: not seen on mesh rows
        return None
    return i + 1 if i + 1 < len(w) else None


def mesh_passes(threads, wave, subgroup, max_invocations):
    """MeshInputInfo::PassesFor (shader.h)."""
    waves = (threads[0] * threads[1] * threads[2] + wave - 1) // wave
    host = waves * min(subgroup, wave)
    for count in range(1, waves + 1):
        if waves % count == 0 and host // count <= max_invocations:
            return count
    return 1 if waves == 0 else 0


def upgrade_mesh_static(static, subgroup=APPLE_MESH_SUBGROUP, split=APPLE_MESH_SPLIT, max_invocations=APPLE_MESH_MAX_INVOCATIONS):
    """-> (static in our layout with this device's mesh words, 'upgraded' | 'device' | 'ours' | 'unknown')."""
    at = mesh_block_at(static)
    w = list(static)
    if at is None or w[at] == 0:
        return tuple(static), "unknown"
    rest = len(w) - at - 1
    if rest == MESH_OLD_WORDS:
        how = "upgraded"
    elif rest == MESH_NEW_WORDS:
        how = "ours"
    else:
        return tuple(static), "unknown"
    t = (w[at], w[at + 1], w[at + 2])
    wave = w[at + 3]
    w[at + 4] = subgroup
    w[at + 13] = split
    passes = mesh_passes(t, wave, subgroup, max_invocations)
    if how == "upgraded":
        w += [passes, 0]
    else:
        w[at + 15] = passes
        if tuple(w) != tuple(static):
            how = "device"
    return tuple(w), how


def place_compute_lds(row, limit=APPLE_MAX_SHARED_BYTES):
    """A compute row with its LDS placed as PlanComputeLds places it on this device. -> (row, changed)."""
    at = COMPUTE_LDS_STORAGE.get(len(row["info"]))
    if row["stage"] != STAGE_COMPUTE or at is None or len(row["static"]) < 5:
        return row, False
    lds = row["static"][4] & 0xffff
    want = 1 if lds * 4 > limit else 0
    static = list(row["static"])
    static[4] = lds | (want << 31)
    info = bytearray(row["info"])
    info[at] = want
    if tuple(static) == tuple(row["static"]) and bytes(info) == row["info"]:
        return row, False
    return dict(row, static=tuple(static), info=bytes(info)), True


def device_rows(rows, max_shared=APPLE_MAX_SHARED_BYTES, mesh_subgroup=APPLE_MESH_SUBGROUP, mesh_split=APPLE_MESH_SPLIT,
                mesh_max_invocations=APPLE_MESH_MAX_INVOCATIONS):
    """Shader rows with the device-derived fields of this device (above). -> (rows, stats)."""
    st = dict(mesh_upgraded=0, mesh_device=0, mesh_unknown=0, compute_lds_placed=0)
    out = []
    for row in rows:
        if row["stage"] == STAGE_MESH:
            static, how = upgrade_mesh_static(row["static"], mesh_subgroup, mesh_split, mesh_max_invocations)
            if how == "upgraded":
                st["mesh_upgraded"] += 1
            elif how == "device":
                st["mesh_device"] += 1
            elif how == "unknown":
                st["mesh_unknown"] += 1
            row = dict(row, static=static)
        elif row["stage"] == STAGE_COMPUTE:
            row, changed = place_compute_lds(row, max_shared)
            st["compute_lds_placed"] += changed
        out.append(row)
    return out, st


def prune_unbuildable(rows, perms, pipes, buildable):
    """Drops graphics permutations no pipeline uses AND the table cannot build (buildable(perm index) False): the prepare would only
    skip them ("not-published", a release-gate FAIL; carried 01.007 pixel rows whose pipelines `rebind` dropped). Compute
    permutations stay (they have no pipeline records). Rows left without permutations go too. -> (rows, perms, pipes, dropped)."""
    used = {p for pipe in pipes for p, _pl, _b in pipe["stages"]}
    keep = [i for i, pm in enumerate(perms)
            if i in used or rows[pm[0]]["stage"] == STAGE_COMPUTE or buildable(i)]
    if len(keep) == len(perms):
        return rows, perms, pipes, 0
    had_perm = {pm[0] for pm in perms}
    keep_rows = sorted({perms[i][0] for i in keep} | (set(range(len(rows))) - had_perm))
    row_at = {r: n for n, r in enumerate(keep_rows)}
    perm_at = {p: n for n, p in enumerate(keep)}
    new_perms = [(row_at[perms[p][0]],) + tuple(perms[p][1:]) for p in keep]
    new_pipes = [dict(p, stages=[(perm_at[s[0]],) + tuple(s[1:]) for s in p["stages"]]) for p in pipes]
    return [rows[r] for r in keep_rows], new_perms, new_pipes, len(perms) - len(keep)


# ---- the conversion ---------------------------------------------------------------------------------------------------------
def split_words(pipe):
    sw = pipe["snapshot_words"]
    return tuple(pipe["words"][:sw]), tuple(pipe["words"][sw + 1:])


def rebind_pipeline(pipe, stage_rows, device="apple", max_push=MAX_PUSH_DESCRIPTORS):
    """One pipeline with this build's bindings. stage_rows: per stage (entries, bindless) of OUR module. The state words are kept
    (device="keep") or put in the Apple form; the layout signature is rebuilt the way CreatePipelineInternal builds it: each
    stage's bindings under that stage's flag, sorted when the layout is interned, the push-descriptor word from the descriptor
    count, the bindless marker when a stage samples the bindless table. -> new pipe dict."""
    snapshot, signature = split_words(pipe)
    if len(signature) < 4 or len(stage_rows) != len(pipe["stages"]):
        raise FormatError("pipeline %016x: no layout signature" % pipe["key"])
    if device == "apple":
        snapshot = apple_form(snapshot)
    flags = [snapshot[i] for i in snapshot_fields(snapshot)["stages"]]
    if len(flags) != len(pipe["stages"]):
        raise FormatError("pipeline %016x: %d stages in the record, %d in the snapshot" % (pipe["key"], len(pipe["stages"]), len(flags)))
    entries, stages, bindless = [], [], False
    for (perm, plain, _old), (row, row_bindless), flag in zip(pipe["stages"], stage_rows, flags):
        entries += [(b, t, n, flag) for b, t, n in row]
        stages.append((perm, plain, bindings_hash(row)))
        bindless = bindless or row_bindless
    if signature[0] == 1:                                  # interned layout: canonical (sorted) order
        entries.sort()
    push = 1 if sum(e[2] for e in entries) <= max_push else 0
    sig = [signature[0], push, signature[2], signature[3]] + [w for e in entries for w in e] + ([BINDLESS_MARK] if bindless else [])
    return dict(key=pipe["key"], levels=pipe["levels"], stages=stages, snapshot_words=len(snapshot),
                words=tuple(snapshot) + (len(sig),) + tuple(sig))


def table_lookup(table, key, st=None):
    """The table row of a permutation. A vertex key with a PS alias block that the table lacks takes the bindings of its
    twin without the block: the block changes the outputs, never the descriptors (94 of 94 such pairs in the 01.019 union
    program cache, 2026-12-01), so `link`ed rows convert without another table prepare."""
    row = table.get(key)
    if row is None and key[0] == STAGE_VERTEX:
        bare, had = strip_aliases(key[7])
        if had:
            row = table.get(key[:7] + (bare,) + key[8:])
            if row is not None and st is not None:
                st["alias_twin"] += 1
    return row


def rebind_list(shaders, perms, pipes, table, device="apple", max_push=MAX_PUSH_DESCRIPTORS):
    """-> (converted pipelines, merged where two records became one; stats)."""
    st = dict(pipelines=len(pipes), converted=0, unchanged=0, no_module=0, bad=0, merged=0, out=0, alias_twin=0)

    def lookup(key):
        return table_lookup(table, key, st)

    out, index = [], {}
    for pipe in pipes:
        try:
            rows = [lookup(perm_key(shaders, perms, perm)) for perm, _plain, _b in pipe["stages"]]
            if any(r is None for r in rows):
                st["no_module"] += 1
                continue
            new = rebind_pipeline(pipe, rows, device, max_push)
        except FormatError:
            st["bad"] += 1
            continue
        if new["stages"] == list(pipe["stages"]) and new["words"] == tuple(pipe["words"]):
            st["unchanged"] += 1
        else:
            st["converted"] += 1
        ident = (tuple((p, pl) for p, pl, _b in new["stages"]), tuple(b for _p, _pl, b in new["stages"]), new["words"])
        if ident in index:
            st["merged"] += 1
            first = out[index[ident]]
            first["levels"] = tuple(sorted(set(first["levels"]) | set(new["levels"])))
            continue
        index[ident] = len(out)
        out.append(new)
    st["out"] = len(out)
    return out, st


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def rebind_file(list_path, table_path, out_path, device="apple", max_push=MAX_PUSH_DESCRIPTORS):
    version, secs, shaders, perms, pipes = read_list(list_path)
    by = {s["id"]: s for s in secs}
    rows = decode_shader_rows(by[SEC_SHADERS]["raw"])
    dst = dict(mesh_upgraded=0, mesh_device=0, mesh_unknown=0, compute_lds_placed=0)
    if device == "apple":                                  # shader rows first: the table is keyed by OUR rows' keys
        rows, dst = device_rows(rows)
        shaders = decode_shaders(encode_shader_rows(rows))
    table = read_table(table_path)
    out, st = rebind_list(shaders, perms, pipes, table, device, max_push)
    st.update(dst)
    rows, perms, out, st["orphans_dropped"] = prune_unbuildable(
        rows, perms, out, lambda i: table_lookup(table, perm_key(shaders, perms, i)) is not None)
    by[SEC_SHADERS]["raw"] = encode_shader_rows(rows)
    by[SEC_PERMS]["raw"] = struct.pack("<I", len(perms)) + b"".join(struct.pack("<III", s, c, len(sp)) + sp for s, c, sp in perms)
    by[SEC_PIPES]["raw"] = encode_pipes(out)
    data = K.write_sections(version, secs, changed={SEC_SHADERS, SEC_PERMS, SEC_PIPES})
    K.read_sections(data)                                  # the written file must read back with valid checksums
    with open(out_path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(out_path + ".tmp", out_path)
    with open(out_path + ".rebind.txt", "w") as f:
        f.write("kyrebind: converted list, LOCAL USE (shipping a list derived from other recordings is a USER decision)\n")
        f.write("source %s sha256 %s\ntable %s sha256 %s\ncodegen %s\ndevice %s max_push %d\n" % (
            os.path.basename(list_path), _sha(list_path), os.path.basename(table_path), _sha(table_path),
            table_fingerprint(table_path) or "unknown", device, max_push))
        f.write("".join("%s %d\n" % kv for kv in sorted(st.items())))
    return st


def compare(converted_path, reference_path):
    """The acceptance count: REFERENCE records (run-time records of our own harvest) on stage tuples CONVERTED also holds, and
    how many of them CONVERTED reproduces exactly (stage permutations, bindings hashes, state words and layout signature)."""
    def records(path):
        _v, _secs, shaders, perms, pipes = read_list(path)
        return {(tuple((perm_key(shaders, perms, p), pl) for p, pl, _b in x["stages"]), tuple(b for _p, _pl, b in x["stages"]),
                 tuple(x["words"])) for x in pipes}
    conv, ref = records(converted_path), records(reference_path)
    tuples = {c[0] for c in conv}
    shared = {r for r in ref if r[0] in tuples}
    return dict(converted=len(conv), reference=len(ref), reference_on_shared_stages=len(shared), reproduced=len(shared & conv),
                converted_on_new_stages=sum(c[0] not in {r[0] for r in ref} for c in conv))


def _under_games(path):
    """True when PATH lands in a games/ tree, also through a symlinked directory (review 2026-12-01: abspath alone let
    /tmp/link/pipelines.kyplst with /tmp/link -> <repo>/games/PPSA... past the ship switch)."""
    return any("games" in p.split(os.sep)[:-1] for p in (os.path.abspath(path), os.path.realpath(path)))


def codegen_guard(table_path, want):
    """None when the table may be used for a rig with codegen fingerprint WANT (None = not asked), else the reason."""
    if want is None:
        return None
    have = table_fingerprint(table_path)
    if not have:
        return "%s names no codegen fingerprint: it cannot be matched to the rig %s" % (table_path, want)
    if have != want:
        return "%s is for codegen %s, not the rig's %s: its bindings are another build's, words' or device's" % (table_path, have, want)
    return None


def main(argv):
    try:
        if len(argv) == 3 and argv[0] == "table":
            with open(argv[1], "rb") as f:
                table, st = program_cache_table(f.read())
            write_table(table, argv[2], st["fingerprint"])
            print("kyrebind: %(permutations)d permutations of %(sources)d sources, %(unreadable)d unreadable, %(conflicting)d conflicting" % st)
            return 0 if table else 1
        if len(argv) >= 4 and argv[0] == "rebind":
            device, max_push, codegen, rest = "apple", MAX_PUSH_DESCRIPTORS, None, argv[4:]
            while rest:
                if rest[0] == "--device" and len(rest) >= 2 and rest[1] in ("apple", "keep"):
                    device = rest[1]
                elif rest[0] == "--max-push" and len(rest) >= 2 and rest[1].isdigit():
                    max_push = int(rest[1])
                elif rest[0] == "--codegen" and len(rest) >= 2 and rest[1].strip():
                    codegen = rest[1].strip()
                else:
                    raise FormatError("unknown option %s" % rest[0])
                rest = rest[2:]
            if _under_games(argv[3]):
                if os.environ.get("NPS5_LIST_REBIND_SHIP") != "1":
                    print("kyrebind: %s is in a games/ tree: a converted list is local until the USER decides (NPS5_LIST_REBIND_SHIP=1)" % argv[3], file=sys.stderr)
                    return 2
                if codegen is None:
                    print("kyrebind: writing into a games/ tree needs --codegen FINGERPRINT (the rig the list ships for)", file=sys.stderr)
                    return 2
            why = codegen_guard(argv[2], codegen)
            if why:
                print("kyrebind: %s" % why, file=sys.stderr)
                return 2
            st = rebind_file(argv[1], argv[2], argv[3], device, max_push)
            print("kyrebind: %(pipelines)d pipelines: %(converted)d converted, %(unchanged)d already ours, %(no_module)d without a module "
                  "in the table, %(bad)d unreadable; %(merged)d merged -> %(out)d written; rows: %(mesh_upgraded)d mesh keys upgraded, "
                  "%(mesh_device)d mesh device words, %(mesh_unknown)d mesh unread, %(compute_lds_placed)d compute LDS placed; "
                  "%(orphans_dropped)d unbuildable permutations without a pipeline dropped" % st)
            return 0 if st["out"] else 1
        if len(argv) == 3 and argv[0] == "inputs":
            with open(argv[1], "rb") as f:
                inputs, st = program_cache_pixel_inputs(f.read())
            write_inputs(inputs, argv[2], st["fingerprint"])
            print("kyrebind: %(permutations)d pixel permutations of %(sources)d sources, %(unreadable)d unreadable, %(conflicting)d conflicting" % st)
            return 0 if inputs else 1
        if len(argv) >= 4 and argv[0] == "link":
            mode, rest = "unpack", argv[4:]
            while rest:
                if rest[0] == "--ps-per-vertex" and len(rest) >= 2 and rest[1] in PS_PER_VERTEX_MODES:
                    mode = rest[1]
                else:
                    raise FormatError("unknown option %s" % rest[0])
                rest = rest[2:]
            if _under_games(argv[3]) and os.environ.get("NPS5_LIST_REBIND_SHIP") != "1":
                print("kyrebind: %s is in a games/ tree: a linked list is local until the USER decides (NPS5_LIST_REBIND_SHIP=1)" % argv[3], file=sys.stderr)
                return 2
            st = link_file(argv[1], argv[2], argv[3], mode)
            print("kyrebind: %(pipelines)d pipelines, %(vs_ps)d vertex+pixel: %(linked)d linked (new vertex key), %(unchanged)d unchanged (%(unchanged_with_aliases)d with an alias block), "
                  "%(no_pixel_program)d without a pixel program in the inputs, %(rectangle)d rectangle, %(bad)d unreadable; "
                  "%(merged)d merged -> %(out)d written" % st)
            return 0 if st["out"] else 1
        if len(argv) == 5 and argv[0] == "carry":
            if _under_games(argv[4]) and os.environ.get("NPS5_LIST_REBIND_SHIP") != "1":
                print("kyrebind: %s is in a games/ tree: a carried list is local until checked (NPS5_LIST_REBIND_SHIP=1)" % argv[4], file=sys.stderr)
                return 2
            st = carry_file(argv[1], argv[2], [p for p in argv[3].split(",") if p], argv[4])
            print("kyrebind: %(rows)d rows: %(rows_same_code)d same code, %(rows_new_code)d on the new code, %(rows_no_partner)d without a "
                  "partner (%(rows_head_ambiguous)d with several donor heads); %(pipelines)d pipelines: %(kept)d kept, %(dropped)d dropped" % st)
            return 0 if st["kept"] else 1
        if len(argv) == 3 and argv[0] == "compare":
            st = compare(argv[1], argv[2])
            print("kyrebind: reference %(reference)d records, %(reference_on_shared_stages)d on stages the converted list holds, "
                  "%(reproduced)d reproduced exactly; converted %(converted)d records, %(converted_on_new_stages)d on stages new to the reference" % st)
            return 0 if st["reproduced"] else 1
    except (OSError, FormatError) as e:
        print("kyrebind: %s" % e, file=sys.stderr)
        return 2
    print(__doc__.split("Commands")[1].split("Exit")[0].strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
