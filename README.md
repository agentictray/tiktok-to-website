# tiktok-to-website

**Turns the TikToks you already made into pages for your website, so ChatGPT can read them.**

![Three kitchen videos become one page: how much does a kitchen remodel cost in Austin? Small kitchen $18,000, big kitchen $32,000](assets/tiktok-to-website.jpg)

## Install

Paste this to your AI agent:

```
Install the skill from https://github.com/agentictray/tiktok-to-website and run it on the videos in my-videos
```

Or in your terminal:

```bash
npx skills add agentictray/tiktok-to-website
```

Free. Works in Claude Code, Codex and Cursor.

## What you get

- One page for each question you answered on camera, ready to publish.
- A title and description to put the same video on YouTube.
- A caption people can find in search, and a LinkedIn post.
- A warning when you said two different prices in two videos.
- What to film next: the questions you mention and never answer.

## Ask it

- `Run tiktok-to-website on my-videos`
- `New video: my-videos/deck-cost.mp4`
- `Can ChatGPT read my TikToks and my website?`
- `Did I say two different prices in my videos?`

## Good to know

- [TikTok keeps ChatGPT, Claude and Perplexity out](https://www.tiktok.com/robots.txt). Your own site doesn't have to.
- It needs your video files, not links. Take them from your camera roll, CapCut or Drive.
- Your videos stay on your computer. The first run downloads about 850 MB to write down what you say.
- It only writes numbers you said or gave it. It never posts anything.
- Nobody can promise that ChatGPT will quote your page.

[See a full run](examples/kitchen-remodeler). [What we know so far](skills/tiktok-to-website/references/evidence.md).

MIT license. Made by [Traiano](https://github.com/agentictray).
