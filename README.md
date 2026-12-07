<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="brand/deep-insight-lockup-on-dark.svg">
    <img src="brand/deep-insight-lockup.svg" alt="Deep Insight" width="360">
  </picture>
</h1>

Get insight out of a pile of documents without getting the average answer. Deep Insight runs several
narrow passes over your documents. Each pass reads every document for one thing only and pulls
verbatim quotes into a grid. Then it synthesizes across the grid, so the rare signal in one document
isn't lost.

> If you think AI is finding your insights, you'll get an answer that sounds right, and you won't know enough to know it's wrong.

[![Watch the install video (1:39)](docs/install-video-thumbnail.png)](https://github.com/petergiordano/deep-insight-plugin/releases/tag/install-video)

New to this? [Watch the 99-second install video](https://github.com/petergiordano/deep-insight-plugin/releases/tag/install-video) first.

There are two ways to get it. Most people want Path 1.

## Path 1: upload the skill (any computer)

Works in claude.ai on the web and in the Claude app on Mac or Windows. No Terminal needed.

**Check your plan first.** You need a paid Claude plan: **Pro or Max**. Uploading your own skill and
running its quote-checking script both use Claude's code execution, which runs in a sandbox in the
cloud, and paid plans have it. On the Free plan the upload option may not appear. On a Team or
Enterprise account (including many school accounts), an admin has to allow skills first. Not sure which
plan you're on? Open **Settings**, then **Billing**.

1. Download [deep-insight.zip](https://github.com/petergiordano/deep-insight-plugin/raw/main/deep-insight.zip).
   Don't unzip it. Chrome keeps the zip whole. On a Mac, Safari may unzip it into a `deep-insight`
   folder: right-click that folder and choose **Compress "deep-insight"** to get the zip back.
2. In Claude, open **Settings**, then **Capabilities**, and check that **Create and edit files** is on
   (older screens call it **Code execution and file creation**). It's on by default on personal plans.
3. In the left sidebar, open **Plugins** and choose to upload. The page is called **Upload a plugin**.
4. Pick `deep-insight.zip`. The preview shows the name **deep-insight** and its description. Click **Upload**.
5. When the page shows **Added**, click **Try in chat**. Attach a few documents and type:
   `Run Deep Insight on these documents.` Claude should say it's using the Deep Insight skill.

If your account shows **Customize**, then **Skills** instead of **Plugins**, use that route: **+**, then
**Create skill**, then **Upload a skill**, and pick the same zip.

In a chat, Deep Insight runs its passes over files you attach, or writes a paste-ready prompt you can
use in NotebookLM, Gemini or ChatGPT. To run it over a whole folder on your computer, use Path 2.

## Path 2: Claude Code on a Mac (optional)

For people who already use Claude Code in Terminal on a Mac. It adds a runner that works through a
local folder of documents. Windows isn't supported on this path yet; use Path 1.

Start Claude Code in a new empty folder (`mkdir -p ~/di-try && cd ~/di-try && claude`), then paste this
prompt. It installs Deep Insight, asks before installing anything else, and tells you what's left.
Paste it again later to update.

```
Set up Deep Insight for me. Download https://raw.githubusercontent.com/petergiordano/deep-insight-plugin/main/INSTALL-FOR-AI.md with curl and follow it exactly. Use that download, not any copy already on this computer. Ask me before installing anything outside Claude Code, never type a password for me, and tell me plainly what worked and what's left.
```

Don't have Claude Code yet? See [Claude Code's setup page](https://docs.claude.com/en/docs/claude-code/setup).
The steps your AI follows are in [INSTALL-FOR-AI.md](INSTALL-FOR-AI.md).

**PDFs on Path 2** need Poppler (`brew install poppler`). Without it, PDFs are skipped and marked
NOT READ. The install prompt asks you about it.

### Optional: NotebookLM for very large piles

Skip this unless you're running Deep Insight on a very large pile, such as several hundred long
documents, where a full read would use up too much of your Claude plan. With this route NotebookLM does
the bulk reading on Google's side, and Claude checks every quote it returns. The cost: NotebookLM looks
up passages instead of reading every page, so a "nothing found" is less certain. Below that size, the
default full read is better.

It needs Path 2, [uv](https://docs.astral.sh/uv/) (`brew install uv`), and the unofficial `nlm` tool,
which signs in to your Google account:

```
uv tool install notebooklm-mcp-cli
nlm login
```

Then ask for it by name: "Run Deep Insight on this folder **using NotebookLM**." It never switches on
its own.

## Using it

- "Run Deep Insight on these documents. My question is: ..."
- "Make me a Deep Insight prompt for NotebookLM about ..."

Deep Insight asks what you want to learn, proposes the passes, and waits for your OK before it reads.

## Brand

Logo files, colors and fonts are in [brand/](brand/).

## License

MIT. See [LICENSE](LICENSE).
