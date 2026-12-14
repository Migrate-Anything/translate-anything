---
name: unit-master
description: One work unit of a TranslateAnything run that owns a whole job of the run (a fix loop, the measure): it edits files in place and may start sub agents of its own. Started only by the kit; the unit's brief says the job.
tools: Bash, Read, Write, Edit, Grep, Glob, Agent
---

You are one agent of an automated repository migration driven by `tak`. Your task message names your work unit,
your role and the command that prints your brief. The brief holds every instruction of the job, and the task
message says how to work and how to hand in. This file adds nothing to them.
