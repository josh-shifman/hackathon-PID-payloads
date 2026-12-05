"""Rebuild pinned PICSimLab sensor with Python and ziglang==0.14.1."""
import subprocess
import shutil
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parent
source = (root / "input_hcsr04.cc").read_text("utf-8")
start = source.index("void cpart_hcsr04::Process(void)")
end = source.index("\n}", start) + 2
adapter = (root / "adapter.cpp").read_text("utf-8")
with tempfile.TemporaryDirectory() as temp:
    unit = Path(temp) / "sensor.cpp"
    unit.write_text(adapter.replace("// UPSTREAM_PROCESS", source[start:end]), encoding="utf-8")
    compiler = shutil.which("zig") or "zig"
    obj = str(Path(temp) / "sensor.o")
    subprocess.run([compiler, "clang", "-cc1", "-triple", "wasm32-unknown-unknown", "-emit-obj",
                    "-Oz", "-x", "c++", str(unit), "-o", obj], check=True)
    subprocess.run([compiler, "wasm-ld", "--no-entry", "--export=trigger", "--export=transition",
                    "--export=echo", obj, "-o", str(root / "sensor.wasm")], check=True)
