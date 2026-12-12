#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

target=${1:-${LANPULSE_DEPLOY_TARGET:-}}
if [[ -z "$target" || "$target" == -* ]]; then
  echo "Usage: ./deploy.sh user@host (or set LANPULSE_DEPLOY_TARGET)" >&2
  exit 2
fi
app=apps/mihomo-traffic-monitor
python3 -m tools.build_catalog --ensure
./check.sh
stage=$(ssh -o BatchMode=yes "$target" "mkdir -p $app && mktemp -d $app/.release.XXXXXXXX")
trap 'ssh -o BatchMode=yes "$target" "rm -rf -- $stage"' EXIT
files=(
  *.py tests/*.py catalog/*.py catalog/sources.json catalog/devices.sqlite3
  tools/*.py examples/plugins/*.py config.example.toml mihomo-traffic-monitor.service
  LICENSE THIRD_PARTY.md
)
if [[ -f oui.sqlite3 ]]; then
  files+=(oui.sqlite3)
fi
rsync -aR --exclude=__pycache__ -- "${files[@]}" "$target:$stage/"
ssh "$target" "mkdir -p $stage/web/dist"
rsync -a web/dist/ "$target:$stage/web/dist/"
ssh "$target" bash -s -- "$app" "$stage" <<'REMOTE'
set -euo pipefail
app=$1
stage=$2
# Test defaults independently of this host's settings and third-party providers.
(cd "$stage" && LANPULSE_CONFIG=/dev/null python3 -m unittest discover -q)
(cd "$stage" && python3 -c 'import lanpulse_config')
mkdir -p "$app/web/dist/assets"
rsync -a "$stage/web/dist/assets/" "$app/web/dist/assets/"
rsync -a --exclude assets "$stage/web/dist/" "$app/web/dist/"
rsync -a --exclude=__pycache__ --exclude=web --exclude=mihomo-traffic-monitor.service "$stage/" "$app/"
mkdir -p "$HOME/.config/lanpulse" "$HOME/.config/systemd/user"
if [[ ! -e "$HOME/.config/lanpulse/config.toml" ]]; then
  install -m 600 "$stage/config.example.toml" "$HOME/.config/lanpulse/config.toml"
fi
if [[ $(systemctl --user show mihomo-traffic-monitor.service -p LoadState --value) == not-found ]]; then
  install -m 644 "$stage/mihomo-traffic-monitor.service" "$HOME/.config/systemd/user/"
  systemctl --user daemon-reload
  systemctl --user enable mihomo-traffic-monitor.service
fi
health=$(cd "$app" && python3 -c 'from lanpulse_config import config as c; print("http://%s:%d/api/devices" % ("127.0.0.1" if c.listen=="0.0.0.0" else c.listen,c.port))')
systemctl --user restart mihomo-traffic-monitor.service
for _ in {1..20}; do
  if systemctl --user is-active --quiet mihomo-traffic-monitor.service &&
     curl --noproxy '*' -fs --max-time 2 -o /dev/null "$health"; then exit 0; fi
  sleep 1
done
exit 1
REMOTE
