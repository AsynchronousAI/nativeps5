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
    compare CONVERTED REFERENCE           how many REFERENCE records (real run-time records) CONVERTED reproduces exactly
Off by default: nothing calls this; a converted list is a local file. Writing under games/ (also through a symlink) needs
NPS5_LIST_REBIND_SHIP=1 and --codegen equal to the table's fingerprint (lists derived from other people's recordings are shipped only
by a USER decision, and only for the rig the table was made on).
Exit: 0 ok, 1 nothing converted / nothing reproduced, 2 usage or unreadable input."""
import hashlib, os, struct, subprocess, sys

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


def program_cache_table(data):
    """A program cache image (KYPROGC1) -> ({permutation key: (entries, bindless)}, stats)."""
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
            perms.append((p[:16], cursor, spec, spirv_bindings(struct.unpack_from("<%dI" % nw, body, 8 + info_size))))
        except (struct.error, FormatError):
            st["unreadable"] += 1
    table = {}
    for digest, cursor, spec, row in perms:
        if digest not in sources:
            st["unreadable"] += 1
            continue
        key = sources[digest] + (cursor, spec)
        if key in table and table[key] != (tuple(row[0]), row[1]):
            st["conflicting"] += 1
            continue
        table[key] = (tuple(row[0]), row[1])
    st["sources"], st["permutations"] = len(sources), len(table)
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


def rebind_list(shaders, perms, pipes, table, device="apple", max_push=MAX_PUSH_DESCRIPTORS):
    """-> (converted pipelines, merged where two records became one; stats)."""
    st = dict(pipelines=len(pipes), converted=0, unchanged=0, no_module=0, bad=0, merged=0, out=0)
    out, index = [], {}
    for pipe in pipes:
        try:
            rows = [table.get(perm_key(shaders, perms, perm)) for perm, _plain, _b in pipe["stages"]]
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
    out, st = rebind_list(shaders, perms, pipes, read_table(table_path), device, max_push)
    for s in secs:
        if s["id"] == SEC_PIPES:
            s["raw"] = encode_pipes(out)
    data = K.write_sections(version, secs, changed={SEC_PIPES})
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
                  "in the table, %(bad)d unreadable; %(merged)d merged -> %(out)d written" % st)
            return 0 if st["out"] else 1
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
