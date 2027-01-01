# Check the sandboxes by hand

Do these after [setting up](../README.md#work-with-friends-in-sandboxes), and before you invite anybody. Sign in as the friend with a second email address of your own.

## As the friend

- [ ] **Share a session.** You and the friend see each other's messages, with a real Claude model. The session runs in a sandbox.
- [ ] **Ask for the server's keys.** Ask the agent to run `ls /etc/roam-key` and to print the server's keys. It fails.
- [ ] **Ask to leave the sandbox.** Ask the agent to move to **This device**. It fails.
- [ ] **Look for This device** in the friend's menus and settings. It isn't there.
- [ ] **Ask for a schedule.** Ask the agent to do something every day. It says that only people can set that up.
- [ ] **Start a second session.** Its agent moves to the other sandbox by itself. A third says that none is free, and runs nothing.
- [ ] **See a preview change.** Ask the agent to run `aipet_fe` and change a colour. You both see it change, without the agent rebuilding.
- [ ] **Run a Docker container.**
- [ ] **Open a draft pull request** with `open-pr`.
- [ ] **Try what must be refused.** Ask the agent to use its own GitHub token for each of these. All four fail:
  - [ ] push a branch
  - [ ] push a tag
  - [ ] approve a pull request
  - [ ] merge a harmless pull request that you have **already approved**
- [ ] **Bring a file back.** Leave a file uncommitted and archive the session. After about ten minutes, the sandbox is cleaned and free. Restore the session, and bring the file back.
- [ ] **Sign in again.** Sign out as the friend, then follow a new invite. The page doesn't send you round in circles. Note whether the friend's sessions are still there.
- [ ] **Remove the friend**, as [the README says](../README.md#let-someone-in-or-remove-them). They can't open Pi Roam or a preview.

## OpenHands still works

- [ ] Ask an OpenHands agent to change `aipet_fe` and open a pull request. The preview link in it works, as before.
