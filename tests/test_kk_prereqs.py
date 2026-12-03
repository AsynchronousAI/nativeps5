#!/usr/bin/env python3
"""kosmickrisp/build-kosmickrisp.sh --check-tools: the host prerequisites of the KosmicKrisp (Mesa) build, including
spirv-llvm-translator (LLVMSPIRVLib, which Mesa's CLC compiler needs; issue #6), and the BUILDING.md brew line naming every
Homebrew package the script asks for. Uses a fake Homebrew prefix and stub tools; nothing is built."""
import os, re, shutil, stat, subprocess, sys, tempfile, unittest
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
        self.addCleanup(shutil.rmtree, self.d, True)
        self.brew = os.path.join(self.d, "brew")
        bindir = os.path.join(self.d, "bin")
        for t in ("git", "meson", "ninja", "python3", "bison"):     # python3 stub: the mako/yaml/packaging import check passes
            stub(os.path.join(bindir, t))
        stub(os.path.join(self.brew, "opt", "llvm", "bin", "llvm-config"))
        # a host pkg-config (e.g. /usr/bin on Linux) must not decide these tests: by default it knows nothing
        with open(os.path.join(bindir, "pkg-config"), "w") as fh:
            fh.write("#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(bindir, "pkg-config"), 0o755)
        self.env = {"PATH": bindir + ":/usr/bin:/bin:/usr/sbin", "HOME": self.d, "NPS5_BREW_PREFIX": self.brew}

    def check(self, **extra):
        return subprocess.run(["bash", SCRIPT, "--check-tools"], capture_output=True, text=True, env=dict(self.env, **extra))

    def pc(self, d):
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "LLVMSPIRVLib.pc"), "w") as fh:
            fh.write("Name: LLVMSPIRVLib\n")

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

    def test_pkg_config_own_search_path_counts_first(self):
        # a non-brew setup: pkg-config resolves LLVMSPIRVLib through its built-in pc_path, no .pc in the brew dirs
        with open(os.path.join(self.d, "bin", "pkg-config"), "w") as fh:
            fh.write('#!/bin/sh\ncase "$1" in --exists) exit 0;; --modversion) echo 21.1.0; exit 0;; esac\nexit 1\n')
        os.chmod(os.path.join(self.d, "bin", "pkg-config"), 0o755)
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("pkg-config: LLVMSPIRVLib 21.1.0", r.stdout)

    def test_unlinked_formula_in_opt_passes_and_is_reported(self):
        d = os.path.join(self.brew, "opt", "spirv-llvm-translator", "lib", "pkgconfig")
        self.pc(d)
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("LLVMSPIRVLib: " + os.path.join(d, "LLVMSPIRVLib.pc"), r.stdout)
        # exported for meson's pkg-config, once
        m = re.search(r"PKG_CONFIG_PATH: ([^)]*)\)", r.stdout)
        self.assertTrue(m, r.stdout)
        self.assertEqual(m.group(1).split(":")[0], d)
        r2 = self.check(PKG_CONFIG_PATH=d)
        self.assertEqual(re.search(r"PKG_CONFIG_PATH: ([^)]*)\)", r2.stdout).group(1), d)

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
