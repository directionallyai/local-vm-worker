# Builds the guest root filesystem for the MCP prototype: busybox (every applet), CA certificates and lvx-agent, all
# riscv64 and static, nothing riscv64 executed. Firmware and kernel are reused from the local-vm-worker release.
#
#   docker buildx build -f mcp/Dockerfile --output type=local,dest=mcp/vm mcp
FROM ubuntu:24.04 AS build
RUN set -e; arch=$(dpkg --print-architecture); dpkg --add-architecture riscv64; \
    if [ "$arch" = amd64 ]; then \
      sed -i 's/^Types: deb$/Types: deb\nArchitectures: amd64/' /etc/apt/sources.list.d/ubuntu.sources; \
      printf 'Types: deb\nURIs: http://ports.ubuntu.com/ubuntu-ports/\nSuites: noble noble-updates\nComponents: main universe\nArchitectures: riscv64\nSigned-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n' > /etc/apt/sources.list.d/riscv64.sources; \
    fi; \
    apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
      gcc-riscv64-linux-gnu libc6-dev-riscv64-cross erofs-utils busybox-static >/dev/null
WORKDIR /debs
RUN apt-get download -qq busybox-static:riscv64 ca-certificates >/dev/null && mkdir /root-tree && for d in *.deb; do dpkg-deb -x "$d" /root-tree; done
COPY guest/exec-agent.c /src/exec-agent.c
RUN riscv64-linux-gnu-gcc -static -O2 -Wall -o /lvx-agent /src/exec-agent.c && riscv64-linux-gnu-strip /lvx-agent
COPY guest/init /init
COPY guest/machines /machines
RUN set -e; cd /root-tree; \
    for d in bin sbin lib; do if [ -d $d ] && [ ! -L $d ]; then mkdir -p usr/$d && cp -a $d/. usr/$d/ && rm -rf $d; fi; [ -e $d ] || ln -s usr/$d $d; done; \
    mkdir -p proc sys dev run tmp root home var work etc/ssl/certs usr/sbin usr/bin; \
    for a in $(busybox --list); do [ -e usr/bin/$a ] || [ -e usr/sbin/$a ] || ln -s busybox usr/bin/$a; done; \
    : > etc/resolv.conf; echo lvx > etc/hostname; \
    printf 'root:x:0:0:root:/root:/bin/sh\nnobody:x:65534:65534:nobody:/nonexistent:/bin/false\n' > etc/passwd; \
    printf 'root:x:0:\nnogroup:x:65534:\n' > etc/group; \
    cat usr/share/ca-certificates/mozilla/*.crt > etc/ssl/certs/ca-certificates.crt; ln -s certs/ca-certificates.crt etc/ssl/cert.pem; \
    rm -rf usr/share/doc usr/share/man; \
    install -m 0755 /lvx-agent usr/sbin/lvx-agent; install -m 0755 /init usr/sbin/lvx-init; install -m 0755 /machines usr/bin/machines; \
    mkfs.erofs -U 00000000-0000-0000-0000-000000000000 --all-root /rootfs.erofs /root-tree >/dev/null

FROM scratch
COPY --from=build /rootfs.erofs /rootfs.erofs
