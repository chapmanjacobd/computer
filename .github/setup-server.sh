#!/usr/bin/env bash

set -Eeuox pipefail

kwriteconfig6 --file powermanagementprofilesrc --group AC --group SuspendSession --key suspendType 0 || true

sudo hostnamectl hostname pakon
sudo localectl set-keymap us-colemak_dh

ssh-keygen -t rsa -b 4096 -f .ssh/id_rsa_4096 -q -N '' </dev/zero || true
cat .ssh/id_rsa_4096.pub >> .ssh/authorized_keys
sudo visudo

sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
sudo systemctl set-default multi-user.target
sudo systemctl disable --now systemd-journald-audit.socket
sudo systemctl mask systemd-journald-audit.socket

echo -e '127.0.0.1\t' $(hostnamectl | grep -i "static hostname:" | cut -f2- -d:) | sudo tee -a /etc/hosts

cat /home/xk/.github/etc/nanorc | sudo tee /etc/nanorc

# library cp --dry-run ~/.github/etc/ /etc/
# sudo cp -a ~/.github/etc/. /etc/
# sudo restorecon -R /etc
mkdir -p ~/.ssh/control/
cat ~/.github/etc/ssh/sshd_config.d/10-xk.conf | sudo tee /etc/ssh/sshd_config.d/10-xk.conf
cat ~/.github/etc/ssh/sshd_config.d/10-xk-hostkeys.conf | sudo tee /etc/ssh/sshd_config.d/10-xk-hostkeys.conf
sudo systemctl enable --now sshd
sudo systemctl enable --now fstrim.timer

sudo dnf update -y

sudo dnf install https://download1.rpmfusion.org/free/fedora/rpmfusion-free-release-$(rpm -E %fedora).noarch.rpm
sudo dnf install https://download1.rpmfusion.org/nonfree/fedora/rpmfusion-nonfree-release-$(rpm -E %fedora).noarch.rpm

sudo dnf install --allowerasing ffmpeg python3 python3-pip git android-tools ImageMagick detox dnscrypt-proxy expect fish fzf git-lfs htop inotify-tools jq libpq-devel moreutils ncdu nmon pg_top pspg ripgrep syncthing trash-cli wget dnf-plugins-extras-tracer cpufrequtils postgresql-devel sqlite-devel bash-completion fd-find parallel mkvtoolnix oniguruma-devel libacl-devel libattr-devel libcap-devel btrfsmaintenance dnf-automatic intel-media-driver rpmfusion-free-release-tainted rpmfusion-nonfree-release-tainted freerdp-server kitty-terminfo tmux

curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y

sudo dnf group install -y multimedia --skip-broken --setopt="install_weak_deps=False" --exclude=PackageKit-gstreamer-plugin
sudo dnf group install -y sound-and-video

sudo systemctl start btrfsmaintenance-refresh

echo '
[commands]
apply_updates = yes
' | sudo tee -a /etc/dnf/automatic.conf
sudo systemctl enable --now dnf5-automatic.timer

sudo rm -f /etc/profile.d/which2.sh
sudo loginctl enable-linger xk
sudo chsh -s /bin/fish xk
fish -c 'curl -sL https://git.io/fisher | source && fisher install jorgebucaran/fisher (cat ~/.config/fish/fish_plugins)'

sudo dnf remove -y kcalc PackageKit konversation falkon dragon konversation falkon kget ktorrent konqueror chromium autokey kontact dolphin Kontact dolphin kwrite calligra\* korganizer kmail akregator knode krdc krfb konqueror ktnef kaddressbook konversation kf5-akonadi-server mariadb-common kmail kontact akregator dragon kmag kmines kmousetool korganizer kwrite kaddressbook elisa-player gnome-keyring bolt cockpit-ws localsearch

sudo dnf group install -y c-development

sudo dnf install -y --skip-unavailable --skip-broken $(cat ~/.github/dnf_installed)

wget1 -nv -O- https://download.calibre-ebook.com/linux-installer.sh | sudo sh /dev/stdin

# sudo usermod -aG docker xk
# mkdir -p ~/.docker/cli-plugins/
# curl -SL https://github.com/docker/compose/releases/download/v2.16.0/docker-compose-linux-x86_64 -o ~/.docker/cli-plugins/docker-compose
# chmod +x ~/.docker/cli-plugins/docker-compose

# sudo systemctl enable --now apcupsd

sudo systemctl mask systemd-oomd
sudo systemctl enable --now earlyoom
sudo systemctl disable --now /usr/lib/systemd/system/sysstat-*.timer

fish -c 'etc.apply --reload'

# rm -r ~/.local/share/kactivitymanagerd && touch ~/.local/share/kactivitymanagerd && sudo chmod -x /usr/libexec/kactivitymanagerd  # Plasma 6 does not like this...

for dep in $(cat .github/cargo_installed); do
    cargo install --locked $dep
done

fish -c go.upgrade

for dep in $(cat .github/go_installed); do
    /usr/local/go/bin/go install $dep
done

curl -sSfL https://golangci-lint.run/install.sh | sh -s -- -b $(go env GOPATH)/bin latest

# sudo wget -O /etc/yum.repos.d/xpra.repo https://raw.githubusercontent.com/Xpra-org/xpra/master/packaging/repos/Fedora/xpra.repo
# sudo dnf install -y xpra

# alternatives: https://github.com/wg-easy/wg-easy https://github.com/juanfont/headscale ZeroTier netbird
sudo dnf config-manager addrepo -y --from-repofile=https://pkgs.tailscale.com/stable/fedora/tailscale.repo
sudo dnf install -y tailscale

echo 'unqualified-search-registries = ["docker.io"]' | sudo tee /etc/containers/registries.conf

sudo systemctl enable --now tailscaled
echo remember to disable key expiry
sudo tailscale up
tailscale ip -4
# https://major.io/p/build-tailscale-exit-node-firewalld/

# Tailnet traffic is authenticated; let it reach the host without the
# internet-facing zone's restrictions.
sudo firewall-cmd --permanent --zone=trusted --add-interface=tailscale0

# `public` is a stock, unused zone. The active zones are FedoraWorkstation
# (internet-facing) and the source-based `lan` zone from ~/.github/etc.
sudo firewall-cmd --reload
sudo firewall-cmd --list-all

sudo systemctl disable --now cups
sudo systemctl enable --now qbittorrent-nox@xk.service
sudo systemctl enable --now zram-swappiness.service

sudo sed -i 's/compress=zstd:1/noatime,compress=zstd:2/' /etc/fstab

sudo fwupdmgr refresh --force && \
sudo fwupdmgr get-updates && \
sudo fwupdmgr update
