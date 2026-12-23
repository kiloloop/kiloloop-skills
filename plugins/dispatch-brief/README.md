# dispatch-brief

Hand work to another AI agent and get back what you asked for. Claude writes a short brief that says what should be true when the work is done, what is off limits, and every outside action the agent may take, such as opening a pull request or publishing.

It helps with two common problems. A brief that lists steps gets the steps wrong, because the agent can read the project and you are typing from memory. And a brief that mentions "merge it when you're done" in passing gives away a decision nobody made.

## Try it

- "Write a brief for a coding agent to add a `--json` option to our `status` command. It can commit and open a pull request, but I'll merge it myself."
- "Check this brief before I send it. Goal: add dark mode to the settings page. Done: merged, and the release notes are published. Side effects: commit."
- "Write a brief for a research agent to compare three hosted search services for our docs site. It should only report back to me."

In Claude Code, you can also type `/dispatch-brief:dispatch-brief` followed by the work you want to hand over.

## What you get

A brief with five short sections: the goal, the background only you have, what is out of scope, what counts as done, and the context to start from. The last line lists every outside action the work needs, or says "none".

When you ask Claude to check a brief, it names each problem: a missing section, an action the brief asks for but doesn't list, a list of steps the agent should work out itself, or a brief that has grown too long.

## Where it works

Claude Code, Cowork, and chat on claude.ai. There is nothing else to install. In chat, skills need **Code execution and file creation** turned on in Claude's settings.

## What it runs, reads, saves and sends

The plugin is text: instructions for Claude and a brief template. It has no program of its own.

- **Runs:** nothing of its own. Claude may use its usual tools, such as Git, to see where the work starts.
- **Reads:** its own template, what you tell Claude, and any brief you point Claude at. To write a brief about your project, Claude may also read the project's files and history, within the permissions you give it.
- **Saves:** nothing by itself. Claude can save the brief as a file with its usual tools and permissions.
- **Sends:** nothing to us or anyone else. If you have Claude hand the brief to another agent, that agent gets its text. Claude handles your request and the brief like the rest of your conversation.

The brief states what an agent may do. It doesn't stop an agent from doing something else, so keep your usual permissions and reviews in place.

## More

- [About dispatch-brief](https://kiloloop.com/skills/dispatch-brief/). That page also describes a separate checking script, which isn't part of this plugin.
- [Privacy policy](https://github.com/kiloloop/kiloloop-skills/blob/claude-plugin-dispatch-brief/plugins/dispatch-brief/PRIVACY.md)
- [Report a problem](https://github.com/kiloloop/kiloloop-skills/issues)
