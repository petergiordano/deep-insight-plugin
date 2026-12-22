# Try Deep Insight in Codex on a Mac

**Use public or made-up test files only.** This experimental build (0.1.7-beta.2) sends excerpts
and relative filenames to OpenAI while making the plan. Keep your question and filenames public or made up too. If you approve the run, it sends document text and saves full
text copies on your Mac. Read [Privacy](PRIVACY.md) before you start.

You need Python 3.9 or later, Node.js with npm, and an existing Codex sign-in through ChatGPT
stored in a file. The runner requires `gpt-6.2-sol`. Access varies by account. It checks ChatGPT sign-in
but doesn't measure charges or verify billing. You don't need Claude.
For a PDF, install Poppler first or save the document as text.

## Install a separate copy of Codex

The runner needs the experimental thread controls in Codex CLI 0.180.0-alpha.2. In Terminal,
install that exact version in its own folder. This leaves your usual CLI in place.

```sh
export DI_HOME="$HOME/deep-insight-preview"
mkdir -p "$DI_HOME"
npm install --prefix "$DI_HOME/cli" --no-audit --no-fund --ignore-scripts @openai/codex@0.180.0-alpha.2
export CODEX_BIN="$DI_HOME/cli/node_modules/.bin/codex"
"$CODEX_BIN" --version
```

Stop unless you see `codex-cli 0.180.0-alpha.2`. Repeat both export lines in each new Terminal
window. Keep using the same window for the steps below.

## Check the download offline

Download [deep-insight-codex.zip](deep-insight-codex.zip) to Downloads. If GitHub shows a page
for the ZIP, click **Download raw file**. Leave the file zipped.
Start with a fresh destination. If your browser expanded the archive, move the resulting
`deep-insight-codex` folder into `$DI_HOME` and skip the unzip command.

```sh
unzip -n "$HOME/Downloads/deep-insight-codex.zip" -d "$DI_HOME"
market="$DI_HOME/deep-insight-codex"
runner="$market/plugins/deep-insight/bin/deep-insight"
"$runner" --version
"$runner" rules --check
```

The version line should show 0.1.7-beta.2 and the skill folder inside this download. Both commands
must succeed. Neither submits a document or makes a model call.

## Add the plugin

Keep the extracted marketplace folder where it is. Register it with Codex and check the listing.

```sh
"$CODEX_BIN" plugin marketplace add "$market"
"$CODEX_BIN" plugin add deep-insight@deep-insight-local
python3 -I "$market/plugins/deep-insight/install_direct.py"
"$CODEX_BIN" plugin list --marketplace deep-insight-local
```

Look for `deep-insight` in the installed plugins. If the marketplace name is already in use, check
which folder it points to before changing anything.

The Python command links the short skill name into your Codex home. It leaves existing skills
alone. If it reports a name conflict, check the existing entry before proceeding. Keep the
extracted folder in place. For a custom CLI location, set `CODEX_BIN` when starting Codex.

**Upgrading from beta 1?** Keep the old folder and extract the new ZIP into a fresh directory.
Remove the old plugin and marketplace registration using the commands below before registering
the new folder. Keep the pinned CLI in place.

## Try coaching first

Open a new Codex chat. You can use your usual Codex app without a separate launcher.

> `$deep-insight` I have seven years of fictional governors’ speeches and want to explore how their rhetoric relates to a democracy index.

Expect one question before any file inspection. Try “Elections” as your reply. Check that
the new question keeps the seven years and the index. The explicit command matters because
plain prose may lead Codex to look at files first.

## Try one made-up document

These commands start a Codex session in a new folder. The next request uses your ChatGPT account.

```sh
trial=$(mktemp -d)
mkdir "$trial/notes"
printf '%s\n' 'We deliver every weekday. Deliveries stop on the last Friday of each month.' > "$trial/notes/schedule.txt"
cd "$trial" && "$CODEX_BIN"
```

Ask Codex to do the following.

> `$deep-insight` Plan a review of the fictional notes in the notes folder. When do deliveries stop despite
> the weekday policy? Show me the plan and wait for approval.

Review the file list and proposed passes. If the list contains only the sample file, approve the
run. Check the report and receipts for “Deliveries stop on the last Friday of each month.”

If sign-in fails, check that your Codex installation uses file-backed ChatGPT sign-in. Never paste
a sign-in file or key into chat. If the runner reports a version, hook, model or isolation problem,
stop. It won't switch to Claude or use an API key.

## Remove the plugin

In Terminal, with `CODEX_BIN` set as above, run the following commands if you added this marketplace.

```sh
# Remove only the link made for this exact marketplace.
alias_path="${CODEX_HOME:-$HOME/.codex}/skills/deep-insight"
if [ -n "$market" ] && [ -L "$alias_path" ] && [ "$alias_path" -ef "$market/plugins/deep-insight/direct" ]; then
  unlink "$alias_path"
fi
"$CODEX_BIN" plugin remove deep-insight@deep-insight-local
"$CODEX_BIN" plugin marketplace remove deep-insight-local
```

You can now remove the preview folder if it contains only this installation. Delete the trial
folder separately when you've finished checking the results.
