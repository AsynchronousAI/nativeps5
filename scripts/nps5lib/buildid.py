"""Which build of a game an executable is, whatever form the player's dump keeps it in. Python 3, stdlib only.

A dump can hold the same `eboot.bin` in three forms: the SELF as the console stores it, a fake-signed SELF (debug
packages; both start with 54 14 F5 EE or 4F 15 3D 1D) or the plain ELF that an unwrapper writes. The whole-file SHA-256
differs between the three, but the program inside is the same: the ELF program-header table and the bytes of every
loadable segment. The canonical build ID is the SHA-256 of exactly that (format `nps5canon/1`, below), so one
`canon=` word on a `build` row of games/<id>/game.tsv names the build in every form. The whole-file `eboot=` word stays
(older tools and the patch tool key on it); `nps5 run` takes the canonical ID only when the binary's own build ID
(the whole-file SHA-256 the translator embeds) is not a build row.

nps5canon/1 = sha256( "nps5canon/1\\n" + u16 e_type + u16 e_machine + u64 e_entry + u16 phnum
                     + every program header as 8 little-endian fields (type, flags, offset, vaddr, paddr, filesz, memsz, align)
                     + for each PT_LOAD / PT_SCE_RELRO / PT_SCE_DYNLIBDATA header with filesz > 0, in table order: its filesz bytes )
Section headers, signatures, digests and the SELF's own header are left out on purpose: they are what differs between forms.
A SELF segment that is still compressed or encrypted cannot be read; that dump gets no canonical ID (and says why).
The SELF side follows ps5recomp's unwrapper (pkg/elfloader/self.go ExtractELFFromSELF) on every rule that decides which bytes are
taken: the ELF header after the entry table (else the first ELF magic after it, else anywhere past byte 0), the first entry with
blocks, data inside the file and a non-zero size for a segment, x86-64 only. A file that names an unwrapped image far larger than
itself (a corrupt program-header table) gets no ID instead of a huge allocation.

Files are mapped and package members are read in ranges (pkgsource.PkgReader); only unwrap_sha256 builds the unwrapped
image in memory (the size of the ELF), once per file (the per-machine cache remembers every result)."""
import hashlib, json, mmap, os, struct

FORMAT = "nps5canon/1"
SELF_MAGICS = (bytes.fromhex("4f153d1d"), bytes.fromhex("5414f5ee"))
ELF_MAGIC = b"\x7fELF"
PT_LOAD, PT_SCE_DYNLIBDATA, PT_SCE_RELRO = 1, 0x61000000, 0x61000010
LOADABLE = (PT_LOAD, PT_SCE_DYNLIBDATA, PT_SCE_RELRO)
SELF_HDR, SELF_ENT = 0x20, 0x20
PROP_ENCRYPTED, PROP_COMPRESSED, PROP_BLOCKS = 1 << 1, 1 << 3, 1 << 11
CHUNK = 1 << 22
CACHE_NAME = "buildid-cache.json"
EM_X86_64 = 62
UNWRAP_SLACK = 64 << 20        # the unwrapped ELF is at most about the SELF's size (padding between segments); never 2x + this


class Unreadable(Exception):
    """The file is no executable we can name (not SELF/ELF, truncated, or still compressed/encrypted)."""


class FileReader:
    """Random access to a file through one read-only mapping."""

    def __init__(self, path):
        self.path = path
        self.f = open(path, "rb")
        self.size = os.fstat(self.f.fileno()).st_size
        self.m = mmap.mmap(self.f.fileno(), 0, access=mmap.ACCESS_READ) if self.size else b""

    def read(self, off, n):
        if off < 0 or n < 0 or off + n > self.size:
            raise Unreadable("%s: range %d+%d is beyond the end (%d bytes)" % (os.path.basename(self.path), off, n, self.size))
        return self.m[off:off + n]

    def close(self):
        if self.size:
            self.m.close()
        self.f.close()


def form_of(head):
    """'self' | 'elf' | None from the first 4 bytes."""
    if head[:4] in SELF_MAGICS:
        return "self"
    if head[:4] == ELF_MAGIC:
        return "elf"
    return None


def _ehdr(b):
    if len(b) < 64 or b[:4] != ELF_MAGIC or b[4] != 2:
        raise Unreadable("no 64-bit ELF header")
    e_type, e_machine = struct.unpack_from("<HH", b, 16)
    e_entry, e_phoff = struct.unpack_from("<QQ", b, 24)
    phentsize, phnum = struct.unpack_from("<HH", b, 54)
    if phnum == 0 or phentsize < 56:
        raise Unreadable("ELF has no program headers")
    return e_type, e_machine, e_entry, e_phoff, phentsize, phnum


def _phdrs(table, phentsize, phnum):
    return [struct.unpack_from("<IIQQQQQQ", table, i * phentsize) for i in range(phnum)]


def _segments_elf(r):
    e = r.read(0, 64)
    e_type, e_machine, e_entry, phoff, phes, phnum = _ehdr(e)
    ph = _phdrs(r.read(phoff, phes * phnum), phes, phnum)
    segs = []
    for i, p in enumerate(ph):
        if p[0] in LOADABLE and p[5]:
            segs.append((i, p[2], p[5]))                   # (index, file offset, length)
    return (e_type, e_machine, e_entry, ph), segs


def _find(r, needle, start):
    """First offset >= start of `needle` in the reader, or -1 (read in chunks; a package member is not mapped)."""
    pos = max(0, start)
    while pos < r.size:
        k = min(CHUNK, r.size - pos)
        i = r.read(pos, k).find(needle)
        if i >= 0:
            return pos + i
        if pos + k >= r.size:
            break
        pos += k - (len(needle) - 1)
    return -1


def _elf_offset(r, n):
    """Where the SELF's ELF header is, as ps5recomp's unwrapper finds it: after the 16-aligned entry table, else the first ELF
    magic from there on, else the first one in the file past byte 0. Raises Unreadable."""
    eoff = (SELF_HDR + n * SELF_ENT + 0xF) & ~0xF
    if eoff + 64 <= r.size and r.read(eoff, 4) == ELF_MAGIC:
        return eoff
    i = _find(r, ELF_MAGIC, eoff) if eoff < r.size else -1
    if i < 0:
        i = _find(r, ELF_MAGIC, 0)
        if i <= 0:
            raise Unreadable("SELF without an ELF header")
    if i + 64 > r.size:
        raise Unreadable("SELF's ELF header is truncated")
    return i


def _self_entry(ents, idx, size):
    """The SELF entry ps5recomp's unwrapper takes for program header `idx`: the first one with blocks for that index whose
    data starts inside the file and is not empty. -> (props, offset, size) or None."""
    for props, off, fsz, _msz in ents:
        if props & PROP_BLOCKS and ((props >> 20) & 0xFFFF) == idx and off < size and fsz:
            return props, off, fsz
    return None


def _segments_self(r):
    hdr = r.read(0, SELF_HDR)
    n = struct.unpack_from("<H", hdr, 0x18)[0]
    if n == 0 or n > 4096:
        raise Unreadable("SELF entry count %d" % n)
    ents = [struct.unpack_from("<QQQQ", r.read(SELF_HDR + i * SELF_ENT, SELF_ENT)) for i in range(n)]
    eoff = _elf_offset(r, n)
    e = r.read(eoff, 64)
    e_type, e_machine, e_entry, phoff, phes, phnum = _ehdr(e)
    if e_machine != EM_X86_64:
        raise Unreadable("SELF's ELF is not x86-64")
    ph = _phdrs(r.read(eoff + phoff, phes * phnum), phes, phnum)
    segs = []
    for i, p in enumerate(ph):
        if p[0] not in LOADABLE or not p[5]:
            continue
        hit = _self_entry(ents, i, r.size)
        if hit is None:
            raise Unreadable("SELF has no data entry for loadable segment %d" % i)
        props, off, fsz = hit
        if props & (PROP_ENCRYPTED | PROP_COMPRESSED):
            raise Unreadable("SELF segment %d is still %s: decrypt the dump first" % (i, "encrypted" if props & PROP_ENCRYPTED else "compressed"))
        if fsz < p[5]:
            raise Unreadable("SELF segment %d holds %d of %d bytes" % (i, fsz, p[5]))
        segs.append((i, off, p[5]))
    return (e_type, e_machine, e_entry, ph), segs


def canonical(r):
    """-> (canonical id hex, form) of a reader (FileReader or pkgsource.PkgReader). Raises Unreadable."""
    if r.size < 64:
        raise Unreadable("too small for an executable")
    form = form_of(r.read(0, 4))
    if form is None:
        raise Unreadable("neither a SELF nor an ELF (first bytes %s)" % r.read(0, 4).hex())
    (e_type, e_machine, e_entry, ph), segs = (_segments_self if form == "self" else _segments_elf)(r)
    h = hashlib.sha256()
    h.update(FORMAT.encode() + b"\n")
    h.update(struct.pack("<HHQH", e_type, e_machine, e_entry, len(ph)))
    for p in ph:
        h.update(struct.pack("<IIQQQQQQ", *p))
    for _i, off, n in segs:
        pos = off
        while pos < off + n:
            k = min(CHUNK, off + n - pos)
            h.update(r.read(pos, k))
            pos += k
    return h.hexdigest(), form


def file_sha256(r):
    h = hashlib.sha256()
    pos = 0
    while pos < r.size:
        k = min(CHUNK, r.size - pos)
        h.update(r.read(pos, k)); pos += k
    return h.hexdigest()


def identify(r):
    """-> dict(sha256, canon, form, problem, unwrap_sha256). canon is None (with problem) when the file cannot be named
    canonically; unwrap_sha256 (SELF only) is the whole-file hash of its standard unwrapped ELF (unwrap_sha256())."""
    out = dict(sha256=file_sha256(r), canon=None, form=None, problem=None, unwrap_sha256=None)
    try:
        out["canon"], out["form"] = canonical(r)
    except (Unreadable, struct.error, OverflowError, MemoryError) as e:
        out["problem"] = str(e) or type(e).__name__
    if out["form"] == "self":
        try:
            out["unwrap_sha256"] = unwrap_sha256(r)
        except (Unreadable, struct.error, OverflowError, MemoryError):
            pass
    return out


def unwrap_sha256(r):
    """SHA-256 of the ELF that ps5recomp's own unwrapper (pkg/elfloader ExtractELFFromSELF, cmd/selfunwrap) writes for this
    SELF, computed without writing it. A binary translated from that unwrapped file is then proven against a SELF dump.
    Raises Unreadable when r is no SELF."""
    if r.size < 64 or form_of(r.read(0, 4)) != "self":
        raise Unreadable("not a SELF")
    n = struct.unpack_from("<H", r.read(0x18, 2), 0)[0]
    if n > 4096 or SELF_HDR + n * SELF_ENT > r.size:
        raise Unreadable("SELF entry table")
    ents = [struct.unpack_from("<QQQQ", r.read(SELF_HDR + i * SELF_ENT, SELF_ENT)) for i in range(n)]
    eoff = _elf_offset(r, n)
    ehdr = bytearray(r.read(eoff, 64))
    _t, _m, _e, phoff, phes, phnum = _ehdr(bytes(ehdr))
    pstart, pend = eoff + phoff, eoff + phoff + phnum * phes
    if pend > r.size:
        raise Unreadable("SELF program headers truncated")
    table = r.read(pstart, pend - pstart)
    ph = [(i, struct.unpack_from("<I", table, i * phes)[0], struct.unpack_from("<Q", table, i * phes + 8)[0],
           struct.unpack_from("<Q", table, i * phes + 32)[0]) for i in range(phnum)]
    size = max([pend - eoff] + [o + f for _i, _t2, o, f in ph] + [64])
    if size > 2 * r.size + UNWRAP_SLACK:
        raise Unreadable("SELF program headers name a %d-byte image (the file has %d bytes)" % (size, r.size))
    out = bytearray(size)
    out[0:64] = ehdr
    if phoff + phnum * phes <= size:
        out[phoff:phoff + len(table)] = table
    out[40:48] = bytes(8); out[60:64] = bytes(4)

    def seg(idx, fsz):
        hit = _self_entry(ents, idx, r.size)
        if hit is None:
            return None
        _p, off, efs = hit
        end = min(off + efs, r.size)
        if fsz and end - off > fsz:
            end = off + fsz
        return off, end - off
    covered = []
    for pas in (0, 1):
        for idx, _typ, off, fsz in ph:
            if fsz == 0 or off >= size:
                continue
            k = min(fsz, size - off)
            src = seg(idx, fsz)
            if pas == 0:
                if src is None:
                    continue
                so, sl = src
            else:
                if src is not None or any(off >= a and off + k <= b for a, b in covered):
                    continue
                so = eoff + off
                if not 0 <= so < r.size:
                    continue
                sl = min(k, r.size - so)
            k = min(k, sl)
            out[off:off + k] = r.read(so, k)
            covered.append((off, off + k))
    if not covered:
        raise Unreadable("SELF holds no loadable segment data")
    if out[:4] != ELF_MAGIC:
        raise Unreadable("unwrapped image is not an ELF")
    if struct.unpack_from("<H", out, 18)[0] != EM_X86_64:
        raise Unreadable("unwrapped image is not x86-64")
    return hashlib.sha256(out).hexdigest()


# ------------------------------------------------------------- per-machine cache (content-addressed by the source's stat)
def _cache_path(cache_dir):
    return os.path.join(cache_dir, CACHE_NAME) if cache_dir else None


def _load(cache_dir):
    p = _cache_path(cache_dir)
    try:
        with open(p) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _store(cache_dir, d):
    p = _cache_path(cache_dir)
    if not p:
        return
    try:
        os.makedirs(cache_dir, exist_ok=True)
        tmp = p + ".tmp.%d" % os.getpid()
        with open(tmp, "w") as f:
            json.dump(d, f, indent=0, sort_keys=True)
        os.replace(tmp, p)
    except OSError:
        pass                                               # a cache that cannot be written only costs time


def identify_cached(key, opener, cache_dir=None):
    """identify() of the reader opener() returns, remembered under `key` (a string that changes when the bytes may have:
    path + size + mtime, or package + member + package stat). opener is only called on a miss."""
    d = _load(cache_dir) if cache_dir else {}
    key = FORMAT + "|" + key                                # a new ID format never reuses an old answer
    hit = d.get(key)
    if isinstance(hit, dict) and hit.get("sha256") and "canon" in hit and "unwrap_sha256" in hit:
        return hit
    r = opener()
    try:
        info = identify(r)
    finally:
        r.close()
    if cache_dir:
        d[key] = info
        _store(cache_dir, d)
    return info


def file_key(path):
    st = os.stat(path)
    return "file:%s:%d:%d" % (os.path.abspath(path), st.st_size, st.st_mtime_ns)


def identify_file(path, cache_dir=None):
    return identify_cached(file_key(path), lambda: FileReader(path), cache_dir)


# ------------------------------------------------------------- build rows
def match_rows(rows, sha=None, canon=None):
    """rows: [(version, eboot16, canon16)] -> (version, how) for the first row the whole-file hash or else the canonical ID
    names; (None, None) when neither does. how: 'eboot' | 'canon'."""
    if sha:
        for v, eb, _c in rows:
            if eb and sha.startswith(eb):
                return v, "eboot"
    if canon:
        for v, _eb, c in rows:
            if c and canon.startswith(c):
                return v, "canon"
    return None, None
