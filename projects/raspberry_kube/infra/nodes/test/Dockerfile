# Stands in for a machine with a fresh Debian
FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates cron curl kmod openssh-server python3 sudo systemd systemd-sysv \
  && rm -rf /var/lib/apt/lists/* \
  && useradd -m -s /bin/bash pi && echo 'pi ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/pi \
  && mkdir -p /boot/firmware && echo 'console=tty1 rootwait quiet' > /boot/firmware/cmdline.txt
VOLUME /var/lib/rancher /var/lib/kubelet
CMD ["/sbin/init"]
