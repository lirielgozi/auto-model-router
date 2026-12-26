<p align="center">
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/auto-model-router-dark.webp"><img src="docs/images/auto-model-router-light.webp" alt="Get more out of your Claude subscription. Argus checks, on Haiku: do the tests pass, is the build done. Atlas does, on Sonnet: fix the menu, push the branch." width="100%"></picture>
</p>

<h1 align="center">Auto Model Router</h1>

<p align="center"><b>Get more out of your Claude subscription.</b><br>
Two agents on cheaper models do the long work. Your best model keeps the thinking.</p>

<p align="center">
  <a href="#install"><img alt="Claude Code plugin" src="https://img.shields.io/badge/Claude%20Code-plugin-6442c9"></a>
  <a href="#works-with"><img alt="Works on Windows and Linux" src="https://img.shields.io/badge/Works%20on-Windows%20%7C%20Linux-0b7285"></a>
  <a href="LICENSE"><img alt="Licence: MIT" src="https://img.shields.io/badge/Licence-MIT-0f7a4d"></a>
</p>

Every step in a conversation sends the whole conversation again, so one long log is paid for again and again. Here
the log stays with an agent, and you get a short answer.

**Why it works:** Claude Code's own
[cost guide](https://code.claude.com/docs/en/costs#delegate-verbose-operations-to-subagents) recommends handing tests
and logs to agents, and a smaller model to spend less on them. This plugin does it for you.

## Install

Inside [Claude Code](https://code.claude.com/docs/en/overview), type these two lines, one at a time:

```text
/plugin marketplace add lirielgozi/auto-model-router
/plugin install auto-model-router@auto-model-router
```

Start a new session and work as you always do. Claude picks the agent by itself.

On Claude Code 2.1.337 or later, one line is enough: `/plugin install lirielgozi/auto-model-router`

## Meet the agents

| | `argus` checks | `atlas` does |
|---|---|---|
| **Model** | Haiku | Sonnet |
| **Good at** | Lookups, searches, logs, builds and tests, waiting for something to finish | Code changes, research, work in the browser, commits and pull requests |
| **You say** | “Do the tests pass?” | “Ship it” |
| **You get** | Pass, or only the lines that failed | Your work committed, pushed, checked and merged. It stops at the first failure |

Your main conversation plans, decides and talks to you.

A safety guard stops both agents from deleting things and force pushing, and stops `argus` from changing your files.

## Strict mode

Want it firmer? Strict mode blocks builds, long logs and pushes in the main conversation and names the agent to use.
It is off until you turn it on:

```text
/plugin configure auto-model-router@auto-model-router
```

[Read how it works, every setting and the limits](docs/how-it-works.md)

## Works with

Claude Code on Windows and Linux. The hooks need Python 3.9 or later, and there are no packages to install.

Works well with [AI Builder Toolkit](https://github.com/lirielgozi/ai-builder-toolkit).

## Licence

[MIT](LICENSE). You can use, change and share it, also at work. Keep the licence text with it.
