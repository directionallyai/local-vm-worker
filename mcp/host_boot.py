#!/usr/bin/env python3
"""Does the released image boot on THIS host, with this host's emulator? (the gate for `tested` in the manifest)

    python3 -I host_boot.py <carrier dir> [--host linux-arm64]    # carrier dir: the build's `local-vm-carrier` artifact

Takes the carrier files (manifest.json, rvvm-<host>[.exe], fw_jump.bin, Image, rootfs-std.erofs.xz), checks every file
against manifest.json, unpacks the root filesystem, boots the guest with the host's own emulator and talks to the
guest agent (LVX1, port 7000) over the emulator's -netmux pipe, the way the bridge does. Exit status 1 on any failure.
It proves the emulator, kernel and userland boot and answer here; it says nothing about isolation or speed.
Uses the vendored netmux.py next to it, not the backend's local_vm.py (keep the two in step by hand).
"""
import argparse
import hashlib
import json
import lzma
import os
import platform
import shutil
import struct
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import netmux  # noqa: E402

READY = b"lvx-agent ready"
AGENT_PORT = 7000


def host_name():
    system = {"linux": "linux", "darwin": "macos", "windows": "windows"}[platform.system().lower()]
    machine = platform.machine().lower()
    arch = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}[machine]
    return f"{system}-{arch}"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def run(mux, argv, stdin=b"", timeout=60):
    def field(b):
        return struct.pack(">I", len(b)) + b
    request = b"LVX1" + struct.pack(">II", timeout * 1000, len(argv)) + b"".join(field(a.encode()) for a in argv)
    request += field(b"/") + field(stdin)
    out, err, code, buf = bytearray(), bytearray(), None, bytearray()
    with mux.open(AGENT_PORT) as sock:
        sock.settimeout(timeout + 30)
        sock.sendall(request)

        def need(n):
            while len(buf) < n:
                chunk = sock.recv(65536)
                if not chunk:
                    raise netmux.VMError("the guest closed the connection mid-reply")
                buf.extend(chunk)
        while True:
            need(5)
            kind, length = buf[0], struct.unpack(">I", buf[1:5])[0]
            need(5 + length)
            payload = bytes(buf[5:5 + length])
            del buf[:5 + length]
            if kind == 1:
                out.extend(payload)
            elif kind == 2:
                err.extend(payload)
            elif kind == 3:
                code = struct.unpack(">i", payload[:4])[0]
                break
            elif kind == 4:
                raise netmux.VMError("agent error: " + payload.decode(errors="replace"))
    return code, out.decode(errors="replace"), err.decode(errors="replace")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("carrier")
    parser.add_argument("--host", default=None, help="manifest host key (default: detected)")
    parser.add_argument("--boot-timeout", type=int, default=240)
    options = parser.parse_args()
    host = options.host or host_name()
    carrier = os.path.abspath(options.carrier)
    manifest = json.load(open(os.path.join(carrier, "manifest.json")))
    failures = []

    def check(label, ok, seen=""):
        print(f"{'PASS' if ok else 'FAIL'}  {label}" + ("" if ok else f"\n      -> {str(seen)[:4000]}"), flush=True)
        if not ok:
            failures.append(label)
        return ok

    print(f"host {host} ({platform.platform()}, python {platform.python_version()})", flush=True)
    entry = manifest["rvvm"].get(host)
    if not check(f"manifest has an emulator for {host}", entry is not None, sorted(manifest["rvvm"])):
        sys.exit(1)
    work = tempfile.mkdtemp(prefix="lvx-host-boot-")
    try:
        sources = {name: os.path.join(carrier, spec.get("file", name)) for name, spec in manifest["files"].items()
                   if name in ("fw_jump.bin", "Image", "rootfs-std.erofs")}
        sources["rvvm"] = os.path.join(carrier, entry["file"])
        wanted = dict(manifest["files"], rvvm=entry)
        for name, path in sources.items():
            check(f"{os.path.basename(path)} matches the manifest", sha256(path) == wanted[name]["sha256"])
        if failures:
            sys.exit(1)
        rvvm = os.path.join(work, "rvvm.exe" if os.name == "nt" else "rvvm")
        shutil.copyfile(sources["rvvm"], rvvm)
        os.chmod(rvvm, 0o755)
        rootfs = os.path.join(work, "rootfs-std.erofs")
        with lzma.open(sources["rootfs-std.erofs"]) as src, open(rootfs, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 20)
        spec = manifest["files"]["rootfs-std.erofs"]
        check("unpacked root filesystem matches the manifest", sha256(rootfs) == spec["sha256_out"])
        cmdline = (f"console=ttyS0 earlycon=sbi root=/dev/nvme0n1 rootfstype=erofs rootwait ro init=/usr/sbin/rvvm-init "
                   f"now={int(time.time())} loglevel=4")
        argv = [rvvm, sources["fw_jump.bin"], "-k", sources["Image"], "-i", rootfs, "-m", "512M", "-ro", "-s", "2",
                "-nogui", "-netmux", "-cmdline", cmdline]
        started = time.monotonic()
        mux = netmux.Mux(argv, netmux.EgressPolicy())
        try:
            hello = mux.hello.wait(30) and not mux.dead
            check("the emulator starts and speaks -netmux", hello,
                  f"{mux.exit_reason}; stderr: {bytes(mux.stderr[-300:]).decode(errors='replace')}")
            booted = hello and mux.wait_console(READY, options.boot_timeout)
            console = bytes(mux.console).decode(errors="replace")
            key = [l for l in console.splitlines() if any(w in l.lower() for w in ("command line", "nvme", "cmdline", "root", "blk", "virtio", "dts", "fdt"))]
            check("the guest boots to the agent", booted, "(console lines mentioning cmdline/nvme/root)\n" + "\n".join(key[:40]) + "\n... (last 600)\n" + console[-600:])
            if booted:
                print(f"      boot {time.monotonic() - started:.1f}s", flush=True)
                code, out, err = run(mux, ["uname", "-m"])
                check("uname -m is riscv64", code == 0 and out.strip() == "riscv64", (code, out, err))
                code, out, err = run(mux, ["sh", "-c", ". /etc/os-release && echo $VERSION_ID"])
                check("userland is Alpine 3.22", code == 0 and out.startswith("3.22"), (code, out, err))
                code, out, err = run(mux, ["sh", "-c", "cat > /work/f && wc -c < /work/f"], b"x" * 100000)
                check("stdin reaches the guest and /work is writable", code == 0 and out.strip() == "100000", (code, out, err))
                code, out, err = run(mux, ["sh", "-c", "head -c 3000000 /dev/zero | tr '\\0' y | wc -c"])
                check("3 MB of guest output returns intact", code == 0 and out.strip() == "3000000", (code, out[:80], err))
                code, out, err = run(mux, ["python3", "-c", "import json,sqlite3;print(json.dumps(1))"])
                check("python3 and sqlite3 run", code == 0 and out.strip() == "1", (code, out, err))
                code, out, err = run(mux, ["sh", "-c", "exit 7"])
                check("exit status is passed through", code == 7, (code, out, err))
        finally:
            mux.close(1)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"\n{host}: {'FAILED: ' + ', '.join(failures) if failures else 'all checks passed'}", flush=True)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
