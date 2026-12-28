#!/usr/bin/env bash
# Run (or resume) a real migration in the background with the headless /translate driver, or, on the process route
# (config swarm=process, or an agent program other than Claude Code: --harness), with no driver: `tak run` asks
# `tak next` and runs each job itself (tak/cli/runloop.py), and no `claude` is needed.
# At a review (the source analysis, the dependency decisions) it stops and tells you what to do, unless
# --auto-approve (a test run): then it approves the draft as it is and goes on.
#
#   scripts/translate.sh <source-repo> <out-dir> --pair <source-lang>-<target> [--yolo] [--fg] [--set k=v ...]
#                           [--auto-approve]                     # approve each review stop as it is (a test run)
#                           [--spec spec.md]                     # see tak init --help
#                           [--deliver contract.toml]            # at the end, the target back inside a copy of
#                                                                # the source repo (tak/testing/deliver/__init__.py)
#                           [--model claude-opus-5-5]            # the driver only (its effort: config
#                                                                # models.driver.effort, else models.default.effort)
#                           [--cheap]                            # agents on the tier `cheap` of the agent program,
#                                                                # driver and CodeWiki on haiku, at most 4 mined repos
#                           [--docs-model M]                     # CodeWiki's model (after --cheap: e.g. a codex model)
#                           [--stop-after PHASE]                 # stop once the run moves past PHASE (a cheap
#                                                                # partial run); --stop-after '' goes on
#                           [--harness NAME|PATH]                # the agent program's card (config harness:
#                                                                # profiles/harnesses/<NAME>, or a folder of yours)
#   Agents: config `models`, by role, in tiers the agent program's card names (default: strong; mid for the eight
#           roles DEFAULT_MODELS names in tak/run/models.py), e.g. --set 'models.agent.implementer={"model":"mid"}'
#           or any model name; this run's model of a tier: --set 'models.tiers={"strong":"<m>"}'
#           Other models behind a gateway (Claude Code): --set 'models.map={"opus":"<m1>","sonnet":"<m2>","haiku":"<m3>"}'
#           (and config `prices` for their cost)
#   CodeWiki: its own config, or --set models.external.codewiki.main_model=... (and cluster_model)
#   Human help for the run log: tak log human <minutes> "<what>" --ws <out-dir>
#   tail -f <out-dir>.log
# A workflow with no move for stall_minutes (config, default 30) is killed and resumed; see tak/driver/watch.py.
set -euo pipefail

KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$KIT/.venv/bin"
TAK="$KIT/bin/tak"
MAX_RUNS=200   # a safety net: a migration has a short driver run per job; the real stop is "no progress"
MAX_WAITS=10   # usage-limit waits before giving up (scripts/lib.sh outside_wait)
source "$KIT/scripts/lib.sh"
runner_init

[[ $# -ge 2 ]] || { sed -n 2,22p "$0"; exit 2; }
SRC="$(realpath "$1")"; OUT="$(realpath -m "$2")"; shift 2
read_flags "$@"
MODEL="${MODEL:-claude-opus-5-5}"
# no pair is the default: no target language is the kit's own (tak init asks for one too)
[[ -n $PAIR ]] || { echo "--pair <source-lang>-<target> is required (e.g. --pair c-go): no language is the default" >&2; exit 2; }
LOG="$OUT.log"
# CodeWiki: the kit's own venv when it has one (a clone set up for development), else TAK_CODEWIKI or `codewiki` on
# PATH, as tak finds it (a kit installed as a plugin has no venv)
CW=()
if [[ ${TAK_CODEWIKI:-$VENV/codewiki} == "$VENV/codewiki" && -x $VENV/codewiki ]]; then
  export TAK_CODEWIKI="$VENV/codewiki"
  CW=(--set "codewiki_bin=\"$VENV/codewiki\"")
fi
INIT=("$SRC" --pair "$PAIR" "${LANGS[@]}" --out "$OUT" "${CW[@]}" "${SETS[@]}")
[[ $YOLO == 1 ]] && INIT+=(--yolo)

if [[ $FG == 0 && -z "${MIGRATE_CHILD:-}" ]]; then
  # the checks of `tak init` here, not in the background log: a bad --set stops now, and the models shown are the
  # ones the run will use (its stored config with these --set on top)
  models="$("$TAK" init --check "${INIT[@]}")" || { echo "$models" >&2; exit 2; }
  mkdir -p "$(dirname "$OUT")"
  # the run's lock, taken before this returns and handed to the runner (its fd 9), so a second start is refused
  # here and not in a log, and whoever asks right after (`tak run wait`) sees the run as going
  exec 9>> "$OUT.lock"
  flock -n 9 || { echo "another run holds $OUT.lock (its log: $LOG)" >&2; exit 2; }
  args=(--pair "$PAIR" "${LANGS[@]}" --model "$MODEL" "${SETS[@]}"); [[ $YOLO == 1 ]] && args+=(--yolo)
  [[ $AUTO == 1 ]] && args+=(--auto-approve)
  MIGRATE_CHILD=1 MIGRATE_LOCKED=1 detach "$LOG" "$0" "$SRC" "$OUT" "${args[@]}"   # scripts/lib.sh: a session of its own
  echo "migration started (pid $!)"
  echo "models:  driver $MODEL; agents and CodeWiki (config \`models\`):"
  echo "$models"
  echo "follow:  tail -f $LOG"
  echo "status:  $TAK status --text --ws $OUT"
  echo "stop:    kill $!   (re-run the same command to resume)"
  exit 0
fi

mkdir -p "$(dirname "$OUT")"
# started in the background by the lines above, the lock came with fd 9; else (--fg) it is taken here
if [[ -z ${MIGRATE_LOCKED:-} ]]; then
  exec 9> "$OUT.lock"
  flock -n 9 || die "another run holds $OUT.lock"
fi
unset MIGRATE_LOCKED
# However this runner ends (done, a review, stop_after, a failure, a signal), the agents tak keeps at work beside the
# phases stop with it (tak/driver/side.py): a run that stopped has no process left. Their dispatch stays open, and
# the next start of the runner starts them again.
trap '"$TAK" side stop --ws "$OUT" > /dev/null 2>&1 || true' EXIT
# the run as it will be (its stored config, these --set on top): whether it needs a driver (its route)
"$TAK" doctor --pair "$PAIR" --ws "$OUT" "${SETS[@]}" > "$OUT.doctor.json" || true
fields ROUTE='(d.get("harness") or {}).get("route") or "workflow"' HARNESS='(d.get("harness") or {}).get("name") or ""' \
    SESSION='(d.get("harness") or {}).get("session") or ""' missing='[k for k, v in d["checks"].items() if not v]' \
    warned='[k for k, v in d.get("warnings", {}).items() if not v]' tools='[k for k, v in d.get("tools", {}).items() if not v]' \
    < "$OUT.doctor.json"
[[ $missing == "[]" ]] || die "missing: $missing (see $OUT.doctor.json)"
[[ $warned == "[]" ]] || log "warning: $warned (see $OUT.doctor.json; the run goes on)"
if [[ $ROUTE == workflow ]]; then   # the process route has no driver: its agents' program is a check of doctor's
  driver_on "$OUT" && die "a claude driver is already running on $OUT"
  command -v claude > /dev/null || die "the claude CLI is not on PATH (the runner starts each driver run with it; or --harness <another agent program>, which takes the process route)"
fi
sweep_left "" "$OUT.run" "an earlier runner of $OUT"   # one killed with SIGKILL could not clean up after itself
if [[ $tools != "[]" ]]; then   # with --yolo an agent installs them in env.prefix (tak next sends it); else a stop
  [[ $YOLO == 1 ]] || die "missing tools: $tools (see $OUT.doctor.json; or run with --yolo, an agent installs them)"
  log "missing tools: $tools: an agent installs them in env.prefix (--yolo)"
fi

ARGS="$(printf '%q ' "${INIT[@]}")"      # same arguments, shell-quoted, for the driver prompt
if [[ $ROUTE == workflow ]]; then
  log "models: driver $MODEL"
else
  log "no driver: the process route (tak run starts each agent with harness '$HARNESS')"
fi
log "tak init $ARGS"
"$TAK" init "${INIT[@]}" | sed 's/^/  /' || die "tak init"
# the driver runs an earlier runner left unread (killed outright: its trap did not run): their cost into the run log.
# After the sweep above, so no driver of that runner is still writing its log.
if unread="$("$TAK" runlog ingest --ws "$OUT" --unread)"; then
  n=0 runs="" bad=""
  fields n='len([x for x in d["ingested"] if "cost_usd" in x])' runs='"; ".join(x["run"] for x in d["ingested"] if "cost_usd" in x)' \
      bad='"; ".join(x["run"] + ": " + x["error"] for x in d["ingested"] if "error" in x)' <<< "$unread" || true
  (( n == 0 )) || log "read $n driver runs an earlier runner left unread into the run log: $runs"
  [[ -z $bad ]] || log "could not read these driver run logs into the run log: ${bad:0:500}"
else
  log "could not look for driver run logs left unread (tak runlog ingest --unread: see the lines above)"
fi
if [[ $ROUTE == workflow ]]; then
  eval "$("$TAK" models env --ws "$OUT" --driver "$MODEL")"   # config models.map: tiers -> gateway models; EFFORT
else
  eval "$("$TAK" models env --ws "$OUT")"
fi
scratch_env "$OUT"
say_models "$OUT"
log "agent and CodeWiki models (config \`models\`):"
"$TAK" models --text --ws "$OUT" | sed 's/^/  /'

prev="" run=0 still=0
stopped() {   # the run moved past config stop_after: say how to go on and end. $1: the status JSON, if just read
  local sa
  sa="$(field 'd.get("stopped_after") or ""' <<< "${1:-$("$TAK" status --ws "$OUT")}")"
  [[ -n $sa ]] || return 1
  log "STOPPED after the $sa phase (stop_after); to go on: $0 $SRC $OUT ... --stop-after '' (or a later phase)"
}
while (( run < MAX_RUNS )); do
  run=$((run + 1))
  stopped && exit 0
  if [[ $ROUTE == process ]]; then
    # no driver: tak runs the jobs until an answer that is not one (a usage limit is waited out inside the job; a
    # run the model's API stopped before is taken up again here when the model answers one question: tak/cli/runloop.py)
    run_loop "$OUT"
    "$TAK" status --text --ws "$OUT" | sed 's/^/  /'
    log "tak run ended (exit $LOOP_RC): $(field 'd.get("action") or d.get("error") or d' <<< "$LOOP_END" 2>/dev/null || echo "${LOOP_END:-no answer}")"
  else
    run_job "$OUT"
    rl="$OUT.run$(date +%m%d-%H%M%S)-$run.log"      # the name tak/cli/report/runlog.py driver_logs looks for
    log "driver run $run (log: $rl)"
    run_driver "$OUT" "$rl" "$OUT/.scratch" "/translate-anything:translate $ARGS--headless" \
        --model "$MODEL" --effort "$EFFORT" --plugin-dir "$KIT" --permission-mode bypassPermissions \
        --output-format stream-json --verbose
    "$TAK" status --text --ws "$OUT" | sed 's/^/  /'
    log "driver said: $([[ -z $DRIVER_END ]] || field 'd.get("said","")[-800:]' <<< "$DRIVER_END" || true)"

    # a usage limit or the model's API down: wait for it (this run does not count); the API refusing: stop here
    if outside_wait "$OUT" "$MODEL"; then
      run=$((run - 1)) prev=""
      continue
    fi
  fi

  st="$("$TAK" status --ws "$OUT")"
  fields phase='d["phase"]' known='d.get("known_failures") or 0' unfinished='1 if d.get("not_finished") else 0' warned='(d.get("warnings") or {}).get("total", 0)' \
      review='d.get("review") or ""' <<< "$st"
  if [[ $phase == done ]]; then
    said=()
    [[ $unfinished != 0 ]] && said+=("the new code is NOT FINISHED: REPORT.md, Not finished")
    [[ $known != 0 ]] && said+=("delivered with $known known failures: REPORT.md, Known failures")
    [[ $warned != 0 ]] && said+=("$warned warnings: REPORT.md, How far to trust this delivery")
    if (( ${#said[@]} )); then
      log "DONE: $OUT/REPORT.md ($(IFS=';'; echo "${said[*]}" | sed 's/;/; /g'))"
    else
      log "DONE: $OUT/REPORT.md"
    fi
    exit 0
  fi
  stopped "$st" && exit 0
  if [[ -n $review && $AUTO == 1 ]]; then
    log "review stop reached ($review): approved as it is (--auto-approve)"
    "$TAK" review --text --ws "$OUT" | sed '/^How to review:/,$d; s/^/  | /'   # no one to talk it over with
    "$TAK" "$review" approve --ws "$OUT" | sed 's/^/  /' || die "tak $review approve refused"
    prev=""
    continue
  fi
  if [[ -n $review ]]; then
    rv="$("$TAK" review --ws "$OUT")"
    why="" file="" decisions="" approve=""
    fields why='d["why"]' file='d["file"]' decisions='", ".join(d["decisions"])' approve='d["approve"]' <<< "$rv" || true
    log "REVIEW ($review): $why: read $file"
    # a session of the agent program can talk it over, when its card says how (its `session`); else by hand
    if [[ -n $SESSION ]]; then
      session="${SESSION//"{dir}"/"$(dirname "$OUT")"}"
      log "  talk it over in a session: ${session//"{args}"/"${ARGS% }"}"
    fi
    log "  or by hand: edit $decisions if needed, then"
    log "  $approve && $0 $SRC $OUT --pair $PAIR --model $MODEL"
    exit 0
  fi
  if [[ $phase == tests && $YOLO == 0 && -f "$OUT/.tak/acceptance/NEEDS.md" \
        && "$("$TAK" acceptance needs --ws "$OUT" | field 'd["waiting_for_human"]')" == True ]]; then
    log "REVIEW: acceptance cases need keys, logins or services: read $OUT/.tak/acceptance/NEEDS.md"
    log "  fill $OUT/.tak/secrets.env (or log in), or: $TAK acceptance skip unmet --reason '...' --ws $OUT"
    log "  then: $0 $SRC $OUT --pair $PAIR --model $MODEL"
    exit 0
  fi
  # the process route: what `tak run` stopped at, when none of the above was it. Its stop is the run's own, said with
  # what to do: no driver runs to count, no "no progress" to wait for
  [[ $ROUTE == process ]] && loop_end "$OUT"
  [[ $DRIVER_WHY == stuck ]] && { prev=""; continue; }   # killed by the watchdog: resume, even without progress
  cur="$(progress "$OUT" "$st")"
  if [[ "$cur" == "$prev" ]]; then
    (( ++still < 2 )) || die "no progress in the last 2 driver runs$(api_note) (driver likely hit a 'stop'); see 'driver said' above (the source repo stays read-only: $TAK source unlock --ws $OUT)"
  else
    still=0
  fi
  prev="$cur"
done
die "not done after $MAX_RUNS driver runs (the source repo stays read-only: $TAK source unlock --ws $OUT)"
