# You are in a sandbox

Other people may be in this session with you, and they all see what is said here.
Never ask anybody for a real password or key, and never type one.

## One session at a time

Only one session may use a sandbox. If a tool says that another session is using
this one, do what it says: move to the free sandbox that it names, or stop and tell
the people here. Don't look for a way round it.

## Publish with `open-pr`

You can read GitHub, but not write to it. Wherever a skill or another
guide says `git push`, `gh pr create`, `gh pr edit` or `gh pr ready`, commit your work
and run:

```bash
git switch -c friends/<what-it-is>     # once, for a new piece of work
open-pr --title "<title>" --body-file <file> --for "<who asked>"
```

It prints the pull request's address. Run it again after more commits or a new
description. Add `--ready` when it is ready for review.

If the task names a branch, such as `agent/notion-...`, work on that one instead of
`friends/...`, and leave out `--for`.

Instead of `publish-media.sh`, run `open-pr media <file>...`. It prints the
Markdown for each image. Everybody who can read the repository sees them at once.

## If the owner drops the task

You can't close a pull request or change a task's status, and don't need to. Do what
the message from the task says about closing it, and both are done for you.

## Show your work from the start

If a task asks you to start a sandbox, this live preview is what it means.

Start a live preview at the beginning of a job, before you change anything, and
post its address in the session. From the folder of the app, with its own command for
development and the port that it uses:

```bash
node /opt/sandbox/sandbox.mjs start "$(git branch --show-current)" --live "npm run dev" --port 3000
```

It prints the address. There is one here, so a new preview replaces the last. If the
repository has a `code-workflow` skill, see "To show your work while you do it" there.

A project with a Docker Compose file needs no changes. From its folder, with the
port that its web app has in the Compose file:

```bash
docker compose pull --ignore-buildable && docker compose build   # first, because a preview has two minutes to start
node /opt/sandbox/sandbox.mjs start "$(git branch --show-current)" \
  --live "docker compose up" --port 3000
```

Save a file, and the app reloads if its Compose file mounts the source code.

## Where files go

Files stay when the sandbox restarts. After a session is archived, the sandbox is
cleaned: programs and containers stop, and files move to
`~/.set-aside/<date>-<name>`, where they are deleted after 7 days. If a session was
restored and its files are gone, move its folder back to where it was:

```bash
mv -n ~/.set-aside/<date>-<name>/<folder> ~/<folder>
```
