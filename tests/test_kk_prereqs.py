#!/usr/bin/env python3
"""kosmickrisp/build-kosmickrisp.sh --check-tools: the host prerequisites of the KosmicKrisp (Mesa) build, including
spirv-llvm-translator (LLVMSPIRVLib, which Mesa's CLC compiler needs; issue #6), and the BUILDING.md brew line naming every
Homebrew package the script asks for. Uses a fake Homebrew prefix and stub tools; nothing is built."""
import os, re, stat, subprocess, sys, tempfile, unittest
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
SCRIPT = os.path.join(ROOT, "kosmickrisp", "build-kosmickrisp.sh")


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


def stub(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


class CheckTools(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.brew = os.path.join(self.d, "brew")
        bindir = os.path.join(self.d, "bin")
        for t in ("git", "meson", "ninja", "python3", "bison"):     # python3 stub: the mako/yaml/packaging import check passes
            stub(os.path.join(bindir, t))
        stub(os.path.join(self.brew, "opt", "llvm", "bin", "llvm-config"))
        self.env = {"PATH": bindir + ":/usr/bin:/bin:/usr/sbin", "HOME": self.d, "NPS5_BREW_PREFIX": self.brew}

    def check(self, **extra):
        return subprocess.run(["bash", SCRIPT, "--check-tools"], capture_output=True, text=True, env=dict(self.env, **extra))

    def pc(self, d):
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "LLVMSPIRVLib.pc"), "w").write("Name: LLVMSPIRVLib\n")

    def test_missing_llvmspirvlib_is_refused_with_the_brew_package_name(self):
        r = self.check()
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("brew install spirv-llvm-translator", r.stderr)

    def test_llvmspirvlib_in_the_brew_prefix_passes(self):
        self.pc(os.path.join(self.brew, "lib", "pkgconfig"))
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("LLVMSPIRVLib", r.stdout)

    def test_llvmspirvlib_on_pkg_config_path_passes(self):
        other = os.path.join(self.d, "elsewhere", "pkgconfig")
        self.pc(other)
        self.assertEqual(self.check(PKG_CONFIG_PATH="/nowhere:" + other).returncode, 0)
        self.assertNotEqual(self.check(PKG_CONFIG_PATH="/nowhere").returncode, 0)

    def test_missing_llvm_config_is_still_refused(self):
        self.pc(os.path.join(self.brew, "lib", "pkgconfig"))
        os.remove(os.path.join(self.brew, "opt", "llvm", "bin", "llvm-config"))
        r = self.check()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("brew install llvm", r.stderr)


class BuildingDoc(unittest.TestCase):
    def test_the_brew_line_names_every_package_the_build_scripts_ask_for(self):
        doc = read("BUILDING.md")
        m = re.search(r"brew install ((?:\\\n|[^\n`])+)", doc)
        self.assertTrue(m)
        listed = set(m.group(1).replace("\\", " ").split())
        self.assertIn("spirv-llvm-translator", listed)
        asked = set()
        for rel in (("kosmickrisp", "build-kosmickrisp.sh"), ("scripts", "build.sh")):
            asked |= set(re.findall(r"brew install ([a-z0-9@+-]+)", read(*rel)))
        self.assertIn("spirv-llvm-translator", asked)
        self.assertEqual(asked - listed, set())


if __name__ == "__main__":
    unittest.main()
