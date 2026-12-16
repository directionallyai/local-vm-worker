#!/bin/sh
# Puts the emulator, firmware and kernel from a local-vm-worker release into mcp/vm/ (checked against its SHA256SUMS),
# then builds mcp/vm/rootfs.erofs (busybox) and mcp/vm/rootfs-std.erofs (Alpine, the default) with Docker. Needs gh (signed in) and docker.
set -eu
RELEASE=${RELEASE:-vm-1ec4b2b2bbe7}
REPO=directionallyai/local-vm-worker
here=$(cd "$(dirname "$0")" && pwd); vm=$here/vm; mkdir -p "$vm"
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) host=macos-arm64 ;; Darwin-x86_64) host=macos-x86_64 ;;
  Linux-x86_64) host=linux-x86_64 ;; Linux-aarch64|Linux-arm64) host=linux-arm64 ;;
  *) echo "no rvvm build for $(uname -sm)" >&2; exit 1 ;;
esac
gh release download "$RELEASE" -R "$REPO" -D "$vm" --clobber -p SHA256SUMS -p fw_jump.bin -p Image -p "rvvm-$host"
(cd "$vm" && grep -E " (fw_jump.bin|Image|rvvm-$host)\$" SHA256SUMS | shasum -a 256 -c -)
mv "$vm/rvvm-$host" "$vm/rvvm" && chmod 0755 "$vm/rvvm"
docker buildx build -q -f "$here/Dockerfile" --output "type=local,dest=$vm" "$here"
docker buildx build -q -f "$here/Dockerfile.std" --output "type=local,dest=$vm" "$here"
ls -l "$vm"
