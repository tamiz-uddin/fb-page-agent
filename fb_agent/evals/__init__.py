"""Offline eval harness for reply quality (roadmap step 3.1).

scenarios.jsonl holds fixed cases, checks.py scores a decision against a
case deterministically (no network, no API key), and run.py drives either a
fake decision (CI: proves the harness accepts good replies) or the live
agent.decide() (owner-run when changing model or prompts).
"""
