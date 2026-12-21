"""The live session behind the workspace: a chat with the agent on an application that stays open.

One session is one process (session.py). It has one mini MES and one browser page and carries
out many turns: chat messages and tests. The dashboard writes commands into the session's folder
and the page reads the events the session writes there (docs/plans/live-agent-workspace-design.md).
"""
