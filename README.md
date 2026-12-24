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

Using Claude? [Watch the two-minute video](https://github.com/petergiordano/deep-insight-plugin/releases/tag/install-video) first: when to use Deep Insight, eight examples, and how to install it.

Prefer to read? [The Deep Insight explainer](https://claude.ai/artifact/MNwgz1PyPS5UUE9pfdY94m) shows where Deep Insight fits next to chat assistants and company data agents, and walks through a test on a 1,000-document pile.

**Using Codex on a Mac?** [Set up the experimental Codex plugin](CODEX-INSTALL.md) once.
Then type `$deep-insight` in a new chat. Use only public or fictional questions, filenames and documents.

## Start with a rough question

> `$deep-insight` I have seven years of fictional governors’ speeches. I want to see how their rhetoric relates to a democracy index.

Deep Insight asks one question before looking at your files. You can choose a broad scan or name a topic.
Answer “Elections” and the question might become “How did the governors’ election rhetoric vary with the democracy index over those seven years?”

If you already have a precise question, Deep Insight keeps your wording. Review the proposed readings
before approving the full run. You get a standalone report, a table showing what each document contributed,
and links back to the exact passages. The report flags conflicting evidence and gaps.

In Claude, ask for Deep Insight by name. In Codex, use the explicit `$deep-insight` command.
Plain prose can lead Codex to inspect a folder before it asks you a question.

## When to use it

Deep Insight shows you the quote behind every claim.

**A well-built prompt with context is enough when**
- you want a draft, a summary or a first look
- the facts are stated plainly
- you can check the answer yourself, or a miss costs little

**You need Deep Insight when you need**
- every quote checked word for word against its source, and every inference marked as one
- the single line in one document out of 300 that a summary drops
- the evidence against your story, set beside it
- an answer you'll stand behind in front of a board, a customer or a class

| | A few pages | More than you can reread closely |
|---|---|---|
| **You'll defend it** | Read it yourself | **Deep Insight** |
| **Good enough** | Ask a chat assistant | A notebook or search tool |

**Eight examples where Deep Insight is the best choice**
- **Pricing decision:** 1,000+ customer interviews. Who would pay more, who said they'd leave, and why?
- **Renewal case:** 300+ project documents. What did we do for this customer that no other vendor could?
- **Due diligence:** a startup's data room with thousands of documents. Where do the deck's claims disagree with the contracts and the numbers?
- **Literature review:** 400 papers. Where do these studies disagree, and what can't each sample support?
- **Win-loss:** a year of sales call notes. Why do we lose deals?
- **Survey answers:** 600 free-text responses. What did only a few people say that we should act on?
- **Competitor teardown:** reviews, release notes and forum posts on three competitors. What do their customers complain about that we could fix?
- **Repeat incidents:** a year of postmortems. Which cause keeps coming back under different names?

Most of these piles are far bigger than the 20 files a Path 1 chat takes, so run them on Path 2. To
learn how Deep Insight works first, try Path 1 on 20 of your files. Treat that as practice: 20 files can't tell
you what the rest say. For hundreds of long documents or more, read
[Choosing a route for a very large pile](#choosing-a-route-for-a-very-large-pile) before you start.

Claude offers two ways to get it. Path 1 needs no Terminal and suits a pile of up to 20 files. Path 2
reads a whole folder on a Mac, for anything bigger.

## Path 1: upload the skill (any computer)

Works in claude.ai on the web and in the Claude app on Mac or Windows. No Terminal needed.

**Check your plan first.** Skills work on every Claude plan, Free included, as long as code execution
is on. Uploading your own skill and running its quote-checking script both use Claude's code execution,
which runs in a sandbox in the cloud. On a Team plan, skills are on by default. On an Enterprise account
(including many school accounts), an owner has to turn on skills and code execution first. Not sure
which plan you're on? Open **Settings**, then **Billing**.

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
use in Gemini Notebook (formerly NotebookLM), Gemini or ChatGPT. To run it over a whole folder on your computer, use Path 2.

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

**macOS privacy prompts.** If macOS asks whether the app you run Claude Code in (Terminal, Ghostty
or another) can access files in your Documents, Desktop or Downloads folder, choose **Allow** for
the folder you want read, or Deep Insight can't open it.

If you already chose **Don't Allow**, turn that app on in **System Settings**, then **Privacy &
Security**, then **Files & Folders**, and try again.

**File types on Path 2:** the runner reads text (`.txt`), Markdown (`.md`), web pages (`.html`) and
PDFs. It skips every other type and marks it NOT READ, so save Word files, CSV exports and transcript
files (`.vtt`) as PDF or text first.

**PDFs on Path 2** need Poppler (`brew install poppler`). Without it, PDFs are skipped and marked
NOT READ. The install prompt asks you about it.

### Choosing a route for a very large pile

**Start with the default full read.** Claude reads every document in every pass, so the total amount of
text matters more than the number of files. The largest pile we've measured was 1,000 short documents,
about 830 KB of text in all, and Claude read every one. Hundreds of interviews, reports or papers can hold
far more text than that.

**Try a sample first.** Run 20 to 50 typical documents and check how much of your Claude plan that used.
Then pick a route for the whole pile:

- **Your plan can cover it:** stay with the full read. It's the more thorough route.
- **It would use too much of your plan:** use Gemini Notebook, below, or split the pile and run the parts
  separately. Each part gets its own report, so compare the reports yourself.

### Optional: Gemini Notebook for the bulk reading

With this route Gemini Notebook does the bulk reading on Google's side, and Claude checks every quote it
returns. The cost: Gemini Notebook looks up passages instead of reading every page, so a "nothing found" is
less certain. We've tested this route only on small piles, so check a sample of its results before you rely
on them.

It needs Path 2, [uv](https://docs.astral.sh/uv/) (`brew install uv`), and the unofficial `nlm` tool,
which signs in to your Google account:

```
uv tool install notebooklm-mcp-cli
nlm login
```

Then ask for it by name: "Run Deep Insight on this folder **using Gemini Notebook** (or NotebookLM)."
It never switches on its own.

## Getting your documents

Deep Insight reads every document you give it, but it can't find one you left out. How you chose the
pile is part of an answer you can defend, so note where the documents came from and what you left out.

**Export what you already have.** Most piles already exist somewhere: interview or call transcripts
(Zoom, Otter, Granola), survey answers exported from Google Forms or Qualtrics, support tickets, a
data room, a shared Drive folder (download it as a zip), or the PDFs in a reference manager such as Zotero.
On Path 2, the runner reads only text, Markdown, web pages and PDFs, so save Word documents, CSV
exports and `.vtt` transcripts as PDF or text first. On either path, the quote-checking script can't find
quotes inside a Word file, so a PDF or text copy is the one whose quotes get checked.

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
- "Make me a Deep Insight prompt for Gemini Notebook (or NotebookLM) about ..."

Edit the question and proposed passes in the plan before approving the full run.

Planning can send filenames and excerpts to your provider before you approve the run.
For the Codex preview, keep your question, filenames and documents public or made up.

## Privacy

- Deep Insight collects nothing for its developer: no analytics, no tracking, no server of ours.
- Your documents go to the AI service you use (Anthropic for Claude, OpenAI for Codex, Google for the
  Gemini Notebook route), under your own account and that service's privacy terms.
- Path 2 and Codex save local copies in the run folder. Deleting it removes those copies only.
- For interview transcripts, unpublished research or other sensitive material, check your institution's
  rules first. Details, provider policies and how to delete everything: [PRIVACY.md](PRIVACY.md).

## Where the method comes from

Deep Insight adapts established research methods and an established computing method:

- **Qualitative content analysis** (Hsieh and Shannon, 2005): reading a body of text systematically for what it contains.
- **Framework Analysis**, also called the Framework Method (Ritchie and Spencer, 1994; Gale et al., 2013): chart the data in a document-by-theme grid, then interpret across it. Deep Insight adapts it: one pass per theme, and verbatim quotes in place of summaries.
- **Map-reduce** (Dean and Ghemawat, 2004): the computing method for splitting a big job into many small reads, then combining the results.
- Related practice: **the Listening Guide** (Gilligan et al., 2003), which reads each text several times, listening for one thing each time.

**References**
- Dean, J., & Ghemawat, S. (2004). MapReduce: Simplified data processing on large clusters. *OSDI '04*, 137–150. [research.google](https://research.google/pubs/mapreduce-simplified-data-processing-on-large-clusters/)
- Gale, N. K., Heath, G., Cameron, E., Rashid, S., & Redwood, S. (2013). Using the framework method for the analysis of qualitative data in multi-disciplinary health research. *BMC Medical Research Methodology*, 13, 117. [doi:10.1186/1471-2288-13-117](https://doi.org/10.1186/1471-2288-13-117)
- Gilligan, C., Spencer, R., Weinberg, M. K., & Bertsch, T. (2003). On the Listening Guide: A voice-centered relational method. In P. M. Camic, J. E. Rhodes & L. Yardley (Eds.), *Qualitative research in psychology: Expanding perspectives in methodology and design* (pp. 157–172). American Psychological Association. [doi:10.1037/10595-009](https://doi.org/10.1037/10595-009)
- Hsieh, H.-F., & Shannon, S. E. (2005). Three approaches to qualitative content analysis. *Qualitative Health Research*, 15(9), 1277–1288. [doi:10.1177/1049732305276687](https://doi.org/10.1177/1049732305276687)
- Ritchie, J., & Spencer, L. (1994). Qualitative data analysis for applied policy research. In A. Bryman & R. G. Burgess (Eds.), *Analyzing qualitative data* (pp. 173–194). Routledge.

## Brand

Logo files, colors and fonts are in [brand/](brand/).

## License

MIT. See [LICENSE](LICENSE).
