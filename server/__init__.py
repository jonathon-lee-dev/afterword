"""The processing server: laptops send it a recorded meeting and get the transcript back.

It runs the same pipeline the laptop runs (python -m app.pipeline), in the same child process with the
network blocked, and keeps nothing once the laptop has its transcript. See docs/server-design.md and
server/README.md.
"""
