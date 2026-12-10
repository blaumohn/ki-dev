package_dir="$PWD/workflows/kurz"
run_dir="$(mktemp -d)"
git init -q -b main "$run_dir/work"
cd "$run_dir/work"
git config user.name Kurz
git config user.email kurz@example.invalid
printf '%s\n' eins zwei drei > notiz.txt
git add notiz.txt
git commit -qm 'Ausgangsstand'
bd init --quiet --prefix kurz --stealth --non-interactive
for feld in description design acceptance_criteria notes; do
  bd config set "lint.max-chars.$feld" 4000 >/dev/null
done
bd config set validation.max-chars error >/dev/null
bead="$(bd create 'Zeilen zählen' \
  --description 'Zähle die Zeilen in notiz.txt.' \
  --design 'Lies die Datei im Arbeitsordner.' \
  --acceptance '1. Die Datei hat drei Zeilen.' --silent)"

cat > ../mock.toml <<'EOF'
workdir = "."
access_profile = "read"

[reader]
executor = "mock"
answers = ['{"event":"done"}']

[finalization]
target_workdir = "."
target_ref = "refs/heads/main"
commit_message = "Ergebnis"
EOF

if [ "${1:-}" = "--missing-note" ]; then
    rm notiz.txt
fi

KI_DEV_FLOW_PATH="$package_dir" ki-dev -f kurz start "$bead" \
  --profile ../mock.toml --runs-dir ../runs --run-id kurz
