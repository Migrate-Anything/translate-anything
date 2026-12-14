export const meta = {
  name: 'swarm',
  description: 'Run one TranslateAnything phase: one agent per work unit, scheduled as a dependency DAG',
  whenToUse: 'Driven by /translate via `tak next` (which embeds the units). Not meant to be started by hand.',
  phases: [
    { title: 'Swarm', detail: 'one agent per unit; a unit starts when all its deps have finished' },
  ],
}
// @tak-args

// TAK_ARGS is injected by `tak next` (tak/driver/wf.py). Fallback to `args` for manual runs.
const A = (typeof TAK_ARGS !== 'undefined') ? TAK_ARGS : args
if (!A || !Array.isArray(A.units)) throw new Error('swarm: missing units (run via `tak next`)')
if (!A.task || typeof A.task.text !== 'string') throw new Error('swarm: missing task (run via `tak next`)')

const PLUGIN = 'translate-anything'
const byId = Object.fromEntries(A.units.map(u => [u.id, u]))
const started = {}

// The task of one unit. Its words are not here: they are tak/driver/task.py's, which `tak next` writes into A.task
// (the text with holes, and the run's values), so that every way of starting an agent gives the same words. The
// fill is that file's rule: one pass, a `{name}` is replaced only when its value is a string.
function prompt(u) {
  const v = { ...A.task.run, id: u.id, kind: u.kind, agent: u.agent }
  return A.task.text.replace(/\{([a-z]+)\}/g, (m, k) => (typeof v[k] === 'string' ? v[k] : m))
}

function run(u) {
  if (!started[u.id]) {
    const deps = (u.deps || []).filter(d => byId[d]).map(d => run(byId[d]))
    // No result schema: an agent hands in its words itself (`tak say`, step 6 of its task), and tak reads how it
    // ended from the disk (tak/driver/dispatch.py close). What it returns here only says that it ended.
    started[u.id] = Promise.all(deps).then(() =>
      agent(prompt(u), {
        label: `${A.phase}:${u.id}`,
        phase: 'Swarm',
        agentType: `${PLUGIN}:${u.agent_type || u.agent}`,   // the role's tool set (tak/run/models.py ROLE_TYPE)
        ...(u.model ? { model: u.model } : {}),     // from the `models` config (tak/run/models.py)
        ...(u.effort ? { effort: u.effort } : {}),
      }).then(() => true).catch(() => false))   // died, killed or hit a session limit: lost, not a failed try
  }
  return started[u.id]
}

phase('Swarm')
log(`${A.phase}: ${A.units.length} units`)
// Nothing here is passed to tak: the driver's next `tak next` closes the dispatch from what each agent handed in.
// The result is kept small on purpose (it lands in the driver's context): counts, and the ids of the lost units.
const results = await Promise.all(A.units.map(run))
const lost = A.units.filter((u, i) => !results[i]).map(u => u.id)
log(`${A.phase}: ${results.length - lost.length}/${results.length} agents ended, ${lost.length} lost`)
return { phase: A.phase, units: results.length, ended: results.length - lost.length, lost }
