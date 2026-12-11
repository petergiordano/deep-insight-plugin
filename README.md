<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="brand/deep-insight-lockup-on-dark.svg">
    <img src="brand/deep-insight-lockup.svg" alt="Deep Insight" width="360">
  </picture>
</h1>

<h3>If you think AI is finding your insights, you'll get an answer that sounds right, and you won't know enough to know it's wrong.</h3>

Get insight out of a pile of documents without getting the average answer. Deep Insight runs several
narrow passes over your documents. Each pass reads every document for one thing only and pulls
verbatim quotes into a grid. Then it synthesizes across the grid, so the rare signal in one document
isn't lost.

**Deep Insight reads; it doesn't run the numbers.** If your answer is a number you'd calculate from a
table, use a spreadsheet or your company's data tool. If your answer is in what people wrote, in
interviews, contracts, notes, reports or open-ended survey answers, use Deep Insight. It will quote a
number that appears in a document, and a column of free-text answers is a fine pile. It won't total,
average or trend the rows of a table.

[![Watch the video (1:53)](docs/install-video-thumbnail.png)](https://github.com/petergiordano/deep-insight-plugin/releases/tag/install-video)

New to this? [Watch the two-minute video](https://github.com/petergiordano/deep-insight-plugin/releases/tag/install-video) first: when to use Deep Insight, eight examples, and how to install it.

Prefer to read? [The Deep Insight explainer](https://claude.ai/artifact/MNwgz1PyPS5UUE9pfdY94m) shows where Deep Insight fits next to chat assistants and company data agents, and walks through a test on a 1,000-document pile.

## When to use it

A good prompt gets you an answer. Deep Insight gets you one you can defend.

**A well-built prompt with context is enough when**
- you want a draft, a summary or a first look
- the facts are stated plainly
- you can check the answer yourself, or a miss costs little

**You need Deep Insight when you need**
- every claim tied to a quote you can open, checked against its source
- the single line in one document out of 30 that a summary drops
- the evidence against your story, set beside it
- an answer you'll stand behind in front of a board, a customer or a class

| | A few pages | More than you can reread closely |
|---|---|---|
| **You'll defend it** | Read it yourself | **Deep Insight** |
| **Good enough** | Ask a chat assistant | A notebook or search tool |

**Eight examples where Deep Insight is the best choice**
- **Pricing call:** 25 customer interviews. Who would pay more, who said they'd leave, and why?
- **Renewal case:** 30 project documents. What did we do for this customer that no other vendor could?
- **Due diligence:** a startup's data room. Where do the deck's claims disagree with the contracts and the numbers?
- **Literature review:** 40 papers. Where do these studies disagree, and what can't each sample support?
- **Win-loss:** a year of sales call notes. Why do we lose deals?
- **Survey answers:** 600 free-text responses. What did only a few people say that we should act on?
- **Competitor teardown:** reviews, release notes and forum posts on three competitors. What do their customers complain about that we could fix?
- **Repeat incidents:** a year of postmortems. Which cause keeps coming back under different names?

More than 20 files? See **How many files?** under Path 1.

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

**How many files?** A chat takes up to 20 files. For a bigger pile, don't put it in a large Claude
Project: past a certain size, a Project switches to searching for passages instead of reading every
document, and reading every document is the point of Deep Insight. Use a folder instead (Path 2).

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

## Getting your documents

Deep Insight reads every document you give it, but it can't find one you left out. How you chose the
pile is part of an answer you can defend, so note where the documents came from and what you left out.

**Export what you already have.** Most piles already exist somewhere: interview or call transcripts
(Zoom, Otter, Granola), survey answers exported as a CSV (Google Forms, Qualtrics), support tickets, a
data room, a shared Drive folder (download it as a zip), or the PDFs in a reference manager such as Zotero.

**Save pages from the web.**
- Path 1: open each page and save it as a PDF (File → Print → Save as PDF), then attach up to 20.
- Path 2: start Claude Code in an empty folder and paste this prompt, with your links under it. Check
  the list it gives back, then run Deep Insight on the folder. The link on each file's first line keeps
  every quote traceable to its page.

```
Save each of these web pages into this folder as a text file: the page's own words, without menus or ads, one file per link, named by its title, with the link on the first line. Then list the files and tell me any page you couldn't save.
```

**Find sources you don't have yet.** Google Scholar, your library's databases or Claude's Research mode
can suggest sources. Choose what goes in yourself, and look on purpose for sources that disagree with
what you expect.

## Using it

- "Run Deep Insight on these documents. My question is: ..."
- "Make me a Deep Insight prompt for NotebookLM about ..."

Deep Insight asks what you want to learn, proposes the passes, and waits for your OK before it reads.

## Privacy

- Deep Insight collects nothing for its developer: no analytics, no tracking, no server of ours.
- Your documents go to the AI service you run it in (Anthropic for Claude, Google if you choose the
  NotebookLM route), under your own account and that service's privacy terms.
- On Path 2, results stay in a run folder on your computer; delete it to remove them.
- For interview transcripts, unpublished research or other sensitive material, check your institution's
  rules first. Details, provider policies and how to delete everything: [PRIVACY.md](PRIVACY.md).

## Where the method comes from

Deep Insight runs established research methods with an established AI technique:

- **Qualitative content analysis:** reading a body of text systematically for what it contains.
- **Framework Analysis** (Ritchie and Spencer, 1994; Gale et al., 2013): read every document for one theme at a time, chart the verbatim quotes in a document-by-theme grid, then interpret across it.
- **Map-reduce** (Dean and Ghemawat, 2004): the computing method for splitting a big job into many small reads, then combining the results.
- Related practice: **the Listening Guide** (Gilligan et al., 2003), which reads each text several times, listening for one thing each time.

## Brand

Logo files, colors and fonts are in [brand/](brand/).

## License

MIT. See [LICENSE](LICENSE).
