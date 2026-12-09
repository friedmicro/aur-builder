#!/bin/bash
set -euo pipefail
sed -i 's/^#MAKEFLAGS="-j2"/MAKEFLAGS="-j$(nproc --ignore=2)"/' /etc/makepkg.conf

# Make sure the image we are in has latest packages so we don't hit an error on our first build
pacman -Syu --noconfirm

# Clone repo so that we can modify it rather than depend on the clone operation
AUR_BUILDS_URL="http://git.friedmicro-lab.org/Homelab_Infra_Public/aur-builds"
REPO="/build/aur-builds"
rm -rf "$REPO"
git clone --quiet "$AUR_BUILDS_URL" "$REPO"

# Bump SRCINFO and PKGBUILD commit info for git packages so we don't rebuild them
python3 "./tools/bump.py" --repo "$REPO"

ARGS=(--force-upload --owner Homelab_Infra_Prod --token "$GITEA_TOKEN" --repo "$REPO")

# Optionally build only a subset of packages
if [ -n "${AUR_BUILD_PACKAGES:-}" ]; then
    ARGS+=(--only "$AUR_BUILD_PACKAGES")
fi

ARGS+=(--config "$REPO/config.yaml")

export PYTHONUNBUFFERED=1
sudo -u builduser python3 -m aur_builder "${ARGS[@]}"
