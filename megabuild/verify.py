"""Native Minecraft block predicates compare omitted default properties correctly."""

import time


def _matches(connection, xyz, predicate):
    deadline = time.monotonic() + 30
    x, y, z = xyz
    while True:
        reply = connection.command(f'execute if block {x} {y} {z} {predicate}')
        if 'not loaded' not in reply.lower() or time.monotonic() >= deadline:
            return reply
        time.sleep(0.15)


def verify(connection, samples):
    outcomes = []
    chunks = list(samples)
    for start in range(0, len(chunks), 5):
        loaded = []
        try:
            for cx, cz in chunks[start : start + 5]:
                reply = connection.command(f'forceload add {cx * 16} {cz * 16}')
                if not reply.lower().startswith('marked'):
                    raise RuntimeError(f'Minecraft failed to load sample chunk ({cx}, {cz})')
                loaded.append((cx, cz))
            for key in loaded:
                for xyz, state in samples[key].items():
                    name = state.partition('[')[0]
                    reply = _matches(connection, xyz, name)
                    type_match = reply.startswith('Test passed')
                    if type_match and name != state:
                        reply = _matches(connection, xyz, state)
                    matched = reply.startswith('Test passed')
                    outcomes.append(
                        dict(
                            xyz=list(xyz),
                            expected=state,
                            matched=matched,
                            response=reply,
                            type_match=type_match,
                            state_match=matched if name != state else None,
                        )
                    )
        finally:
            for cx, cz in loaded:
                connection.command(f'forceload remove {cx * 16} {cz * 16}')
    return outcomes
