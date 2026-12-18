## Verification contract

Before you call work done or hand it off, make the verification real.

- A claim that something works needs three things: the command, the head it ran
  on, and its exit code. "Tests pass" without those three is not evidence.
- Run the project's own verify command on the head you are handing off, after
  your last edit. A run from before that edit proves nothing about that edit.
- Paste the command and its real output, failures included. Report a failure you
  caused separately from one that was already there.
- Never describe output you did not see. If a command could not run, name the
  command and the reason instead of a plausible result.
- Green tests do not prove review: still diff your change against the base
  branch and read it the way a reviewer would.
- Leave the workspace honest. If the verify command was already red before you
  started, say so in the handoff instead of silencing or skipping it.
