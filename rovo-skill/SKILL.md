---
name: cli-anything
description: Build a CLI-Anything Python harness for a GUI application or source repository, or refine, test, validate or list existing CLI-Anything harnesses.
---

# CLI-Anything for Rovo CLI

Read `cli-anything-plugin/HARNESS.md` beside this skill, then read the
matching file in `cli-anything-plugin/commands/` before working on the target.

| User request | Guide |
| --- | --- |
| Build a harness from a local source path or repository URL | `cli-anything.md` |
| Extend an existing harness | `refine.md` |
| Run unit and end-to-end tests | `test.md` |
| Check a harness against the methodology | `validate.md` |
| Find existing harnesses | `list.md` |

Treat slash commands in these guides as descriptions of the workflow.
Use the file and terminal tools available in the current Rovo session.
If the target is ambiguous, ask for its source path or repository URL.

Resolve plugin resources relative to this skill. The bundled plugin includes
the guides, REPL skin, preview helper, skill generator and its template.
The preview protocol is in `docs/PREVIEW_PROTOCOL.md`. Write harness output
in the target workspace and keep the installed skill unchanged.

For a build or refinement, follow the harness layout and real backend
requirements in the methodology. Verify both human-readable and `--json`
output. Report the commands run and their results, including any end-to-end
checks skipped because a backend was unavailable.
