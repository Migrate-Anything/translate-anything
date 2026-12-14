# The runner's bash, sourced by translate.sh: one headless /translate driver run, watched; or, on the process route, tak's
# own loop with no driver (run_loop). Needs $TAK. Sourcing it changes nothing in the shell but its names: the runner
# calls runner_init for the rest. A script may source it only for its log lines (log, die).

# The tools a headless driver may not use (run_driver says why).
NO_WAKEUP="ScheduleWakeup,CronCreate"

# A line of the runner's log (tak/core/proc.py STAMP reads its time; `tak run` writes its own lines the same way).
log() { echo "[$(date '+%m-%d %H:%M:%S')] $*"; }
die() { log "FAILED: $*"; exit 1; }

# detach <log> <command...>: the command in the background, its output added to <log>, in a session of its own with
# nothing to read. A session of its own: an agent program that started the script from its shell stops what its
# command left when the command or the program ends (Codex 0.170.0 does), and the run must outlive both; `nohup`
# alone leaves it in the caller's session. `$!` is the command's pid; variables set on the `detach` line reach it,
# and so does an open lock (translate.sh's fd 9).
detach() {
  local log="$1"; shift
  setsid nohup "$@" >> "$log" 2>&1 < /dev/null &
}

# field <expr>: one value of the JSON on stdin (`d`), printed. fields NAME=<expr> ...: several values of one JSON read
# at once, each set as the shell variable NAME (the caller's local, when it has one), as `NAME="$(field <expr>)"`
# would. One that cannot be read sets none of them, and the exit is 1. Not in a pipe: its variables would be lost.
field() { python3 -c 'import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1], {}, {"d": d}))' "$1"; }
fields() {
  local __fields_out
  __fields_out="$(python3 -c '
import json, shlex, sys
d = json.load(sys.stdin)
for a in sys.argv[1:]:
    name, _, expr = a.partition("=")
    print(name + "=" + shlex.quote(str(eval(expr, {}, {"d": d})).rstrip("\n")))' "$@")" || return 1
  eval "$__fields_out"
}

# read_flags <flag>...: translate.sh's flags (its usage, at its top) into PAIR YOLO FG AUTO CHEAP SETS LANGS MODEL
# (empty without --model or --cheap) DOCS_MODEL STOP_AFTER; an unknown flag stops the script. A script that passes flags on
# to translate.sh reads them with it too, so a wrong one stops before any work.
# CHEAP_DOCS_MODEL: CodeWiki's model with --cheap (a full ID: CodeWiki calls the API with it).
CHEAP_DOCS_MODEL=claude-haiku-5-5
read_flags() {
  PAIR="" YOLO=0 FG=0 AUTO=0 CHEAP=0 SETS=() LANGS=() MODEL="" DOCS_MODEL="" STOP_AFTER="-"
  local kv kept i
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --pair) PAIR="$2"; shift ;; --yolo) YOLO=1 ;; --fg) FG=1 ;; --auto-approve) AUTO=1 ;;
      --model) MODEL="$2"; shift ;;
      --docs-model) DOCS_MODEL="$2"; shift ;;
      --stop-after) STOP_AFTER="$2"; shift ;;
      --harness) SETS+=("--set" "harness=$2"); shift ;;
      --spec) LANGS+=("--spec" "$(realpath "$2")"); shift ;;
      --deliver) LANGS+=("--deliver" "$(realpath "$2")"); shift ;;
      --set) SETS+=("--set" "$2"); shift ;;
      --cheap)
        # The agents: the tier `cheap`, which the agent program's card names (Haiku on Claude Code). The driver (the
        # Workflow route only, always Claude Code): the tier alias, for gateway model routing. CodeWiki has a provider
        # of its own and calls the API with a full model ID.
        CHEAP=1 MODEL=haiku
        for kv in models.default.model=cheap models.default.effort=medium models.escalate.model=cheap \
                  models.small_leaf=null models.external.codewiki.main_model=$CHEAP_DOCS_MODEL \
                  models.external.codewiki.cluster_model=$CHEAP_DOCS_MODEL \
                  acceptance.max_repos=4; do SETS+=("--set" "$kv"); done ;;   # mining: one agent per repo
      *) echo "unknown flag: $1" >&2; exit 2 ;;
    esac
    shift
  done
  # after the loop, so they win over --cheap whatever the order of the flags (and replace its CodeWiki lines)
  if [[ -n $DOCS_MODEL ]]; then
    kept=()
    for ((i = 0; i < ${#SETS[@]}; i++)); do
      if [[ ${SETS[i]} == --set && ${SETS[i+1]:-} == models.external.codewiki.* ]]; then i=$((i + 1)); continue; fi
      kept+=("${SETS[i]}")
    done
    SETS=("${kept[@]}" "--set" "models.external.codewiki.main_model=$DOCS_MODEL"
          "--set" "models.external.codewiki.cluster_model=$DOCS_MODEL")
  fi
  [[ $STOP_AFTER == "-" ]] || SETS+=("--set" "stop_after=$STOP_AFTER")
}

# progress <ws>: the workspace's progress as one line (`tak status` without cost, run counts and interruptions,
# which change on every driver run even when nothing moved). Its `receipts` (ok and failed units per phase, every
# phase) move whenever a unit settles, so a long tests phase is not taken for a stop; its `job` (number and status of
# the last job) moves when a job is offered or run, so driver runs that only hand over jobs (link-surface, layouts,
# baseline, one after the other) are not either. A job offered again and again stops in `tak next` (tak/driver/job.py).
# progress <ws> [status]: the status JSON just read, when the caller has it (one `tak status` fewer).
progress() { { if [[ -n ${2:-} ]]; then printf '%s' "$2"; else "$TAK" status --ws "$1"; fi; } | python3 -c '
import json, sys
d = json.load(sys.stdin)
for k in ("cost_usd", "cost_unpriced", "driver_runs", "process_agents", "interruptions", "models"):
    d.pop(k, None)
print(json.dumps(d, sort_keys=True))'; }

# outside_wait <ws> [model]: after a driver run, what its end says (DRIVER_END, `tak driver ended`): the API refuses
# the key or the model (`stop`): the run stops here; a usage limit or the API down (`wait`): wait with `tak wait`
# (tak/driver/programs/ends.py wait_out: until a known reset time, else asking the model again with longer and longer sleeps,
# up to GATEWAY_WAIT_MAX, default 6 h), then true; false when there is nothing to wait for. A reset past the limit
# (a weekly quota) stops at once and says when. At most MAX_WAITS usage limits in one runner. `tak wait` runs in the
# background and the runner `wait`s on it, so stopping the runner stops the wait at once (the trap below).
WAITS=0
outside_wait() {
  local ws="$1" model="${2:-}" what="" stop="" reset=0 detail="" out rc=0
  [[ -n ${DRIVER_END:-} ]] || return 1
  fields stop='d.get("stop") or ""' what='d.get("wait") or ""' reset='d.get("reset_at") or 0' \
      detail='(d.get("detail") or "")[:300]' <<< "$DRIVER_END"
  [[ -z $stop ]] || die "$stop"
  [[ -n $what ]] || return 1
  if [[ $what == session_limit ]]; then
    (( ++WAITS <= ${MAX_WAITS:-10} )) || die "hit the usage limit ${MAX_WAITS:-10} times; giving up"
  fi
  WAIT_OUT="$ws.wait.json"
  hold_stop
  "$TAK" wait --ws "$ws" --why "$what" --reset-at "$reset" --detail "$detail" ${model:+--model "$model"} > "$WAIT_OUT" &
  WAIT_PID=$!
  release_stop
  wait "$WAIT_PID" || rc=$?
  WAIT_PID=""
  out="$(cat "$WAIT_OUT" 2>/dev/null)" || out=""
  rm -f "$WAIT_OUT"
  WAIT_OUT=""
  [[ $rc == 0 && -n $out ]] || die "could not wait for the model's API (tak wait, exit $rc)"
  [[ "$(field 'd["ok"]' <<< "$out")" == True ]] || die "$(field 'd["stop"]' <<< "$out"); run this again then"
  log "the model's API answers again; resuming"
}

# api_note: for a stop with no progress, what the last driver run's end says about the model's API (empty when it
# ended on none: the `note` of `tak driver ended`). A 400 does not pass with time: the runner just starts a new driver
# run (a new session), so two in a row with no progress stop the run, and the message must say it was the API.
api_note() { [[ -z ${DRIVER_END:-} ]] || field '("; " + d["note"]) if d.get("note") else ""' <<< "$DRIVER_END"; }

# say_models <ws>: after `eval "$(tak models env ...)"` (the lines of the run's agent program, by the variables its
# card names: tak/driver/programs/harness.py models_env), the model the driver's tier runs on, and a warning when the
# environment points Claude Code's tiers at other models (ANTHROPIC_DEFAULT_<TIER>_MODEL, e.g. a sandbox env file)
# that config `models.map` does not name: tak would then record the tier alone (REPORT.md's Models table, the
# dispatch records) while the run log's cost, tokens and answering models name the real one.
# Also the driver's effort ($EFFORT, config models.driver.effort). CLAUDE_CODE_EFFORT_LEVEL wins over `claude -p
# --effort` (measured: --effort max with the variable at low ran at low), so the config would not hold: unset, said.
# And the window Claude Code compacts at (CLAUDE_CODE_AUTO_COMPACT_WINDOW, config models.compact_window), when set.
say_models() {
  local ws="$1" t v mapped
  if [[ -n ${EFFORT:-} ]]; then
    log "driver: effort $EFFORT (config models.driver.effort, else models.default.effort)"
    if [[ -n ${CLAUDE_CODE_EFFORT_LEVEL:-} ]]; then
      log "warning: CLAUDE_CODE_EFFORT_LEVEL=$CLAUDE_CODE_EFFORT_LEVEL is set and would win over the driver's effort; unset for this run (set --set models.driver.effort=... instead)"
      unset CLAUDE_CODE_EFFORT_LEVEL
    fi
  fi
  [[ -z ${CLAUDE_CODE_AUTO_COMPACT_WINDOW:-} ]] || log "Claude Code compacts a conversation at $CLAUDE_CODE_AUTO_COMPACT_WINDOW tokens (config models.compact_window, else the environment)"
  mapped="$("$TAK" models env --ws "$ws" | grep -c '^export ANTHROPIC_DEFAULT_' || true)"
  for t in OPUS SONNET HAIKU; do
    v="ANTHROPIC_DEFAULT_${t}_MODEL"
    [[ -n ${!v:-} && ${!v} != claude-* ]] || continue
    [[ ${MODEL,,} == "${t,,}" ]] && log "driver: tier $MODEL runs on ${!v}"
    (( mapped > 0 )) || log "warning: the environment runs tier ${t,,} on ${!v}, but config models.map does not say so; the records will name the tier: add --set 'models.map={\"${t,,}\":\"${!v}\",...}'"
  done
}

# Stop processes left by a driver or job: its whole session and, on Linux, processes carrying its run marker.
# Log the cleanup; agent commands can have separate process groups within the same session. (After a job, `tak run
# job` sweeps what the job left itself: tak/cli/runloop.py run_job.)
sweep_left() {
  local out n=0 cmds="" marks="" args=()
  [[ -n ${1:-} ]] && args+=(--sid "$1")
  [[ -n ${2:-} ]] && args+=(--marker "$2")
  (( ${#args[@]} )) || return 0
  # its stdout only: tak answers there (an error too), and a line on stderr beside the answer is no JSON
  out="$("$TAK" procs sweep "${args[@]}")" || { log "could not look for processes left by ${3:-the run}: ${out:0:300}"; return 0; }
  fields n='len(d["killed"])' cmds='"; ".join(x["cmd"][:100] for x in d["killed"][:5])' marks='d["marks_read"]' \
      <<< "$out" || true
  (( n == 0 )) || log "stopped $n processes left by ${3:-the run}: $cmds"
  [[ -z ${2:-} || $marks == True ]] \
    || log "no /proc on this machine: processes that left the session of ${3:-the run} are not looked for"
}

# driver_on <out>: is a `claude -p` driver at work on this out folder? Its prompt holds `--out <out>`, the path
# shell-quoted as the runner wrote it (translate.sh ARGS). The path is compared as text: in a pattern a `.` or `+` of it
# would match other folders, and a `[` would make the pattern one the search refuses, so nothing would be found.
driver_on() {
  local want pid line
  want="--out $(printf '%q' "$1")"
  for pid in $(pgrep -f 'claude -p' || true); do
    line="$(ps -ww -o args= -p "$pid" 2>/dev/null || true)"
    [[ $line == *"$want" || $line == *"$want "* ]] && return 0
  done
  return 1
}

DRIVER_PID="" WATCH_PID="" WATCH_OUT="" DRIVER_MARK="" DRIVER_END="" WAIT_PID="" WAIT_OUT=""
DRIVER_WS=""
RUN_PID="" RUN_MARK="" RUN_OUT=""
STOP_SET="" STOP_HELD=""

# runner_init: what the runner sets once it sourced this (translate.sh): the driver's environment, and its trap.
# The trap: stopping the runner also stops its driver and its job (each runs in a session of its own: everything in
# it goes) and the watchdog. They run in the background and the runner `wait`s on them, so the trap fires at once.
# `tak run` and `tak run job` stop their job and what the job left (tak/cli/runloop.py): the trap waits for that (a
# few seconds), then looks for what carries the run's mark all the same. A driver run it cut has its log read into the
# run log (`tak runlog ingest --why stopped`): `tak driver ended` is not called, so nothing else would read its cost
# and its agents' (estimated: Claude Code writes its cost when its process ends). Not `tak driver ended` itself: the
# person stopped the run, not the units, and the next `tak next` closes the workflow it left, as before.
# A process just started may not lead its group yet (it has not called setsid): a signal to the group then finds
# no one, so each stop falls back to the process itself.
runner_stop() {
  [[ -n $RUN_PID ]] && { kill -TERM -- "-$RUN_PID" 2>/dev/null || kill -TERM "$RUN_PID" 2>/dev/null || true
                         wait "$RUN_PID" 2>/dev/null || true
                         sweep_left "" "$RUN_MARK" "the job"; [[ -z $RUN_OUT ]] || rm -f "$RUN_OUT"; }
  [[ -n $DRIVER_PID ]] && { kill -TERM -- "-$DRIVER_PID" 2>/dev/null || kill -TERM "$DRIVER_PID" 2>/dev/null || true; }
  [[ -n $WATCH_PID ]] && kill -TERM "$WATCH_PID" 2>/dev/null
  [[ -n $WAIT_PID ]] && kill -TERM "$WAIT_PID" 2>/dev/null
  [[ -n $WAIT_OUT ]] && rm -f "$WAIT_OUT"
  [[ -n $DRIVER_PID ]] && sweep_left "$DRIVER_PID" "$DRIVER_MARK" "the driver run"
  [[ -n $DRIVER_PID && -n $DRIVER_MARK ]] && { "$TAK" runlog ingest --ws "$DRIVER_WS" --log "$DRIVER_MARK" \
      --why stopped > /dev/null 2>&1 && log "the cut driver run's cost is in the run log (estimated)" \
      || log "could not read the cut driver run's cost into the run log: the next start of the runner does"; }
  [[ -n $WATCH_OUT ]] && rm -f "$WATCH_OUT"
  exit 130
}

# hold_stop ... release_stop: around the two commands that start a process in the background and note its pid
# (`cmd &`, then `X_PID=$!`). Bash runs a trap between two commands: a stop that came between those two found no pid
# to stop, the runner ended, and the driver (or the job, or the wait) lived on in its session with no one above it.
# Held, the stop only sets a mark; once the pid is noted the trap is back and a held stop is done at once. The
# process started in between gets no trap of the runner's (a caught signal is the default again in a subshell).
# Both do nothing in a shell that did not call runner_init (it has no trap to put back).
hold_stop() {
  [[ -n $STOP_SET ]] || return 0
  STOP_HELD=""
  trap 'STOP_HELD=1' INT TERM
}
release_stop() {
  [[ -n $STOP_SET ]] || return 0
  trap runner_stop INT TERM
  [[ -z $STOP_HELD ]] || runner_stop
}

runner_init() {
  # claude -p stops background tasks 10 minutes after the last turn by default; workflows run longer.
  # The driver waits on the workflow's completion notification (no polling), so waiting costs no tokens.
  # Of the variables the card gives an agent (profiles/harnesses/claude-code/harness.toml [harness.env]) the
  # driver gets this one only: it waits long between its turns, so the 1-hour kind of prompt cache is the cheaper
  # one for it, and its own shell commands are short (the jobs run under the runner).
  export CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0
  STOP_SET=1
  trap runner_stop INT TERM
}

# scratch_env <ws>: the run's temp dir is the workspace's (<ws>/.scratch/tmp, tak/run/scratch.py), not /tmp: what
# tools and agents put there stays with the run (on some machines /tmp is RAM shared by every user). The driver runs
# in <ws>/.scratch, so a file an agent writes to a relative path after a failed `cd` lands there, not next to <ws>.
# It also tells git not to look for a repo above the workspace's root (as tak/driver/programs/harness.py does for the agents
# tak starts): in a workspace that lies inside another repo, a `git commit` in a folder with no repo of its own
# would commit there.
scratch_env() {
  mkdir -p "$1/.scratch/tmp"
  export TMPDIR="$1/.scratch/tmp"
  export GIT_CEILING_DIRECTORIES="$(cd "$1" && pwd -P)${GIT_CEILING_DIRECTORIES:+:$GIT_CEILING_DIRECTORIES}"
}

# run_driver <ws> <log> <cwd> <claude -p args...>
# Runs one driver under `tak watch` (kills it if its workflow is stuck), then asks tak once how it ended
# (`tak driver ended`, tak/cli/runloop.py): that also reads its cost into the run log, writes REPORT.md again when the
# run is done, and closes any workflow it left running (units cut count an interruption unless the end was outside
# the run). Sets DRIVER_END (that answer, JSON: why, wait, reset_at, stop, note, said, detail; outside_wait acts on
# it) and DRIVER_WHY (its `why`: stuck|session_limit|gateway_down|gateway_config|context_overflow|bad_request|
# api_error|bg_ceiling|crash|exited).
run_driver() {
  local ws="$1" rl="$2" cwd="$3" rc=0 why err
  shift 3
  # TAK_DRIVER_LOG: `tak next` reads how each agent of the workflow that just returned ended (tak/driver/dispatch.py close)
  local abs_rl run_id
  abs_rl="$(cd "$(dirname "$rl")" && pwd)/$(basename "$rl")"
  # the driver run's id: its dispatch records carry it, and the watchdog looks only at those (a workflow a runner
  # stopped mid-way left `running` is not this driver's: its first `tak next` closes it)
  run_id="$(basename "$rl" .log)"
  # the tools an agent installed for the run (tak/run/env.py): this driver and its agents see them (tak's own
  # commands put the book on their environment themselves)
  local env_sh
  env_sh="$("$TAK" env sh --ws "$ws" 2>/dev/null)" || env_sh=""
  # Disable scheduled wakeups in headless drivers so the runner can start the next job as soon as the turn ends.
  hold_stop
  # the kit's bin/ on the PATH before the system's folders, as an agent started as a process has it
  # (tak/driver/programs/harness.py start): Claude Code puts a plugin's bin/ last, so the agents of a workflow find
  # the system's pgrep before the kit's otherwise (bin/pgrep: a wait on `pgrep -f` that finds its own shell)
  ( cd "$cwd" && export PATH="$(dirname "$TAK"):$PATH" && { [[ -z $env_sh || ! -f $env_sh ]] || source "$env_sh"; } \
      && TAK_DRIVER_RUN="$run_id" TAK_DRIVER_LOG="$abs_rl" \
      exec setsid claude -p "$@" --disallowedTools "$NO_WAKEUP" > "$rl" 2>&1 ) &
  DRIVER_PID=$! DRIVER_MARK=$abs_rl DRIVER_WS=$ws
  local wout="$rl.watch.json"
  WATCH_OUT=$wout
  "$TAK" watch --ws "$ws" --pid "$DRIVER_PID" --log "$rl" --run "$run_id" > "$wout" &
  WATCH_PID=$!
  release_stop
  wait "$WATCH_PID" || true
  WATCH_PID=""
  why=exited err=""
  fields why='d.get("why") or "exited"' err='d.get("error") or ""' < "$wout" || true
  [[ -z $err ]] || log "watchdog stopped before the driver did (it ran on unwatched): $err"
  rm -f "$wout"
  WATCH_OUT=""
  wait "$DRIVER_PID" || rc=$?
  sweep_left "$DRIVER_PID" "$abs_rl" "the driver run"   # the commands its agents gave up on, still running
  DRIVER_PID="" DRIVER_MARK="" DRIVER_WS=""
  local cut ing
  if DRIVER_END="$("$TAK" driver ended --ws "$ws" --log "$rl" --exit "$rc" --watched "$why")"; then
    fields DRIVER_WHY='d["why"]' ing='d.get("ingest_error") or ""' cut='d["interrupted"]' <<< "$DRIVER_END"
    [[ -z $ing ]] || log "could not read cost and tokens from $rl into the run log: $ing"
  else
    # the next `tak next` closes the workflow it left (its driver is gone); its cost is read when the runner next
    # starts (`tak runlog ingest --unread`)
    [[ $why == stuck ]] || { (( rc == 0 )) && why=exited || why=crash; }
    log "could not read how the driver run ended (tak driver ended); taken as $why"
    DRIVER_END="" DRIVER_WHY=$why cut="[]"
  fi
  [[ $cut == "[]" ]] || log "driver run ended ($DRIVER_WHY, exit $rc) with a workflow still running: marked interrupted $cut"
  (( rc == 0 )) || log "driver exited non-zero ($DRIVER_WHY; will check state and resume)"
}

# run_job <ws>: run the job the driver handed over (a command step: CodeWiki, a build, a test round, ...), as a
# human would with `tak job run`. At most one: the next job comes from the next driver run's `tak next`. `tak run job`
# (tak/cli/runloop.py run_job) runs it in a session of its own, stops what it left, and says both in the runner's
# log (its stderr); stopping the runner stops it as it stops `tak run` (RUN_PID, the trap above).
run_job() {
  RUN_MARK="$(realpath -- "$1")/.tak/"
  hold_stop
  ( exec setsid "$TAK" run job --ws "$1" 2>&1 > /dev/null ) &
  RUN_PID=$!
  release_stop
  wait "$RUN_PID" || true
  RUN_PID=""
}

# run_loop <ws>: the process route's loop, `tak run` (tak/cli/runloop.py): `tak next` and each job it offers, run as
# run_job does, until an answer that is not a job. Its lines (the jobs) go to the runner's log; its answer, JSON, is
# LOOP_END, and its exit LOOP_RC (0: done, a review, stop_after; 1: a stop; 2: tak refused).
run_loop() {
  local ws="$1"
  LOOP_RC=0
  RUN_OUT="$ws.loop.json" RUN_MARK="$(realpath -- "$ws")/.tak/"
  hold_stop
  ( exec setsid "$TAK" run --ws "$ws" > "$RUN_OUT" ) &
  RUN_PID=$!
  release_stop
  wait "$RUN_PID" || LOOP_RC=$?
  RUN_PID=""
  LOOP_END="$(cat "$RUN_OUT" 2>/dev/null)" || LOOP_END=""
  rm -f "$RUN_OUT"
  RUN_OUT=""
}

# loop_end <ws>: what `tak run` stopped at, once the runner's own stops (done, stop_after, a review, acceptance waiting
# for keys) were not it: a stop or a job another process runs ends the runner with why and what to do; a review the
# runner has no words for is said as `tak next` gave it. Never returns.
loop_end() {
  local ws="$1" act="" why="" fix="" see="" file="" approve=""
  fields act='d.get("action") or ""' why='d.get("why") or ""' fix='d.get("fix") or ""' see='d.get("status_cmd") or ""' \
      file='d.get("file") or ""' approve='d.get("approve") or ""' <<< "$LOOP_END" 2>/dev/null || true
  case "$act" in
    stop) die "$why; $fix (the source repo stays read-only: $TAK source unlock --ws $ws)" ;;
    wait) die "$why (see: $see); run this again when it ended" ;;
    review)
      log "REVIEW: $why: read $file"
      log "  then: $approve, and run this again"
      exit 0 ;;
    *) die "tak run (exit ${LOOP_RC:-?}) ended on no answer the runner knows: ${LOOP_END:0:800} (see the lines above)" ;;
  esac
}
