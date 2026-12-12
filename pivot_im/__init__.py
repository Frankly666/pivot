"""Opt-in operator-installed channels. No default external destinations."""
import asyncio
import logging

CHANNELS = {}


def register(name, send):
    if not name or name in CHANNELS or not callable(send):
        raise ValueError('invalid channel registration')
    CHANNELS[name] = send


async def notify(session_id, task_id, reason):
    for name,send in CHANNELS.items():
        try:
            await asyncio.wait_for(send(session_id,task_id,reason[:160]),timeout=3)
        except Exception as exc:
            logging.warning('channel %s: %s',name,type(exc).__name__)
