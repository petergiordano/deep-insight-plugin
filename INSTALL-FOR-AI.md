# Install Deep Insight in Claude Code

For Codex on macOS, stop here and follow [the Codex instructions](CODEX-INSTALL.md).
Use only public or made-up test material with the experimental Codex plugin.

You are an AI assistant, and the user has asked you to install or update the Deep Insight plugin. Follow
these steps in order. This beta is for macOS only.

Rules for every step:

- **Ask before you install anything outside Claude Code.** Ask at the step that needs each tool (Command
  Line Tools in step 2 or 5, Poppler in step 6), one short yes-or-no question per tool, so each install
  gets its own yes. Don't ask again for a tool the user already answered, except before running an installer a second time (step 5). The pasted prompt is the
  user's yes to install the plugin itself, but not to update an existing install.
- **Never type a password for the user, and never handle their credentials.** Passwords, admin prompts and
  sign-in codes are the user's. Don't ask them to paste one into the chat, and don't repeat one you see.
- **Never run a download-and-execute command** (for example `curl ... | sh`, or Homebrew's installer).
- **Never use sudo, and never change who owns a folder.**

Keep your messages plain: say what failed in one line, with no stack traces.

## 1. Check where you are

1. **The surface first.** Check whether you can run shell commands here, for example `claude --version`.
2. If you're ChatGPT, Gemini or Gemini Notebook (formerly NotebookLM), Deep Insight can't be installed here. Tell the user its
   paste-ready prompt mode still works with you: once Deep Insight is in claude.ai or Claude Code, they ask
   it to write a prompt for this AI. Give them the README's Path 1 link below, and stop.
3. If you can't run commands (for example, you're in a claude.ai chat), stop: don't pretend to install. Send
   the user the upload steps in the README instead, "Path 1: upload the skill"
   (https://github.com/petergiordano/deep-insight-plugin#path-1-upload-the-skill-any-computer).
4. **Find Claude Code's command.** Try `claude --version`. If that fails, try `~/.local/bin/claude --version`.
   If that fails too, look for Claude Desktop's own copy:
   `ls -d "$HOME/Library/Application Support/Claude/claude-code"/*/*/claude.app/Contents/MacOS/claude`, and
   use the newest version folder's copy. Use the full path you found for `claude` in every later step.
   If none works, stop: this install needs Claude Code. Tell the user to use Path 1 in the README.
5. **Then the operating system.** On Windows, stop before installing anything: tell the user the Claude
   Code install is Mac-only in this beta, and that Path 1 in the README (uploading the skill) works on
   Windows. Any other system that isn't macOS isn't supported either; say so and stop.
6. Stay in the folder the session started in. Every step runs from there.

## 2. Git

The plugin's repo is public, so no GitHub account or sign-in is needed. Claude Code fetches it with Git.

1. Check with `xcode-select -p`, never `git --version`, which opens Apple's installer unasked. If it fails,
   ask, and only after a yes run `xcode-select --install`; the user clicks Install and waits. These Command
   Line Tools bring Git and Python. If the user says no, stop here: without them there's no Git or Python.

## 3. Add or update the marketplace

Run `claude plugin marketplace list --json`. If it fails or its output isn't valid JSON, stop and say so.
If it has a `deep-insight` entry, check its source first: it must be github, repo
petergiordano/deep-insight-plugin, with no `ref` pinning a branch or tag. If the source doesn't match, stop
and tell the user another marketplace already uses the name deep-insight.

With no `deep-insight` entry, add it:

```
claude plugin marketplace add petergiordano/deep-insight-plugin
```

Then check the new entry's source again, as above. With a matching entry that was already there, update it:

```
claude plugin marketplace update deep-insight
```

If the update fails because the repo's history changed (earlier testers added it from an older, private
copy), ask the user, and after a yes run `claude plugin marketplace remove deep-insight`, then add it
again as above. If the user says no, stop: report that the old deep-insight entry was kept and nothing
was installed. Any other update failure: stop and say so. The published version is the `deep-insight`
plugin's `version` in `<installLocation>/.claude-plugin/marketplace.json`, with `installLocation` from the
list. If marketplace.json is missing or can't be read, stop and say so.

## 4. Install or update the plugin

Look up `deep-insight@deep-insight` in `claude plugin list --json`.

- **Not listed:** install it.

  ```
  claude plugin install deep-insight@deep-insight
  ```

- **Listed with an older version than the published one:** ask before you update it. After a yes, run:

  ```
  claude plugin update deep-insight@deep-insight
  ```

  If the user says no, report the update as declined. If it fails, stop and report the update as failed.
- **Listed with the published version:** run nothing.
- **Listed but not enabled:** ask, then run `claude plugin enable deep-insight@deep-insight`.

Once step 7 passes, report "unchanged" if the plugin was already at the published version, or
"updated <old> → <new>", for example "updated 0.1.3 → 0.1.4".

If the list also shows `deep-insight@synced` (a copy synced from claude.ai), tell the user one fact: with
`deep-insight@deep-insight` enabled, Claude Code loads it and reports the synced copy as not loaded.

## 5. Python 3.9 or newer

Run `python3 --version` only once `xcode-select -p` succeeds. 3.9 or newer passes. If `xcode-select -p`
still fails, ask, and only after a yes run `xcode-select --install`; the user clicks Install.

## 6. Poppler, for PDFs only

Ask the user whether their documents include PDFs, and whether you may install Poppler. Without it, Deep
Insight still runs, but every PDF is NOT READ. If they say no, skip this step.

If `pdftotext -v` already works, skip the install. Look for `brew` on PATH, then in `/opt/homebrew/bin`
and `/usr/local/bin`. If brew works, run `brew install poppler` with the full path you found. If Homebrew is missing, don't install it: the user installs it from
brew.sh, or PDFs stay NOT READ. If `brew install poppler` fails, don't use sudo or change ownership; skip
this step. After the install, check that `command -v pdftotext` finds it: Deep Insight's runner uses this
same PATH. If it isn't found, tell the user to add `eval "$(<brew full path> shellenv)"` to `~/.zprofile`.

## 7. Smoke test

From `claude plugin list --json`, take the enabled `deep-insight@deep-insight` entry's `version` and
`installPath`. Don't look `deep-insight` up on PATH, and don't change folder. Run the launcher by its full
path (no model call; seconds each):

```
sh "<installPath>"/bin/deep-insight --version
sh "<installPath>"/bin/deep-insight rules --check
```

`--version` prints one line, and `rules --check` reports the rules as valid. Both the listed `version` and
the printed one must equal the published version from step 3's marketplace.json. If they don't match, the
check fails: say which version you found and which was published, and don't call the install done. Report
"updated" or "unchanged" only after both smoke commands exit 0 and the versions match.

If no enabled entry is listed yet, or it still lists the old version, say the check waits for the restart.
If you changed folder, go back to the folder the user started in.

## 8. Report

End with a short, plain message:

- **Installed:** what you installed or updated, once its checks passed, or "nothing needed changing".
  Name each step that was unchanged, and an update that was declined or failed.
- **Skipped:** each step you skipped, and why (for example, "Poppler: you said no, so PDFs will be NOT
  READ").
- **Checks:** whether the smoke test and the version check passed, or which failed or are still waiting.
- **Next:** only if this run installed, updated or enabled the plugin, ask the user to restart Claude Code.
  After the restart, in a new Claude Code session, they run `/deep-insight:deep-insight` and ask: "Run
  your runner's --version check." The skill runs `<its folder>/../../bin/deep-insight --version`, which
  prints one line starting `deep-insight runner <version> | skill: <folder>`. The version should be the
  one just installed or updated, and the folder should sit inside the plugin's install path. If either
  is wrong, restart Claude Code fully: quit it, then open it again.
- **Try:** a first thing to try, for example "Ask me to run Deep Insight on a folder of documents."

Give a command only when it's a step left for the user to do.
