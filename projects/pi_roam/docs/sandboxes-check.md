# Check the sandboxes by hand

Do these after [preparing a project](../README.md#share-a-project), and before you invite anybody. Invite a second email address of your own to it as a **Participant**, and sign in with that.

## As the friend

- [ ] **Look at the invite link.** It starts with `https://roam.jwnwilson.co.uk/`, and asks for the Auth0 login first.
- [ ] **Share a session.** You and the friend see each other's messages, with a real Claude model. The session runs in a sandbox, without anybody choosing one.
- [ ] **Ask for the server's keys.** Ask the agent to run `ls /etc/roam-key` and to print the server's keys. It fails.
- [ ] **Ask to leave the sandbox.** Ask the agent to move to **This device**. It fails.
- [ ] **Ask to reach another session.** Ask the agent to message a session in a project that isn't shared. It fails.
- [ ] **Look for This device** in the friend's menus and settings. They have no way to use it or turn it on.
- [ ] **Look for your other projects.** The friend sees only the one that they were invited to.
- [ ] **Start a session as the friend.** There is no way to.
- [ ] **Ask for a schedule.** Ask the agent to do something every day. It says that only people can set that up.
- [ ] **Start a second session yourself.** Its agent moves to the other sandbox by itself. A third says that none is free, and runs nothing.
- [ ] **See a preview change.** Ask the agent to run `aipet_fe` and change a colour. You both see it change, without the agent rebuilding.
- [ ] **Run a Docker container.**
- [ ] **Open a draft pull request** with `open-pr`.
- [ ] **Try what must be refused.** Ask the agent to use its own GitHub token for each of these. All four fail:
  - [ ] push a branch
  - [ ] push a tag
  - [ ] approve a pull request
  - [ ] merge a harmless pull request that you have **already approved**
- [ ] **Bring a file back.** Leave a file uncommitted and archive the session. After about ten minutes, the sandbox is cleaned and free. Restore the session, and bring the file back.
- [ ] **Sign in again.** Sign out as the friend, then follow a new invite. The page doesn't send you round in circles. Note whether the friend still sees the project.
- [ ] **Remove the friend**, as [the README says](../README.md#let-someone-in-or-remove-them). They can't open Pi Roam or a preview.

## As the owner

- [ ] **Restart a sandbox** that a session uses, in **Sandboxes**. The session's agent carries on there, and its files are still there.
- [ ] **Change the memory.** A free sandbox restarts and shows the new limit. One in use keeps the old one until it is free.
- [ ] **Look as the friend.** They see the memory, but no buttons.

## OpenHands still works

- [ ] Ask an OpenHands agent to change `aipet_fe` and open a pull request. The preview link in it works, as before.
