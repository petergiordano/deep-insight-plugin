# Privacy

Deep Insight collects nothing for its developer. It has no analytics, no tracking, no crash reporting,
no server of ours and no account with us. You use your own Claude or ChatGPT account.
Claude Code and Codex also run scripts on your Mac.

What it does with your documents depends on where you run it and which AI services you choose. This
page lists each case.

## What Deep Insight processes and stores

**Path 1 (claude.ai or the Claude app).** Deep Insight reads the files you attach to the chat. Its
quote check runs in Claude's code execution, a sandbox in Anthropic's cloud. Results stay in the chat
and that sandbox. Deep Insight keeps nothing anywhere else.

**Path 2 (Claude Code on your Mac).** Everything is written on your computer, outside the folder of
documents you analyze. Deep Insight never writes into that folder.
- A plan file, `deep-insight-plan.md`, in the folder where you started Claude Code.
- A run folder beside it, `deep-insight-run-<date>-<time>`. It holds the grid, the quotes, the receipts,
  the report and a log of model calls (timings and token counts, no document text). It also holds
  `copies/`: **a full text copy of every document read**, so quotes can be checked later.
- When Deep Insight runs without its runner, it writes its working files into the folder where you
  started Claude Code: `passes/`, `pasted/`, `miss-check/`, `quotes.json` and `multi-pass-grid.md`.
- Claude Code itself keeps a transcript of your session in `~/.claude/projects/`, for 30 days by default
  ([Claude Code data usage](https://code.claude.com/docs/en/data-usage)). That's Claude Code, not Deep
  Insight.

**Codex on a Mac (experimental).** Use only public or made-up test files. During planning,
the runner sends OpenAI your question, relative filenames (including those of unread files),
reasons for skipping files and opening excerpts from readable files. This happens even if you
never approve the full run. Analysis sends document text and quotes. Your Mac keeps the plan and a run folder with the report, receipts, logs and full
text copies of the documents read. Treat that folder like the originals.

Each model call starts a fresh Codex process with a temporary home and a link to your existing
sign-in file. The runner requests an ephemeral thread with no tools. We checked the tool list in
a local test and saw no tool use in separate live tests. We didn't inspect the live requests or
verify what OpenAI retains. Your main Codex conversation has its own history.

**Gemini Notebook route (optional, Path 2 only).** Gemini Notebook was called NotebookLM until July 2026,
and asking for "using NotebookLM" still works. It runs only when you ask for it by name. It uploads your
documents to a Gemini Notebook notebook in your Google account, keeps that notebook, and saves text copies
in `nlm/` in your working folder.

## Who receives your data

| Who | What they get | When |
|---|---|---|
| **Anthropic** (Claude) | Your documents, questions and results | Paths 1 and 2 |
| **OpenAI** (Codex) | Your question, relative filenames, skip reasons, opening excerpts, document text and results | When you use the Codex plugin |
| **npm registry** | A package download request | When you install the pinned Codex CLI with npm |
| **Public websites** | A plain request for a page, with no sign-in and nothing else sent | Only to check a quote taken from that page |
| **GitHub** | A download request | When you install or update |
| **Google** (Gemini Notebook, formerly NotebookLM) | Your documents and the questions asked of them | Only on the Gemini Notebook route, when you ask for it |
| **Any service you paste a prompt into** | Whatever you paste | Only when you use a prompt Deep Insight wrote for Gemini Notebook, Gemini or ChatGPT |

Deep Insight sends data to no one else.

## Deleting what Deep Insight saved

- **Path 1:** delete the chat in Claude.
- **Path 2:** delete `deep-insight-plan.md` and each `deep-insight-run-…` folder. If you ran without
  the runner, also delete `passes/`, `pasted/`, `miss-check/`, `quotes.json` and `multi-pass-grid.md`
  from the folder where you started Claude Code.
- **Codex:** delete the plan and the run folder you chose, including its copies and reruns. Review the
  chat history in your Codex client. [Removing the plugin](CODEX-INSTALL.md#remove-the-plugin)
  leaves your analysis files in place.
- **Gemini Notebook route:** delete `nlm/` from your working folder, and delete the notebook in Gemini Notebook.
- **Terminal shortcut:** if you installed it, delete `~/.local/bin/deep-insight`.
- **The plugin itself:** remove it in Claude (Path 1) or with Claude Code's plugin commands (Path 2).

Deleting these files doesn't delete what an AI provider already holds. That follows the provider's own
policy, below.

## Each AI provider's policy applies

Your documents are handled under the terms of the AI service you use, with your own account. Whether
they can be used to train models, and how long they're kept, depends on that provider and on whether
you use a personal account or a school or work account. Check the provider's own page:

| Provider | Personal accounts | School and work accounts |
|---|---|---|
| **Anthropic (Claude)** | Training is a setting you choose, under Settings → Privacy. Deleted chats leave Anthropic's systems within 30 days; chats you allow for training can be kept, de-identified, up to 5 years ([training](https://privacy.claude.com/en/articles/10023580-is-my-data-used-for-model-training), [retention](https://privacy.claude.com/en/articles/10023548-how-long-do-you-store-my-data)) | Not used for training by default ([commercial terms](https://privacy.claude.com/en/articles/7996868-is-my-data-used-to-train-anthropic-s-models)) |
| **Google (NotebookLM, now called Gemini Notebook; Gemini)** | Not used for training unless you give feedback ([Gemini Notebook privacy](https://support.google.com/notebooklm/answer/16164461)); for the Gemini app, see [Gemini privacy](https://support.google.com/gemini/answer/13594961) | For Google Workspace and Workspace for Education users, Gemini Notebook content isn't reviewed by people or used for training ([Gemini Notebook privacy](https://support.google.com/notebooklm/answer/16164461)) |
| **OpenAI (ChatGPT)** | Used for training by default; turn off "Improve the model for everyone" ([data controls](https://help.openai.com/en/articles/7730893-data-controls-faq)) | Business, Enterprise and Edu aren't used for training by default ([data controls](https://help.openai.com/en/articles/7730893-data-controls-faq)) |

Checked on 2026-12-07. Providers change these terms; their pages are the authority, not this one.

## Sensitive documents

Keep these out of the [Codex preview](CODEX-INSTALL.md), including private filenames and prompts.

Before you give any AI tool interview transcripts, unpublished research, records about people or
anything confidential:
- **Check your institution's rules.** Many universities allow public material in any AI tool but
  require a licensed tool, signed in through the school's account, for anything non-public. A personal
  Claude account is not a school-licensed tool.
- **Check your research protocol.** If your work involves human subjects, your IRB protocol's data
  terms apply.
- **Use prompt mode for material that must stay in a licensed tool.** Deep Insight can write the prompt
  from your goal and a list of document names, without reading the documents. Run that prompt in the
  licensed tool, so your documents never reach Claude. The trade-off: the automatic quote check doesn't
  run there, so check the quotes yourself.

## Questions

Open an issue at [github.com/petergiordano/deep-insight-plugin/issues](https://github.com/petergiordano/deep-insight-plugin/issues).
