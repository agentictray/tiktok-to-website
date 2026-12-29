# What we know, and how sure we are

Checked on 28 December 2026. These things change, so say the date when you repeat them.

## TikTok tells AI to stay out: certain
[TikTok's robots.txt](https://www.tiktok.com/robots.txt) lists 25 bots, among them OAI-SearchBot and ChatGPT-User (ChatGPT), Claude-SearchBot and Claude-User, PerplexityBot and Perplexity-User. Under the list: `Disallow: /`, the whole site. Googlebot isn't on it. `check` reads the file again every time.

Limit: robots.txt is a request, not a lock. [OpenAI says](https://developers.openai.com/api/docs/bots) its rules may not apply when a person asks ChatGPT to open a page. So say "told to stay out", not "can't".

## Instagram does it too, LinkedIn in part: certain
Read on 28 December 2026. Instagram's robots.txt lets named search engines like Google in and tells everyone else to stay out, ChatGPT and Claude included. LinkedIn lets ChatGPT's and Claude's search bots read posts, but not the bots that open a page for a person. YouTube lets all of them open video pages.

## TikTok doesn't want tools pulling videos: certain
[TikTok's US terms](https://www.tiktok.com/legal/page/us/terms-of-service/en) forbid people to "scrape, crawl, export or otherwise extract any data or content in any form, for any purpose, from the Platform using any automated system or software" without written approval. That's why this skill works from the person's own files.

## A page that says no to OAI-SearchBot isn't shown in ChatGPT search: certain
[OpenAI's docs](https://developers.openai.com/api/docs/bots). The reverse isn't a promise. Being allowed in doesn't mean being quoted.

## YouTube feeds Google's AI, not ChatGPT: likely, small tests
[One vendor's test](https://geotoolbox.ai/blog/youtube-videos-ai-search) on 26 November 2026 gave each assistant the address of 8 small videos. Of 8 facts that were only said out loud, Google AI Mode got 8, Perplexity 1, ChatGPT 0. In 100 US questions, Google's AI Overviews used YouTube in 81 of the 97 answers that had sources, ChatGPT in 2 of 99.

Limit: 8 videos and 100 questions, by a company that sells AI visibility tools. YouTube's own [robots.txt](https://www.youtube.com/robots.txt) lets AI bots open the video page but not `/api/`, where the subtitles are. That's why the script puts the words in the description too.

## Text has to be there before JavaScript runs: likely
In [a decoy test](https://www.advancedwebranking.com/blog/what-ai-search-crawlers-read), ChatGPT, Claude, Gemini, Perplexity and Meta AI all reported the number in the page's HTML and not the one JavaScript loaded later. `verify` checks for this.

## Answer first: likely
In [15.7 million citations](https://searchengineland.com/what-15-7-million-ai-mode-citations-reveal-about-getting-quoted-by-google-483393) from Google's AI Mode, about 80% of the quoted passages gave the answer in their first sentence. Limit: a sponsored article by a vendor. It shows what gets quoted, not why.

## Not proven, so not in this skill
- **Structured data to get cited.** [1,885 pages that added it](https://ahrefs.com/blog/schema-ai-citations/) saw no real change.
- **llms.txt.** [97% of the files](https://ahrefs.com/blog/llmstxt-study/) got no requests in May 2026.
- **That these pages will get someone quoted.** We haven't measured it yet.
