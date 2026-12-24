"""Offline checks for the optional local speech recognizer installer."""
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "orca_ade"
INSTALLER = APP / "scripts" / "install-speech.sh"


class SpeechInstaller(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.speech = self.root / "speech"
        self.modules = self.speech / "node_modules"
        self.home = self.root / "home"
        self.home.mkdir()
        self.args = self.home / "npm-args"
        self.env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin", "LANG": "C.UTF-8"}
        self.executable("npm", r"""
[[ "$NPM_CONFIG_USERCONFIG" == /dev/null && "$NPM_CONFIG_REGISTRY" == https://registry.npmjs.org/ ]]
[[ "$NPM_CONFIG_FUND" == false && "$NPM_CONFIG_AUDIT" == false ]]
[[ ! -e node_modules && ! -e .npmrc && ! -e package-lock.json ]]
printf '%s\n' "$@" > "$HOME/npm-args"
for spec in "$@"; do
  case "$spec" in
    @koromix/*) binding=${spec%@*}; arch=${binding##*-} ;;
    @transcribe-cpp/*) platform=${spec%@*} ;;
    transcribe-cpp@*|koffi@*) ;;
    *) continue ;;
  esac
  mkdir -p "node_modules/${spec%@*}"
  printf '{"version":"%s"}\n' "${spec##*@}" > "node_modules/${spec%@*}/package.json"
done
cd node_modules
cp "$platform/package.json" "$platform/contract.json"
mkdir -p transcribe-cpp/dist "$binding/linux_$arch"
for file in transcribe-cpp/dist/index.js "$platform"/{libtranscribe,libggml,libggml-base}.so \
            koffi/index.js "$binding/index.js" "$binding/linux_$arch/koffi.node"; do
  echo fixture > "$file"
done
if [[ -n "${PARTIAL:-}" ]]; then rm "$platform/libtranscribe.so"; fi
""")

    def executable(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/bash\nset -eu\n" + body)
        path.chmod(0o755)

    def install(self, arch="x86_64", success=True):
        self.executable("uname", f"echo {arch}")
        result = subprocess.run(["bash", INSTALLER, self.speech], cwd=self.root, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, timeout=15)
        self.assertEqual(result.returncode == 0, success, result.stdout)

    def test_pins_policy_and_cache_on_both_architectures(self):
        versions = (ROOT / "VERSIONS.md").read_text()
        notices = (APP / "licenses/README.md").read_text()
        for host, arch in (("x86_64", "x64"), ("aarch64", "arm64")):
            with self.subTest(host=host):
                self.install(host)
                args = self.args.read_text().splitlines()
                self.assertIn("--ignore-scripts", args)
                for package, version in (
                    ("transcribe-cpp", "0.6.0"),
                    (f"@transcribe-cpp/linux-{arch}-cpu-vulkan", "0.6.0"),
                    ("koffi", "3.5.1"),
                    (f"@koromix/koffi-linux-{arch}", "3.5.1"),
                ):
                    self.assertIn(f"{package}@{version}", args)
                    self.assertIn(f"`{package}` | `{version}`", versions)
                    self.assertIn(f"`{package}` {version}", notices)
                self.assertEqual(self.speech.stat().st_mode & 0o777, 0o700)
                self.args.unlink()
                self.install(host)
                self.assertFalse(self.args.exists())

    def test_partial_tree_is_rebuilt_even_with_a_stamp(self):
        self.install()
        for path in ("transcribe-cpp/package.json", "transcribe-cpp/dist/index.js",
                     "@transcribe-cpp/linux-x64-cpu-vulkan/contract.json",
                     "@transcribe-cpp/linux-x64-cpu-vulkan/libtranscribe.so",
                     "koffi/index.js", "@koromix/koffi-linux-x64/linux_x64/koffi.node"):
            with self.subTest(path=path):
                file = self.modules / path
                original = file.read_bytes()
                file.write_bytes(original[:1])
                self.install()
                self.assertEqual(file.read_bytes(), original)

    def test_incomplete_install_is_rejected_then_retried(self):
        self.env["PARTIAL"] = "yes"
        self.install(success=False)
        self.assertFalse(self.modules.exists())
        del self.env["PARTIAL"]
        self.install()
        self.assertTrue(self.modules.is_dir())

    def test_unsupported_arch_and_symlink_are_rejected_before_npm(self):
        self.install("unknown", success=False)
        self.speech.rmdir()
        self.speech.symlink_to(self.home)
        self.install(success=False)
        self.assertFalse(self.args.exists())


if __name__ == "__main__":
    unittest.main()
