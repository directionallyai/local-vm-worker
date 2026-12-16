# lvx: MCP server for local RVVM machines (prototype, DEV, UNATTESTED)

A stdio MCP server (Python, stdlib only) that boots riscv64 guests under RVVM and runs commands in them.
None of the worker / Python runtime is involved: the guest is busybox plus `lvx-agent` (static C, `guest/exec-agent.c`).

```
./fetch-vm.sh            # rvvm + fw_jump.bin + Image from the vm-1ec4b2b2bbe7 release, rootfs.erofs built with Docker
python3 -I smoke.py      # end-to-end check
claude mcp add lvx -- python3 -I "$PWD/server.py"
```

## Tools

| Tool | |
|---|---|
| `login()` | Lists the machines and instructions for each; starts booting them. |
| `exec(machine, argv, stdin?, cwd?, timeout_seconds?)` | Runs `argv` directly (no shell unless asked: `["sh","-c",…]`). Returns `exit_code`, `stdout`, `stderr`, `timed_out`, `error`, `instance_id`. |

## Machines

- **session**: one guest for the life of the MCP session; `/work` (default cwd), `/root`, `/tmp`, `/var` are tmpfs and persist between calls.
- **ephemeral**: a fresh guest per call, destroyed when the call completes. A spare is pre-booted, so calls don't wait for a boot.
  It is a fresh boot, not a fork of a running VM (RVVM has no snapshot/fork yet); boot is ~0.3 s on an M-series Mac.

## Instance metadata (IMDS-style)

Each guest sees a metadata service at `http://169.254.169.254/` (the usual IMDS/MMDS address; also the names `metadata`, `metadata.lvx`).
It is answered inside the server's netmux egress path, so it never touches the host network.

- `GET /latest/meta-data/` → keys: `instance-id`, `instance-type`, `machine`, `hostname`, `local-ipv4`, `launch-time`, `mcp-session-id`, `egress`, `lifecycle`
- `GET /latest/dynamic/instance-identity/document` → all of it as JSON
- `PUT /latest/api/token` (`X-aws-ec2-metadata-token-ttl-seconds`) → token for `X-aws-ec2-metadata-token`; tokenless GETs are allowed for now

## Wire

Host ↔ RVVM: the `-netmux` pipe (`netmux.py`, vendored from backend `local_vm.py` @ 0866d87). Host → guest port 7000: one
command per stream, framing documented at the top of `guest/exec-agent.c`.

## Environment

`LVX_VM_DIR`, `LVX_MEMORY_MIB` (512), `LVX_HARTS` (2), `LVX_EGRESS` (`open` default | `none`: metadata only),
`LVX_CONSOLE` (file for guest consoles), `LVX_BOOT_TIMEOUT` (180).

## Known gaps

- No auth on the agent port (only the host's mux can open it); runs as root in the guest.
- busybox `wget` does not validate TLS certificates.
- Output capped at 1 MiB per stream per call; stdin/argv fields up to 16 MiB.
- Netmux code is a copy; should become a shared module if this sticks.
