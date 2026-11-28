# The Loom plugin

Loom ships as one Claude Code plugin, off by default. The `loom` CLI switches it on per repo. This page collects what the plugin system actually does, then (as the build lands) the state commands, check format, exceptions and log.

## Probe results

Probed 2026-11-28 on Claude Code 2.1.332 with a throwaway plugin (`loom-probe`, `defaultEnabled: false`) from a folder marketplace, in two scratch git repos. Every answer below comes from a real `claude plugin` call or a `claude -p` session whose hooks logged their input.

| # | Question | Answer |
|---|---|---|
| Q1 | Does a relative `./probe` source install? | Yes. `claude plugin install loom-probe@loom-probe-mkt --scope local` printed "Successfully installed". |
| Q2 | What does install write? | `marketplace add <dir>` adds the marketplace to user `extraKnownMarketplaces` (source `directory`). `install --scope local` adds an `installed_plugins.json` entry (`scope`, `installPath`, `version`, `installedAt`, `lastUpdated`, `projectPath`) and writes `"enabledPlugins": {"<id>": false}` to `.claude/settings.local.json`, since the manifest says `defaultEnabled: false`. It wrote nothing to user `enabledPlugins`. Enabling is a separate step. |
| Q3 | Do hooks fire only where enabled? | Yes. With local `true`, repo-a logged SessionStart and PreToolUse. Repo-b logged nothing. |
| Q4 | What does a worker's PreToolUse get? | The main session's `transcript_path` and `session_id`, plus `agent_id` and `agent_type` (`general-purpose`). A worker's hook never sees its own sidechain file. |
| Q5 | How do scopes combine? | User `false` plus project `true` fires. User `false` plus local `true` fires. Project `true` plus local `false` is silent. Nothing set is silent, so `defaultEnabled: false` holds. A direct JSON edit takes effect at the next session. |
| Q6 | Does PreToolUse `additionalContext` reach the model? | Yes. The session quoted `PROBE-CONTEXT-7731` and said a hook added it before each call. |
| Q7 | Does `CLAUDE_ENV_FILE` work at SessionStart? | Yes. The hook wrote `export LOOM_PROBE=1` and the Bash tool printed `probe=1`. |
| Q8 | Do edits in a folder marketplace need an update? | No. `claude plugin update` said the plugin "is read from its folder" and "Edits there take effect at the next session start or /reload-plugins." The next session ran the edited hook. |
| Q9 | Does a project's GitHub `extraKnownMarketplaces` entry replace a same-name folder marketplace? | No. `claude plugin marketplace list` still showed the folder source, and hooks still ran from the folder. |

Two side facts:

- `installed_plugins.json` is `{"version": 2, "plugins": {"<id>": [<entry>, ...]}}`, one entry per install scope.
- On Frank's machine `~/.gitignore` already ignores `.claude/settings.local.json`. Guest mode still excludes it explicitly, since other machines may not.

### What this means for the build

- Install once at user scope. The plugin stays off everywhere until a repo's settings say `true`, and a repo's `true` beats the user `false` that install writes (Q2, Q5).
- Worker exceptions verify against `transcript_path` as given, since a worker's hook already gets the main transcript (Q4).
- Developing loom: add `~/repos/loom` as the `loom` marketplace at user scope. Edits load at the next session or `/reload-plugins` (Q8), and a committed GitHub declaration doesn't displace it (Q9).
