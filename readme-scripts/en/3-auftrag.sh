# In the same terminal as the setup. The commands first create the repo
# being worked on, a throwaway repo with code and tests: `app` holds the
# target branch `main`, the agents work in the worktree `app-work`. Then
# `bd create` stores the run's input: the task with problem, design and
# acceptance criteria.
#
# ```bash
KI_DEV="$PWD"  # ki-dev clone; step 7 takes its files from there
cd "$(mktemp -d "${TMPDIR:-/tmp}/ki-dev.XXXXXX")"
git init -q -b main app && cd app  # throwaway repo
git config user.name app  # identity for this throwaway repo only
git config user.email app@example.invalid
cat >version.py <<'EOF'
def is_newer(a, b):
    return a > b
EOF
cat >tests.py <<'EOF'
from version import is_newer

assert is_newer("2.0.0", "1.9.9")
assert not is_newer("1.10.0", "1.9.0")
EOF
printf '%s\n' .ki-dev/ .beads.gate.lock __pycache__/ \
  >>.git/info/exclude  # profiles, Python cache
git add . && git commit -q -m "is_newer()" &&
mkdir -m 700 .beads &&
{ awk '/^lint:/{p=1;print;next} p&&/^[^[:space:]#]/{p=0} p' \
    "$KI_DEV/.beads/config.yaml" >.beads/config.yaml &&  # local configuration for bd init: field limits only
  test -s .beads/config.yaml ||
  { echo "No lint: block in $KI_DEV/.beads/config.yaml." >&2; false; }; } &&
BEADS_DIR="$PWD/.beads" BEADS_DB= BD_DB= \
  bd init --quiet --prefix app --stealth --non-interactive &&
BEADS_DIR="$PWD/.beads" BEADS_DB= BD_DB= \
  bd config set validation.max-chars error >/dev/null &&  # reject overlong fields
git worktree add -q -b work ../app-work &&  # the agents' worktree
cd ../app-work &&
BEAD="$(BEADS_DIR="$PWD/../app/.beads" BEADS_DB= BD_DB= \
  bd create "is_newer() compares versions as text" \
  --description "is_newer('1.10.0', '1.9.0') returns False" \
  --design "fix version.py" \
  --acceptance "1. is_newer('1.10.0', '1.9.0') is True
2. tests.py stays unchanged
3. [error] not applicable: versions here are always well-formed" \
  --silent)" &&
echo "$BEAD"
# ```
#
# `$BEAD` holds the task ID for step 4.
#
# - **The contradiction:** Criterion 1 asks for the numeric comparison;
#   line 4 of `tests.py` still checks the text
#   comparison, and criterion 2 forbids changing it. Only a human can
#   resolve this contradiction.
# - **Form of the criteria:** They are numbered, and one names the
#   failure case with `[error]` or, as here, why none applies; otherwise
#   the run does not start.
# - **Second task:** In step 7 you create the solvable one.
